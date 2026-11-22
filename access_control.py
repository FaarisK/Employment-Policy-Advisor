from functools import wraps

from flask import jsonify, g
from flask_jwt_extended import (
    verify_jwt_in_request,
    get_jwt_identity,
)

from app.db.database import SessionLocal
from app.db.models import User


def error_response(code, message, status):
    return jsonify({
        "error": {
            "code": code,
            "message": message
        }
    }), status


def load_user(user_id):
    with SessionLocal() as session:
        user = session.get(User, user_id)

        if user is None:
            return None

        session.expunge(user)

        return user


def current_user():
    verify_jwt_in_request()

    user_id = get_jwt_identity()

    try:
        user_id = int(user_id)
    except (TypeError, ValueError):
        return None

    user = load_user(user_id)

    if user is None or not user.is_active:
        return None

    return user


def require_roles(*allowed_roles):
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):

            verify_jwt_in_request()

            user = current_user()

            if user is None:
                return error_response(
                    "authentication_required",
                    "Authentication is required.",
                    401
                )

            if user.role not in allowed_roles:
                return error_response(
                    "forbidden",
                    "You do not have permission to perform this action.",
                    403
                )

            g.current_user = user

            return func(*args, **kwargs)

        return wrapper

    return decorator