"""Authenticated administration routes."""

from functools import wraps

from flask import Blueprint, Response, g, jsonify, request
from sqlalchemy import select

from access_control import current_user
from app.db import AuditRecord, PolicyRepository, User, get_db
from app.db.policy_repository import PermissionDataError, ValidationError
from app.services.admin_backup_service import (
    BackupError, backup_directory, create_backup, list_backups, require_confirmation, restore_backup,
)
from app.services.admin_transfer_service import export_policies, import_policies
from .policy_routes import _body
from .workflow_errors import install_errors


admin_bp = Blueprint("admin", __name__, url_prefix="/api/admin")
install_errors(admin_bp)
ADMIN_ROLES = {"people_operations", "people_function_leader"}


@admin_bp.errorhandler(BackupError)
def backup_error(error):
    return jsonify(error={"code": "BACKUP_UNAVAILABLE", "message": str(error)}), 503


def admin_access(action, roles=ADMIN_ROLES):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = current_user()
            if user is None:
                return jsonify(error={"code": "authentication_required",
                                      "message": "Authentication is required."}), 401
            try:
                if user.role not in roles:
                    raise PermissionDataError("You do not have permission to perform this action.")
                with get_db() as session:
                    PolicyRepository(session)._user(user, roles)
                g.admin_user = user
                return view(*args, **kwargs)
            except Exception:
                # Record denied and failed operations independently of a rolled-back transaction.
                with get_db() as session:
                    PolicyRepository(session).record_audit(
                        action, user.id, "user", user.id,
                        "denied" if user.role not in roles else "failure")
                raise
        return wrapped
    return decorator


@admin_bp.post("/import")
@admin_access("admin_import")
def import_csv():
    with get_db() as session:
        result = import_policies(PolicyRepository(session), g.admin_user, request.files.get("file"))
    return jsonify(result), 201


@admin_bp.get("/export")
@admin_access("admin_export")
def export_csv():
    if request.args.get("format", "csv") != "csv":
        raise ValidationError("Only CSV export is supported.")
    with get_db() as session:
        content = export_policies(PolicyRepository(session), g.admin_user, request.args.get("country"))
    return Response(content, mimetype="text/csv", headers={
        "Content-Disposition": 'attachment; filename="policies.csv"'})


@admin_bp.get("/audit")
@admin_access("admin_audit_list")
def audit_list():
    with get_db() as session:
        repository = PolicyRepository(session)
        actor = repository._user(g.admin_user, ADMIN_ROLES)
        records = session.scalars(select(AuditRecord).join(User, AuditRecord.actor_id == User.id)
                                  .where(User.country == actor.country)
                                  .order_by(AuditRecord.audit_id.desc()).limit(100)).all()
        items = [{"audit_id": record.audit_id, "action": record.action, "actor_id": record.actor_id,
                  "target_type": record.target_type, "target_id": record.target_id,
                  "result": record.result, "created_at": record.created_at.isoformat()}
                 for record in records]
        repository.record_audit("admin_audit_list", actor.id, "user", actor.id, "success")
    return jsonify(items=items)


@admin_bp.post("/backup")
@admin_access("admin_backup")
def backup():
    require_confirmation(_body())
    metadata = create_backup()
    try:
        with get_db() as session:
            PolicyRepository(session).record_audit("admin_backup", g.admin_user.id,
                                                   "backup", metadata["backup_id"], "success")
    except Exception:
        root = backup_directory()
        for suffix in ("json", "dump"):
            (root / f'{metadata["backup_id"]}.{suffix}').unlink(missing_ok=True)
        raise
    return jsonify({key: metadata[key] for key in ("backup_id", "validated")} | {"status": "completed"})


@admin_bp.get("/backups")
@admin_access("admin_backup_list")
def backups():
    items = list_backups()
    with get_db() as session:
        PolicyRepository(session).record_audit("admin_backup_list", g.admin_user.id,
                                               "user", g.admin_user.id, "success")
    return jsonify(items=items)


@admin_bp.post("/restore")
@admin_access("admin_restore", {"people_function_leader"})
def restore():
    body = _body()
    require_confirmation(body)
    result = restore_backup(body.get("backup_id"), g.admin_user.id)
    return jsonify(result)
