"""Policy HTTP contracts backed by the shared transactional repository."""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, Optional

from flask import Blueprint, Response, current_app, g, jsonify, request
from sqlalchemy.exc import InterfaceError, OperationalError, SQLAlchemyError
from werkzeug.exceptions import HTTPException, Unauthorized, UnsupportedMediaType

from app.db import (
    ConflictError, NotFoundError, PermissionDataError, Policy, PolicyRepository,
    PolicySource, PolicyUpdate, PolicyVersion, ValidationError, get_db,
)
from app.db.policy_repository import RepositoryError, UserRef, positive_id

CurrentUser = Callable[[], Optional[UserRef]]
CREATE_FIELDS = {"title", "country", "category", "category_id", "content",
                 "summary", "status", "sources"}


def _policy_data(policy: Policy, version: PolicyVersion) -> dict[str, Any]:
    return {
        "id": policy.id, "title": policy.title, "country": policy.country,
        "category": policy.category.name, "status": policy.status,
        "current_version": policy.current_version, "summary": version.summary,
    }


def _write_policy_data(
    repository: PolicyRepository, policy: Policy, user: UserRef,
) -> dict[str, Any]:
    versions = repository.get_policy_versions(policy.id, user)
    if not versions:
        raise ConflictError("The policy has no content version.")
    version = next((version for version in versions
                    if version.version_number == policy.current_version), None)
    if policy.current_version is not None and version is None:
        raise ConflictError("The policy current-version reference is inconsistent.")
    return _policy_data(policy, version if version is not None else versions[-1])


def _source_data(source: PolicySource) -> dict[str, Any]:
    # Storage references and internal source metadata are not public citation fields.
    return {
        "source_id": source.source_id, "policy_id": source.policy_id,
        "version": source.version, "title": source.title,
        "excerpt": source.excerpt, "section": source.section,
    }


def _body() -> dict[str, Any]:
    if not request.is_json:
        raise UnsupportedMediaType("Use Content-Type: application/json.")
    body = request.get_json()
    if not isinstance(body, dict):
        raise ValidationError("The request body must be a JSON object.")
    return body


def _integer_argument(name: str, default: int) -> int:
    value = request.args.get(name)
    if value is None:
        return default
    if not re.fullmatch(r"[0-9]+", value) or len(value) > 9:
        raise ValidationError(f"{name} must be a positive integer of at most nine digits.")
    return int(value)


def _error(code: str, message: str, status: int) -> tuple[Response, int]:
    return jsonify({"error": {"code": code, "message": message}}), status


