"""Callable persistence operations; services own transactions and serialization."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import datetime, timezone
from functools import wraps
from typing import Any, Callable, TypeVar, Union
from typing_extensions import ParamSpec

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from .models import (
    ROLES, AuditRecord, Category, Country, Document, Escalation, Policy,
    PolicySource, PolicyUpdate, PolicyVersion, User, utcnow,
)

UserRef = Union[User, int, Mapping[str, Any]]
WRITERS = {"people_operations", "people_function_leader"}
REVIEWERS = WRITERS | {"people_business_partner"}
CHANGE_FIELDS = {
    "title", "country", "category", "category_id", "content", "summary",
    "effective_at", "change_reason", "sources",
}


class RepositoryError(Exception):
    """Base for errors that the API owner translates into its error envelope."""


class NotFoundError(RepositoryError):
    pass


class ConflictError(RepositoryError):
    pass


class ValidationError(RepositoryError):
    pass


class PermissionDataError(RepositoryError):
    pass


P = ParamSpec("P")
T = TypeVar("T")


def atomic(method: Callable[P, T]) -> Callable[P, T]:
    """Isolate a failed mutation without committing a caller's other work."""
    @wraps(method)
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> T:
        repository = args[0]
        if not isinstance(repository, PolicyRepository):
            raise TypeError("atomic is only for repository instance methods")
        try:
            with repository.session.begin_nested():
                result = method(*args, **kwargs)
                repository.session.flush()
                return result
        except IntegrityError as error:
            raise ConflictError("The operation conflicts with database constraints.") from error
    return wrapped


def required_text(value: Any, field: str, maximum: int | None = None) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field} must be a non-empty string.")
    if maximum is not None and len(value) > maximum:
        raise ValidationError(f"{field} must be at most {maximum} characters.")
    return value


