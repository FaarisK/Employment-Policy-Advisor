from flask import Blueprint, g, jsonify, request

from access_control import require_roles
from app.db import get_db
from app.db.escalation_repository import EscalationRepository
from app.db.models import ROLES
from app.services import escalation_service as service
from .policy_routes import _body
from .workflow_errors import install_errors

escalation_bp = Blueprint("escalations", __name__, url_prefix="/api")
install_errors(escalation_bp)


@escalation_bp.post("/escalations")
@require_roles("employee")
def create_escalation():
    body = _body()
    with get_db() as session:
        return jsonify(service.create_escalation(
            EscalationRepository(session), g.current_user, body)), 201


@escalation_bp.get("/escalations")
@require_roles(*ROLES)
def list_escalations():
    with get_db() as session:
        return jsonify(service.list_escalations(
            EscalationRepository(session), g.current_user, request.args))


@escalation_bp.get("/escalations/<int:escalation_id>")
@require_roles(*ROLES)
def get_escalation(escalation_id):
    with get_db() as session:
        return jsonify(service.get_escalation(
            EscalationRepository(session), g.current_user, escalation_id))


@escalation_bp.post("/escalations/<int:escalation_id>/respond")
@require_roles("people_operations", "people_business_partner", "people_function_leader")
def respond_to_escalation(escalation_id):
    body = _body()
    with get_db() as session:
        return jsonify(service.respond(
            EscalationRepository(session), g.current_user, escalation_id, body))