def create_policy_blueprint(current_user: CurrentUser) -> Blueprint:
    """Require a trusted auth callback; None from that callback means unauthenticated."""
    if not callable(current_user):
        raise TypeError("Register policy routes with the authentication owner's current_user callback.")
    blueprint = Blueprint("policies", __name__, url_prefix="/api/policies")

    @blueprint.before_request
    def authenticate() -> None:
        user = current_user()
        if user is None:
            raise Unauthorized("Authentication is required.")
        g.policy_user = user
        if request.view_args and "policy_id" in request.view_args:
            positive_id(request.view_args["policy_id"], "policy_id")

    @blueprint.errorhandler(RepositoryError)
    def repository_error(error: RepositoryError) -> tuple[Response, int]:
        if isinstance(error, NotFoundError):
            return _error("NOT_FOUND", str(error), 404)
        if isinstance(error, ConflictError):
            return _error("CONFLICT", str(error), 409)
        if isinstance(error, PermissionDataError):
            return _error("FORBIDDEN", str(error), 403)
        if isinstance(error, ValidationError):
            return _error("VALIDATION_ERROR", str(error), 422)
        current_app.logger.error("Unexpected policy repository error: %s", type(error).__name__)
        return _error("INTERNAL_ERROR", "The policy operation could not be completed.", 500)

    @blueprint.errorhandler(HTTPException)
    def request_error(error: HTTPException) -> tuple[Response, int]:
        status = error.code if error.code is not None else 500
        return _error(error.name.upper().replace(" ", "_"), error.description, status)

    @blueprint.errorhandler(SQLAlchemyError)
    def database_error(error: SQLAlchemyError) -> tuple[Response, int]:
        # Exception strings may contain SQL, credentials, or policy content.
        current_app.logger.error("Policy database operation failed: %s", type(error).__name__)
        if isinstance(error, (OperationalError, InterfaceError)):
            return _error("DATABASE_UNAVAILABLE", "The policy database is unavailable.", 503)
        return _error("INTERNAL_ERROR", "The policy operation could not be completed.", 500)

    @blueprint.get("")
    def list_policies() -> Response:
        allowed = {"country", "category", "query", "page", "page_size", "status"}
        if set(request.args) - allowed or any(
            len(request.args.getlist(key)) != 1 for key in request.args
        ):
            raise ValidationError("Provide supported, non-repeated query parameters only.")
        with get_db() as session:
            repository = PolicyRepository(session)
            result = repository.get_visible_policies(
                g.policy_user, country=request.args.get("country"),
                category=request.args.get("category"), query=request.args.get("query"),
                page=_integer_argument("page", 1), page_size=_integer_argument("page_size", 20),
                status=request.args.get("status"),
            )
            items = []
            for policy in result["items"]:
                version = next((version for version in policy.versions
                                if version.version_number == policy.current_version
                                and version.is_current and version.status == "approved"), None)
                if version is None:
                    raise ConflictError("The policy has no current approved version.")
                items.append(_policy_data(policy, version))
            return jsonify({
                "items": items, "total": result["total"],
                "page": result["page"], "page_size": result["page_size"],
            })

    @blueprint.get("/<int:policy_id>")
    def get_policy(policy_id: int) -> Response:
        with get_db() as session:
            version = PolicyRepository(session).get_current_policy_version(
                policy_id, g.policy_user)
            return jsonify({
                "policy": _policy_data(version.policy, version),
                "sources": [_source_data(source) for source in version.sources],
            })

    @blueprint.post("")
    def create_policy() -> tuple[Response, int]:
        body = _body()
        if set(body) - CREATE_FIELDS:
            raise ValidationError("Provide supported policy creation fields only.")
        required = {"title", "country", "content"}
        if not required.issubset(body) or not ({"category", "category_id"} & body.keys()):
            raise ValidationError("title, country, category or category_id, and content are required.")
        if "category" in body and "category_id" in body:
            raise ValidationError("Specify category or category_id, not both.")
        with get_db() as session:
            repository = PolicyRepository(session)
            policy = repository.create_policy(
                title=body["title"], country=body["country"],
                category=body["category"] if "category" in body else body["category_id"],
                content=body["content"], created_by=g.policy_user,
                summary=body.get("summary"), status=body.get("status", "draft"),
                sources=body.get("sources"),
            )
            return jsonify({"policy": _write_policy_data(repository, policy, g.policy_user)}), 201

    @blueprint.put("/<int:policy_id>")
    def update_policy(policy_id: int) -> Response:
        body = _body()
        with get_db() as session:
            repository = PolicyRepository(session)
            result = repository.update_policy(policy_id, body, g.policy_user)
            if isinstance(result, PolicyUpdate):
                policy = repository.get_policy(policy_id, g.policy_user)
                return jsonify({
                    "policy": _write_policy_data(repository, policy, g.policy_user),
                    "approval_required": True, "update_id": result.update_id,
                })
            return jsonify({
                "policy": _write_policy_data(repository, result, g.policy_user),
                "approval_required": False,
            })

    @blueprint.patch("/<int:policy_id>/archive")
    def archive_policy(policy_id: int) -> Response:
        if request.args or request.get_data():
            raise ValidationError("The archive operation does not accept parameters or a body.")
        with get_db() as session:
            policy = PolicyRepository(session).archive_policy(policy_id, g.policy_user)
            return jsonify({"policy_id": policy.id, "status": policy.status})

    return blueprint