def positive_id(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 2147483647:
        raise ValidationError(f"{field} must be a positive PostgreSQL integer (at most 2147483647).")
    return value


def json_object(value: Any, field: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ValidationError(f"{field} must be an object.")
    try:
        # Copy nested input as well, so callers cannot mutate saved proposals.
        return json.loads(json.dumps(dict(value), allow_nan=False))
    except (TypeError, ValueError) as error:
        raise ValidationError(f"{field} must contain JSON-compatible values.") from error


class PolicyRepository:
    def __init__(self, session: Session):
        self.session = session

    def _user(self, user: UserRef, roles: set[str] | None = None) -> User:
        identifier = user.id if isinstance(user, User) else (
            user.get("id") if isinstance(user, Mapping) else user)
        if isinstance(identifier, bool) or not isinstance(identifier, int) or not (
            1 <= identifier <= 2147483647
        ):
            raise PermissionDataError("A persisted user identity is required.")
        # Read authoritative identity data, not untrusted role/country claims.
        actor = self.session.scalar(
            select(User).where(User.id == identifier).execution_options(populate_existing=True))
        if actor is None or not actor.is_active or actor.role not in ROLES:
            raise PermissionDataError("An active user with a recognized role is required.")
        country = self.session.get(Country, actor.country)
        if country is None or not country.is_active:
            raise PermissionDataError("The user's country is not active.")
        if roles is not None and actor.role not in roles:
            raise PermissionDataError("The user cannot perform this operation.")
        return actor

    def _policy(self, policy_id: int, actor: User, lock: bool = False) -> Policy:
        statement = select(Policy).join(Country).join(Category).where(
            Policy.id == positive_id(policy_id, "policy_id"),
            Policy.country == actor.country, Country.is_active.is_(True),
            Category.is_active.is_(True),
        )
        if lock:
            statement = statement.with_for_update(of=Policy)
        policy = self.session.scalar(statement.execution_options(populate_existing=True))
        if policy is None:
            raise NotFoundError("Policy not found.")
        return policy

    def _editable(self, policy: Policy) -> None:
        if policy.is_archived or policy.status == "archived":
            raise ConflictError("Archived policies cannot be edited or published.")

    def _category(self, value: Any) -> Category:
        if isinstance(value, str):
            statement = select(Category).where(Category.name == value)
        else:
            statement = select(Category).where(Category.id == positive_id(value, "category_id"))
        category = self.session.scalar(statement.where(Category.is_active.is_(True)))
        if category is None:
            raise ValidationError("An active category is required.")
        return category

    def _changes(self, changes: Mapping[str, Any], actor: User) -> dict[str, Any]:
        data = json_object(changes, "changes")
        if not data or set(data) - CHANGE_FIELDS:
            raise ValidationError("Provide supported policy change fields only.")
        for key, maximum in (("title", 300), ("content", None)):
            if key in data:
                required_text(data[key], key, maximum)
        for key in ("summary", "change_reason"):
            if key in data and data[key] is not None and not isinstance(data[key], str):
                raise ValidationError(f"{key} must be a string or null.")
        if "country" in data:
            if data["country"] != actor.country:
                raise PermissionDataError("Policies must remain in the user's country.")
        if "category" in data and "category_id" in data:
            raise ValidationError("Specify category or category_id, not both.")
        if "category" in data:
            data["category_id"] = self._category(data.pop("category")).id
        if "category_id" in data:
            data["category_id"] = self._category(data["category_id"]).id
        if data.get("effective_at") is not None:
            self._effective_at(data["effective_at"])
        if "sources" in data:
            if not isinstance(data["sources"], list):
                raise ValidationError("sources must be a list.")
            data["sources"] = [self._source_data(source) for source in data["sources"]]
        return data

    @staticmethod
    def _effective_at(value: Any) -> datetime | None:
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValidationError("effective_at must be a timezone-aware ISO-8601 string.")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as error:
            raise ValidationError("effective_at must be a valid ISO-8601 timestamp.") from error
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValidationError("effective_at must include a timezone.")
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _source_data(source: Any) -> dict[str, Any]:
        data = json_object(source, "source")
        allowed = {"title", "excerpt", "section", "source_type", "storage_ref",
                   "source_uri", "metadata"}
        if set(data) - allowed:
            raise ValidationError("Provide supported source fields only.")
        required_text(data.get("title"), "source title", 300)
        if data.get("source_type") not in {"document", "url", "internal"}:
            raise ValidationError("source_type must be document, url, or internal.")
        for field, maximum in (("excerpt", None), ("section", 200),
                               ("storage_ref", 1000), ("source_uri", 2000)):
            if data.get(field) is not None:
                required_text(data[field], field, maximum)
        if data.get("metadata") is not None:
            data["metadata"] = json_object(data["metadata"], "source metadata")
        if data["source_type"] == "document" and not data.get("storage_ref"):
            raise ValidationError("Document sources require storage_ref.")
        if data["source_type"] == "url" and not data.get("source_uri"):
            raise ValidationError("URL sources require source_uri.")
        return data

    def _sources(self, version: PolicyVersion, sources: list[dict[str, Any]]) -> None:
        for source in sources:
            data = dict(source)
            data["source_metadata"] = data.pop("metadata", None)
            self.session.add(PolicySource(
                policy_id=version.policy_id, version=version.version_number, **data))

    def _next_version(self, policy: Policy) -> int:
        # Every version allocator first locks the parent policy, including publication.
        latest = self.session.scalar(select(func.max(PolicyVersion.version_number)).where(
            PolicyVersion.policy_id == policy.id))
        return (latest or 0) + 1

    def _current(self, policy: Policy) -> PolicyVersion | None:
        return self.session.scalar(select(PolicyVersion).where(
            PolicyVersion.policy_id == policy.id,
            PolicyVersion.version_number == policy.current_version,
            PolicyVersion.is_current.is_(True), PolicyVersion.status == "approved",
        ).execution_options(populate_existing=True))

    def _visible_query(self, actor: User, country: str | None, category: Any,
                       query: str | None):
        statement = select(Policy).join(Category).join(Country).join(
            PolicyVersion,
            (PolicyVersion.policy_id == Policy.id)
            & (PolicyVersion.version_number == Policy.current_version),
        ).where(
            Policy.country == actor.country, Country.is_active.is_(True),
            Category.is_active.is_(True), Policy.is_archived.is_(False),
            Policy.status == "approved", PolicyVersion.status == "approved",
            PolicyVersion.is_current.is_(True),
        )
        if country is not None:
            required_text(country, "country", 2)
            if not re.fullmatch("[A-Z]{2}", country):
                raise ValidationError("country must be an uppercase two-letter code.")
            statement = statement.where(Policy.country == country)
        if category is not None:
            if isinstance(category, str):
                required_text(category, "category", 100)
                statement = statement.where(Category.name == category)
            else:
                statement = statement.where(
                    Policy.category_id == positive_id(category, "category_id"))
        if query is not None:
            required_text(query, "query", 2000)
            # contains(autoescape=True) treats user '%' and '_' as text, not wildcards.
            statement = statement.where(or_(
                Policy.title.icontains(query, autoescape=True),
                PolicyVersion.content.icontains(query, autoescape=True),
                PolicyVersion.summary.icontains(query, autoescape=True),
            ))
        return statement.execution_options(populate_existing=True)

    def get_visible_policies(
        self, user: UserRef, country: str | None = None, category: str | int | None = None,
        query: str | None = None, page: int = 1, page_size: int = 20,
        status: str | None = None,
    ) -> dict[str, Any]:
        actor = self._user(user)
        positive_id(page, "page")
        positive_id(page_size, "page_size")
        if page_size > 100:
            raise ValidationError("page_size must be at most 100.")
        if status not in (None, "approved"):
            raise ValidationError("Authoritative policy retrieval only supports approved status.")
        statement = self._visible_query(actor, country, category, query)
        total = self.session.scalar(select(func.count()).select_from(statement.subquery()))
        items = self.session.scalars(statement.options(
            selectinload(Policy.category), selectinload(Policy.versions),
        ).order_by(Policy.id).offset((page - 1) * page_size).limit(page_size)).all()
        return {"items": list(items), "total": total, "page": page, "page_size": page_size}

    def get_approved_policy_passages(
        self, user: UserRef, question: str, country: str | None = None,
        category: str | int | None = None,
    ) -> list[dict[str, Any]]:
        actor = self._user(user)
        required_text(question, "question", 2000)
        stop_words = {"a", "an", "and", "are", "do", "does", "for", "how", "i", "in",
                      "is", "it", "of", "on", "the", "to", "what", "which", "with"}
        terms = sorted(set(re.findall(r"\w+", question.lower())) - stop_words)[:32]
        if not terms:
            return []
        statement = self._visible_query(actor, country, category, None).where(or_(*(
            or_(Policy.title.icontains(term, autoescape=True),
                PolicyVersion.content.icontains(term, autoescape=True),
                PolicyVersion.summary.icontains(term, autoescape=True))
            for term in terms
        )))
        policies = self.session.scalars(statement.options(
            selectinload(Policy.category),
            selectinload(Policy.versions).selectinload(PolicyVersion.sources),
        ).order_by(Policy.id).limit(100)).all()
        passages = []
        for policy in policies:
            version = next(v for v in policy.versions if
                           v.version_number == policy.current_version and v.is_current)
            passages.append({
                "policy_id": policy.id, "version": version.version_number,
                "title": policy.title, "country": policy.country,
                "category": policy.category.name, "content": version.content,
                "summary": version.summary, "sources": list(version.sources),
            })
        return passages

    def get_policy(self, policy_id: int, user: UserRef) -> Policy:
        """Read management metadata without treating draft/history content as authoritative."""
        actor = self._user(user)
        policy = self._policy(policy_id, actor)
        if actor.role not in REVIEWERS and (
            policy.is_archived or policy.status != "approved" or self._current(policy) is None
        ):
            raise NotFoundError("Policy not found.")
        return policy

    def get_policy_version(self, policy_id: int, version: int, user: UserRef) -> PolicyVersion:
        actor = self._user(user)
        policy = self._policy(policy_id, actor)
        statement = select(PolicyVersion).where(
            PolicyVersion.policy_id == policy.id,
            PolicyVersion.version_number == positive_id(version, "version"),
        )
        if actor.role not in REVIEWERS:
            statement = statement.where(PolicyVersion.status.in_(("approved", "archived")))
        result = self.session.scalar(statement.options(
            selectinload(PolicyVersion.sources)).execution_options(populate_existing=True))
        if result is None:
            raise NotFoundError("Policy version not found.")
        return result

    def get_policy_versions(self, policy_id: int, user: UserRef) -> list[PolicyVersion]:
        actor = self._user(user)
        policy = self._policy(policy_id, actor)
        statement = select(PolicyVersion).where(PolicyVersion.policy_id == policy.id)
        if actor.role not in REVIEWERS:
            statement = statement.where(PolicyVersion.status.in_(("approved", "archived")))
        return list(self.session.scalars(statement.options(
            selectinload(PolicyVersion.sources)).order_by(PolicyVersion.version_number)
            .execution_options(populate_existing=True)).all())

    def get_current_policy_version(self, policy_id: int, user: UserRef) -> PolicyVersion:
        actor = self._user(user)
        policy = self._policy(policy_id, actor)
        result = self._current(policy)
        if policy.is_archived or policy.status != "approved" or result is None:
            raise NotFoundError("Current approved policy version not found.")
        return result

    @atomic
    def create_policy(
        self, title: str, country: str, category: str | int, content: str,
        created_by: UserRef, summary: str | None = None, status: str = "draft",
        sources: list[dict[str, Any]] | None = None,
    ) -> Policy:
        actor = self._user(created_by, WRITERS)
        if status not in ("draft", "pending_review"):
            raise ValidationError("New policies must be draft or pending_review.")
        data = self._changes({
            "title": title, "country": country, "category": category,
            "content": content, "summary": summary,
            "sources": sources if sources is not None else [],
        }, actor)
        policy = Policy(title=title, country=country, category_id=data["category_id"],
                        status=status, created_by=actor.id, updated_by=actor.id)
        self.session.add(policy)
        self.session.flush()
        version = PolicyVersion(policy_id=policy.id, version_number=1,
                                content=content, summary=summary, status=status)
        self.session.add(version)
        self.session.flush()
        self._sources(version, data["sources"])
        self.record_audit("policy_create", actor.id, "policy", policy.id, "success")
        return policy

    @atomic
    def update_policy(
        self, policy_id: int, changes: Mapping[str, Any], updated_by: UserRef,
    ) -> Policy | PolicyUpdate:
        actor = self._user(updated_by, WRITERS)
        policy = self._policy(policy_id, actor, lock=True)
        self._editable(policy)
        data = self._changes(changes, actor)
        if policy.current_version is not None or policy.status != "draft":
            return self.save_proposed_update(policy.id, data, actor)
        draft = self.session.scalar(select(PolicyVersion).where(
            PolicyVersion.policy_id == policy.id).order_by(
                PolicyVersion.version_number.desc()).limit(1))
        if draft is None or draft.status != "draft":
            raise ConflictError("The policy has no editable draft.")
        for key in ("title", "country", "category_id"):
            if key in data:
                setattr(policy, key, data[key])
        for key in ("content", "summary", "change_reason"):
            if key in data:
                setattr(draft, key, data[key])
        if "effective_at" in data:
            draft.effective_at = self._effective_at(data["effective_at"])
        if "sources" in data:
            for source in list(draft.sources):
                self.session.delete(source)
            self._sources(draft, data["sources"])
        policy.updated_by = actor.id
        policy.updated_at = utcnow()
        self.record_audit("policy_draft_edit", actor.id, "policy", policy.id, "success")
        return policy

    @atomic
    def save_proposed_update(
        self, policy_id: int, changes: Mapping[str, Any], submitted_by: UserRef,
    ) -> PolicyUpdate:
        actor = self._user(submitted_by, WRITERS)
        policy = self._policy(policy_id, actor, lock=True)
        self._editable(policy)
        data = self._changes(changes, actor)
        base = self._current(policy)
        if base is None:
            base = self.session.scalar(select(PolicyVersion).where(
                PolicyVersion.policy_id == policy.id,
            ).order_by(PolicyVersion.version_number.desc()).limit(1))
        if base is None:
            raise ConflictError("The policy has no initial version.")
        if "content" in data and data["content"] != base.content and "sources" not in data:
            raise ValidationError("Content changes must explicitly supply reviewed sources.")
        # Snapshot the proposal so later draft edits cannot change what the leader reviews.
        snapshot = {
            "title": policy.title, "country": policy.country,
            "category_id": policy.category_id, "content": base.content,
            "summary": base.summary,
            "effective_at": base.effective_at.isoformat() if base.effective_at else None,
            "sources": [{
                "title": s.title, "excerpt": s.excerpt, "section": s.section,
                "source_type": s.source_type, "storage_ref": s.storage_ref,
                "source_uri": s.source_uri, "metadata": s.source_metadata,
            } for s in base.sources],
        }
        snapshot.update(data)
        update = PolicyUpdate(
            policy_id=policy.id, changes=json_object(snapshot, "changes"),
            submitted_by=actor.id, base_version=policy.current_version,
            status="pending_approval",
        )
        self.session.add(update)
        self.session.flush()
        self.record_audit("policy_update_submit", actor.id, "update", update.update_id, "success")
        return update

    def _activate(self, policy: Policy, version: PolicyVersion, actor: User) -> None:
        if version.policy_id != policy.id or version.status != "approved":
            raise ValidationError("Only an approved version of this policy can be current.")
        current = self._current(policy)
        if current is not None and current.id != version.id:
            current.is_current = False
            # Release the partial unique index before activating its replacement.
            self.session.flush()
        version.is_current = True
        policy.current_version = version.version_number
        policy.status = "approved"
        policy.updated_by = actor.id
        policy.updated_at = utcnow()

    @atomic
    def publish_approved_version(
        self, update_id: int, approved_by: UserRef, review_comment: str | None = None,
    ) -> PolicyVersion:
        actor = self._user(approved_by, {"people_function_leader"})
        update = self.session.scalar(select(PolicyUpdate).where(
            PolicyUpdate.update_id == positive_id(update_id, "update_id"),
        ).with_for_update().execution_options(populate_existing=True))
        if update is None:
            raise NotFoundError("Policy update not found.")
        policy = self._policy(update.policy_id, actor, lock=True)
        self._editable(policy)
        if update.status != "pending_approval":
            raise ConflictError("The update has already been reviewed.")
        if update.base_version != policy.current_version:
            raise ConflictError("The proposal is stale; submit against the current version.")
        if review_comment is not None and not isinstance(review_comment, str):
            raise ValidationError("review_comment must be a string or null.")
        data = self._changes(update.changes, actor)
        base = self._current(policy)
        if base is None:
            base = self.session.scalar(select(PolicyVersion).where(
                PolicyVersion.policy_id == policy.id,
            ).order_by(PolicyVersion.version_number.desc()).limit(1))
        if base is None:
            raise ConflictError("The policy has no initial version.")
        # A content change must supply reviewed citations, not inherit stale excerpts.
        if "content" in data and data["content"] != base.content and "sources" not in data:
            raise ValidationError("Content changes must explicitly supply reviewed sources.")
        now = utcnow()
        version = PolicyVersion(
            policy_id=policy.id, version_number=self._next_version(policy),
            content=data.get("content", base.content), summary=data.get("summary", base.summary),
            change_reason=data.get("change_reason"),
            effective_at=self._effective_at(data["effective_at"]) if "effective_at" in data
            else base.effective_at,
            status="approved", approved_at=now, approved_by=actor.id,
        )
        self.session.add(version)
        self.session.flush()
        sources = data.get("sources")
        if sources is None:
            sources = [{
                "title": s.title, "excerpt": s.excerpt, "section": s.section,
                "source_type": s.source_type, "storage_ref": s.storage_ref,
                "source_uri": s.source_uri, "metadata": s.source_metadata,
            } for s in base.sources]
        self._sources(version, sources)
        for key in ("title", "country", "category_id"):
            if key in data:
                setattr(policy, key, data[key])
        self._activate(policy, version, actor)
        update.status = "approved"
        update.reviewed_by = actor.id
        update.reviewed_at = now
        update.review_comment = review_comment
        update.published_version = version.version_number
        self.record_audit("policy_approve", actor.id, "update", update.update_id, "success")
        return version

    @atomic
    def reject_proposed_update(
        self, update_id: int, reviewed_by: UserRef, review_comment: str,
    ) -> PolicyUpdate:
        actor = self._user(reviewed_by, {"people_function_leader"})
        required_text(review_comment, "review_comment")
        update = self.session.scalar(select(PolicyUpdate).where(
            PolicyUpdate.update_id == positive_id(update_id, "update_id"),
        ).with_for_update().execution_options(populate_existing=True))
        if update is None:
            raise NotFoundError("Policy update not found.")
        self._policy(update.policy_id, actor)
        if update.status != "pending_approval":
            raise ConflictError("The update has already been reviewed.")
        update.status = "rejected"
        update.reviewed_by = actor.id
        update.reviewed_at = utcnow()
        update.review_comment = review_comment
        self.record_audit("policy_reject", actor.id, "update", update.update_id, "success")
        return update

    @atomic
    def create_policy_version(
        self, policy_id: int, content: str, created_by: UserRef,
        summary: str | None = None, change_reason: str | None = None,
        sources: list[dict[str, Any]] | None = None,
    ) -> PolicyVersion:
        actor = self._user(created_by, WRITERS)
        policy = self._policy(policy_id, actor, lock=True)
        self._editable(policy)
        data = self._changes({"content": content, "summary": summary,
                              "change_reason": change_reason,
                              "sources": sources if sources is not None else []}, actor)
        version = PolicyVersion(
            policy_id=policy.id, version_number=self._next_version(policy),
            content=content, summary=summary, change_reason=change_reason,
            status="pending_review",
        )
        self.session.add(version)
        self.session.flush()
        self._sources(version, data["sources"])
        self.record_audit("policy_version_create", actor.id, "policy", policy.id, "success")
        return version

    @atomic
    def set_current_version(
        self, policy_id: int, version_id: int, approved_by: UserRef,
    ) -> PolicyVersion:
        actor = self._user(approved_by, {"people_function_leader"})
        policy = self._policy(policy_id, actor, lock=True)
        self._editable(policy)
        version = self.session.scalar(select(PolicyVersion).where(
            PolicyVersion.id == positive_id(version_id, "version_id"),
            PolicyVersion.policy_id == policy.id))
        if version is None:
            raise NotFoundError("Policy version not found.")
        self._activate(policy, version, actor)
        self.record_audit("policy_version_activate", actor.id, "policy", policy.id, "success")
        return version

    @atomic
    def archive_policy(self, policy_id: int, archived_by: UserRef) -> Policy:
        actor = self._user(archived_by, WRITERS)
        policy = self._policy(policy_id, actor, lock=True)
        self._editable(policy)
        policy.status = "archived"
        policy.is_archived = True
        policy.updated_by = actor.id
        policy.updated_at = utcnow()
        # Leave published versions and citations intact for explicit historical reads.
        self.record_audit("policy_archive", actor.id, "policy", policy.id, "success")
        return policy

    @atomic
    def create_pending_document(
        self, metadata: Mapping[str, Any], storage_ref: str,
    ) -> Document:
        data = json_object(metadata, "metadata")
        actor = self._user(data.get("uploaded_by"), WRITERS)
        if "country" in data and data["country"] != actor.country:
            raise PermissionDataError("Documents must belong to the uploader's country.")
        document = Document(
            file_name=required_text(data.get("file_name"), "file_name", 300),
            file_type=required_text(data.get("file_type"), "file_type", 100),
            storage_ref=required_text(storage_ref, "storage_ref", 1000),
            status="uploaded", uploaded_by=actor.id, document_metadata=data,
        )
        self.session.add(document)
        self.session.flush()
        self.record_audit("document_upload", actor.id, "document", document.document_id, "success")
        return document

    @atomic
    def save_extraction(
        self, document_id: int, extracted_fields: Mapping[str, Any], reviewed_by: UserRef,
    ) -> Document:
        actor = self._user(reviewed_by, WRITERS)
        document = self.session.scalar(select(Document).join(
            User, Document.uploaded_by == User.id,
        ).where(Document.document_id == positive_id(document_id, "document_id"),
                User.country == actor.country).with_for_update(of=Document)
            .execution_options(populate_existing=True))
        if document is None:
            raise NotFoundError("Document not found.")
        if document.status in ("approved", "rejected"):
            raise ConflictError("Reviewed documents cannot be re-extracted.")
        document.extracted_fields = json_object(extracted_fields, "extracted_fields")
        document.status = "extraction_review"
        self.record_audit("document_extraction_save", actor.id, "document",
                          document.document_id, "success")
        return document

    @atomic
    def create_escalation(self, record: Mapping[str, Any]) -> Escalation:
        data = json_object(record, "record")
        allowed = {"question", "context", "previous_answer", "prior_answer",
                   "submitted_by", "assigned_to", "country", "source_ids"}
        if set(data) - allowed:
            raise ValidationError("Provide supported escalation fields only.")
        actor = self._user(data.get("submitted_by"))
        if data.get("country", actor.country) != actor.country:
            raise PermissionDataError("Escalations must use the submitting user's country.")
        context_data = json_object(data.get("context", {}), "context")
        context_data["country"] = actor.country
        source_ids = data.get("source_ids", [])
        if not isinstance(source_ids, list):
            raise ValidationError("source_ids must be a list.")
        for source_id in source_ids:
            source = self.session.get(PolicySource, positive_id(source_id, "source_id"))
            if source is None:
                raise NotFoundError("Source not found.")
            self.get_policy_version(source.policy_id, source.version, actor)
        context_data["source_ids"] = source_ids
        assigned_to = data.get("assigned_to")
        if assigned_to is not None:
            assignee = self._user(assigned_to, REVIEWERS)
            if assignee.country != actor.country:
                raise PermissionDataError("The assignee must belong to the same country.")
        if "previous_answer" in data and "prior_answer" in data:
            raise ValidationError("Specify previous_answer or prior_answer, not both.")
        previous = data.get("previous_answer", data.get("prior_answer"))
        if previous is not None and not isinstance(previous, str):
            raise ValidationError("previous_answer must be a string or null.")
        escalation = Escalation(
            question=required_text(data.get("question"), "question"),
            context=context_data, previous_answer=previous,
            submitted_by=actor.id, assigned_to=assigned_to, status="open",
        )
        self.session.add(escalation)
        self.session.flush()
        self.record_audit("escalation_create", actor.id, "escalation",
                          escalation.escalation_id, "success")
        return escalation

    @atomic
    def record_audit(
        self, action: str, actor_id: int, target_type: str, target_id: int, result: str,
    ) -> AuditRecord:
        # A denied action by an inactive account still needs an audit trail.
        actor = self.session.get(User, positive_id(actor_id, "actor_id"))
        if actor is None:
            raise NotFoundError("Audit actor not found.")
        audit = AuditRecord(
            action=required_text(action, "action", 100), actor_id=actor.id,
            target_type=required_text(target_type, "target_type", 100),
            target_id=positive_id(target_id, "target_id"),
            result=required_text(result, "result", 100),
        )
        self.session.add(audit)
        return audit
