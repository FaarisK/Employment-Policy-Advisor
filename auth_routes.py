from flask import Blueprint, jsonify, request
from flask_jwt_extended import (
    create_access_token,
    jwt_required,
    get_jwt,
)

from auth_service import authenticate_user
from access_control import current_user
from user_model import db, RevokedToken


auth_bp = Blueprint(
    "auth",
    __name__,
    url_prefix="/api/auth"
)


def error_response(code, message, status):
    return jsonify({
        "error": {
            "code": code,
            "message": message
        }
    }), status


@auth_bp.post("/login")
def login():

    data = request.get_json(silent=True)

    if not data:
        return error_response(
            "invalid_request",
            "JSON request body is required.",
            400
        )

    email = data.get("email", "").strip()
    password = data.get("password", "")

    if not email or not password:
        return error_response(
            "missing_credentials",
            "Email and password are required.",
            400
        )

    user = authenticate_user(email, password)

    if user is None:
        return error_response(
            "invalid_credentials",
            "Invalid email or password.",
            401
        )

    access_token = create_access_token(
        identity=str(user.id),
        additional_claims={
            "role": user.role,
            "country": user.country,
            "display_name": user.display_name,
        }
    )

    return jsonify({
        "access_token": access_token,
        "user": user.public_dict()
    }), 200


@auth_bp.get("/me")
@jwt_required()
def me():

    user = current_user()

    if user is None:
        return error_response(
            "user_not_found",
            "Authenticated user is unavailable.",
            401
        )

    return jsonify({
        "user": user.public_dict()
    }), 200


@auth_bp.post("/logout")
@jwt_required()
def logout():

    token = get_jwt()
    jti = token["jti"]

    existing = RevokedToken.query.filter_by(jti=jti).first()

    if existing is None:
        revoked_token = RevokedToken(jti=jti)

        db.session.add(revoked_token)
        db.session.commit()

    return jsonify({
        "success": True
    }), 200