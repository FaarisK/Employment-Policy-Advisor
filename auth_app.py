import os
from datetime import timedelta

from flask import Flask, jsonify, request
from flask_jwt_extended import JWTManager

from auth_routes import auth_bp
from auth_service import is_token_revoked


def create_app(test_config=None):
    app = Flask(__name__)

    app.config.update(
        JWT_SECRET_KEY=os.environ.get(
            "JWT_SECRET_KEY",
            "development-secret-key-change-this-before-production-123"
        ),
        JWT_ACCESS_TOKEN_EXPIRES=timedelta(hours=1),
        JWT_TOKEN_LOCATION=["headers"],
        CORS_ALLOWED_ORIGINS=os.environ.get("CORS_ALLOWED_ORIGINS", ""),
    )

    if test_config:
        app.config.update(test_config)

    jwt = JWTManager(app)

    @app.before_request
    def cors_preflight():
        allowed = {origin.strip() for origin in app.config["CORS_ALLOWED_ORIGINS"].split(",")}
        if request.method == "OPTIONS" and request.path.startswith("/api/") and request.origin in allowed:
            return "", 204

    @app.after_request
    def cors_headers(response):
        allowed = {origin.strip() for origin in app.config["CORS_ALLOWED_ORIGINS"].split(",")}
        if request.origin and request.origin in allowed:
            response.headers["Access-Control-Allow-Origin"] = request.origin
            response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, OPTIONS"
            response.vary.add("Origin")
        return response

    app.register_blueprint(auth_bp)
    from access_control import current_user
    from app.routes import create_policy_blueprint
    from app.routes.search_routes import search_bp
    from app.routes.upload_routes import upload_bp
    from app.routes.admin_routes import admin_bp
    from app.routes.escalation_routes import escalation_bp

    app.register_blueprint(create_policy_blueprint(current_user))
    app.register_blueprint(search_bp)
    app.register_blueprint(upload_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(escalation_bp)
    if app.config.get("MAX_CONTENT_LENGTH") is None:
        app.config["MAX_CONTENT_LENGTH"] = 11 * 1024 * 1024

    @app.get("/api/health")
    def health():
        from app.db import check_connection
        try:
            check_connection()
        except Exception:
            return jsonify({"status": "unavailable"}), 503
        return jsonify({"status": "ok"}), 200

    @jwt.token_in_blocklist_loader
    def check_if_token_revoked(jwt_header, jwt_payload):
        return is_token_revoked(jwt_payload["jti"])

    @jwt.unauthorized_loader
    def missing_token(message):
        return jsonify({
            "error": {
                "code": "authentication_required",
                "message": "Authentication is required."
            }
        }), 401

    @jwt.invalid_token_loader
    def invalid_token(message):
        return jsonify({
            "error": {
                "code": "invalid_token",
                "message": "The access token is invalid."
            }
        }), 401

    @jwt.expired_token_loader
    def expired_token(jwt_header, jwt_payload):
        return jsonify({
            "error": {
                "code": "expired_token",
                "message": "The access token has expired."
            }
        }), 401

    @jwt.revoked_token_loader
    def revoked_token(jwt_header, jwt_payload):
        return jsonify({
            "error": {
                "code": "revoked_token",
                "message": "This access token is no longer valid."
            }
        }), 401

    return app


app = create_app()


if __name__ == "__main__":
    app.run(
        host="127.0.0.1",
        port=5000,
        debug=True
    )
