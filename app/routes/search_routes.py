from flask import Blueprint, request, jsonify, g
from access_control import require_roles
from app.db import get_db, PolicyRepository
from app.db.models import ROLES
from app.services.search_service import search
from app.services.question_service import ask
from app.services.ai_service import AIUnavailable
from .policy_routes import _body
from .workflow_errors import install_errors

search_bp = Blueprint('search_advisor', __name__, url_prefix='/api')
install_errors(search_bp)

@search_bp.get('/policies/search')
@require_roles(*ROLES)
def search_policies():
    with get_db() as session:
        return jsonify(results=search(PolicyRepository(session), g.current_user,
            request.args.get('query') or None, request.args.get('country') or None,
            request.args.get('category') or None))

@search_bp.post('/advisor/ask')
@require_roles(*ROLES)
def ask_advisor():
    with get_db() as session:
        return jsonify(ask(PolicyRepository(session), g.current_user, _body()))
