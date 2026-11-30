"""Escalation persistence; HTTP shapes and status naming belong to the service."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from .models import Escalation, PolicySource, User, utcnow
from .policy_repository import (
    REVIEWERS, ConflictError, NotFoundError, PermissionDataError, PolicyRepository,
    ValidationError, positive_id, required_text,
)

INITIAL_ROLE = "people_operations"
# Roles a reviewer may forward to; leaders are the contract's default target.
FORWARD_ROLES = ("people_function_leader", "people_business_partner")


def _assigned_role(column=Escalation.context):
    return column["assigned_role"].as_string()


class EscalationRepository:
    def __init__(self, session: Session):
        self.session = session
        self.policies = PolicyRepository(session)

    def create(self, user: Any, record: Mapping[str, Any]) -> Escalation:
        actor = self.policies._user(user, {"employee"})
        data = dict(record)
        data["submitted_by"] = actor.id
        context = dict(data.get("context") or {}) if isinstance(
            data.get("context") or {}, Mapping) else data.get("context")
        if isinstance(context, dict):
            # Reserved keys are server-controlled and cannot be supplied by clients.
            context["assigned_role"] = INITIAL_ROLE
            context["responses"] = []
            data["context"] = context
        return self.policies.create_escalation(data)

    def _reviewer_can_see(self, reviewer: User, escalation: Escalation, owner: User) -> bool:
        return (owner.country == reviewer.country and (
            (escalation.context or {}).get("assigned_role") == reviewer.role
            or escalation.assigned_to == reviewer.id))

    def get(self, user: Any, escalation_id: int, lock: bool = False) -> Escalation:
        """Return a visible escalation; hidden records are indistinguishable from absent ones."""
        actor = self.policies._user(user)
        statement = select(Escalation, User).join(
            User, User.id == Escalation.submitted_by).where(
            Escalation.escalation_id == positive_id(escalation_id, "escalation_id"))
        if lock:
            statement = statement.with_for_update(of=Escalation)
        row = self.session.execute(
            statement.execution_options(populate_existing=True)).first()
        if row is None:
            raise NotFoundError("Escalation not found.")
        escalation, owner = row
        if escalation.submitted_by == actor.id or (
            actor.role in REVIEWERS and self._reviewer_can_see(actor, escalation, owner)
        ):
            return escalation
        raise NotFoundError("Escalation not found.")

    def list(self, user: Any, page: int = 1, page_size: int = 20,
             status: str | None = None) -> dict[str, Any]:
        actor = self.policies._user(user)
        for name, value in (("page", page), ("page_size", page_size)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValidationError(f"{name} must be a positive integer.")
        if page_size > 100:
            raise ValidationError("page_size must be at most 100.")
        conditions = [Escalation.submitted_by == actor.id]
        if actor.role in REVIEWERS:
            conditions.append(
                (User.country == actor.country)
                & ((_assigned_role() == actor.role) | (Escalation.assigned_to == actor.id)))
        base = select(Escalation).join(User, User.id == Escalation.submitted_by).where(or_(*conditions))
        if status is not None:
            base = base.where(Escalation.status == status)
        total = self.session.scalar(select(func.count()).select_from(base.subquery()))
        items = self.session.scalars(
            base.order_by(Escalation.escalation_id.desc())
            .limit(page_size).offset((page - 1) * page_size)
            .execution_options(populate_existing=True)).all()
        return {"items": list(items), "total": total, "page": page, "page_size": page_size}

    def respond(self, user: Any, escalation_id: int, response: str, action: str,
                target_role: str | None = None) -> Escalation:
        actor = self.policies._user(user, REVIEWERS)
        escalation = self.get(actor, escalation_id, lock=True)
        if escalation.submitted_by == actor.id:
            raise PermissionDataError("Reviewers cannot respond to their own escalation.")
        if escalation.status == "resolved":
            raise ConflictError("The escalation is already resolved.")
        required_text(response, "response", 5000)
        context = dict(escalation.context or {})
        if action == "resolve":
            status = "resolved"
        elif action == "request_clarification":
            status = "clarification_requested"
        elif action == "forward":
            target_role = target_role or "people_function_leader"
            if target_role not in FORWARD_ROLES:
                raise ValidationError("target_role must be an authorized reviewer role.")
            if target_role == context.get("assigned_role"):
                raise ValidationError("The escalation is already assigned to that role.")
            status = "referred"
            context["assigned_role"] = target_role
        else:
            raise ValidationError(
                "action must be resolve, request_clarification, or forward.")
        context["responses"] = list(context.get("responses", [])) + [{
            "action": action, "response": response, "responder_role": actor.role,
            "responder_id": actor.id, "created_at": utcnow().isoformat(),
        }]
        with self.session.begin_nested():
            escalation.context = context
            escalation.status = status
            escalation.assigned_to = None if action == "forward" else actor.id
            self.session.flush()
        self.policies.record_audit(f"escalation_{action}", actor.id, "escalation",
                                   escalation.escalation_id, "success")
        return escalation

    def visible_sources(self, user: Any, source_ids: list[int]) -> list[PolicySource]:
        """Resolve cited sources the viewer may still see; others are omitted."""
        actor = self.policies._user(user)
        found = []
        for source_id in source_ids:
            source = self.session.get(PolicySource, source_id)
            if source is None:
                continue
            try:
                self.policies.get_policy_version(source.policy_id, source.version, actor)
            except (NotFoundError, PermissionDataError):
                continue
            found.append(source)
        return found
