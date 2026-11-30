"""Escalation use cases and contract serialization (DB states map to API states)."""

from app.db.escalation_repository import EscalationRepository
from app.db.models import ESCALATION_STATES
from app.db.policy_repository import ValidationError, required_text

STATUS_OUT = {"clarification_requested": "awaiting_clarification", "referred": "forwarded"}
STATUS_IN = {v: k for k, v in STATUS_OUT.items()}
RESERVED = {"assigned_role", "responses", "country", "source_ids"}


def status_out(status):
    return STATUS_OUT.get(status, status)


def _summary(e):
    return {"escalation_id": e.escalation_id, "status": status_out(e.status),
            "question": e.question}


def create_escalation(repository: EscalationRepository, user, body):
    required_text(body.get("question"), "question", 5000)
    if not isinstance(body.get("country"), str):
        raise ValidationError("country is required.")
    allowed = {"question", "country", "prior_answer", "source_ids", "context"}
    if set(body) - allowed:
        raise ValidationError("Provide supported escalation fields only.")
    if body.get("context") is not None and not isinstance(body["context"], dict):
        raise ValidationError("context must be an object.")
    record = {k: v for k, v in body.items() if v is not None or k == "prior_answer"}
    escalation = repository.create(user, record)
    return {"escalation_id": escalation.escalation_id, "status": status_out(escalation.status),
            "assigned_role": escalation.context["assigned_role"]}


def list_escalations(repository: EscalationRepository, user, args):
    def number(name, default):
        raw = args.get(name)
        if raw is None:
            return default
        try:
            return int(raw)
        except ValueError:
            raise ValidationError(f"{name} must be a positive integer.")
    status = args.get("status")
    if status is not None:
        status = STATUS_IN.get(status, status)
        if status not in ESCALATION_STATES:
            raise ValidationError("Unsupported status filter.")
    page = repository.list(user, number("page", 1), number("page_size", 20), status)
    return {**page, "items": [_summary(e) for e in page["items"]]}


def get_escalation(repository: EscalationRepository, user, escalation_id):
    e = repository.get(user, escalation_id)
    context = e.context or {}
    sources = repository.visible_sources(user, context.get("source_ids", []))
    return {
        "escalation_id": e.escalation_id, "status": status_out(e.status),
        "question": e.question, "country": context.get("country"),
        "prior_answer": e.previous_answer,
        "source_ids": context.get("source_ids", []),
        "sources": [{"source_id": s.source_id, "policy_id": s.policy_id,
                     "version": s.version, "title": s.title, "excerpt": s.excerpt,
                     "section": s.section} for s in sources],
        "context": {k: v for k, v in context.items() if k not in RESERVED},
        "assigned_role": context.get("assigned_role"),
        "responses": [{"action": r["action"], "response": r["response"],
                       "responder_role": r["responder_role"], "created_at": r["created_at"]}
                      for r in context.get("responses", [])],
        "created_at": e.created_at.isoformat() if e.created_at else None,
        "updated_at": e.updated_at.isoformat() if e.updated_at else None,
    }


def respond(repository: EscalationRepository, user, escalation_id, body):
    if set(body) - {"response", "action", "target_role"}:
        raise ValidationError("Provide supported response fields only.")
    action = body.get("action")
    if not isinstance(action, str):
        raise ValidationError("action is required.")
    required_text(body.get("response"), "response", 5000)
    e = repository.respond(user, escalation_id, body["response"], action, body.get("target_role"))
    return {"escalation_id": e.escalation_id, "status": status_out(e.status)}
