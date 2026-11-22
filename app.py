import os
from datetime import timedelta

from flask import Flask, jsonify
from flask_jwt_extended import JWTManager

from user_model import db, RevokedToken
from auth_routes import auth_bp


def create_app(test_config=None):
    app = Flask(__name__)

    app.config.update(
        SQLALCHEMY_DATABASE_URI=os.environ.get(
            "DATABASE_URL",
            "sqlite:///employment_policy.db"
        ),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        JWT_SECRET_KEY=os.environ.get(
            "JWT_SECRET_KEY",
            "development-secret-key-change-this-before-production-123"
        ),
        JWT_ACCESS_TOKEN_EXPIRES=timedelta(hours=1),
        JWT_TOKEN_LOCATION=["headers"],
    )

    if test_config:
        app.config.update(test_config)

    db.init_app(app)

    jwt = JWTManager(app)

    app.register_blueprint(auth_bp)

    @jwt.token_in_blocklist_loader
    def check_if_token_revoked(jwt_header, jwt_payload):
        jti = jwt_payload["jti"]

        revoked = RevokedToken.query.filter_by(
            jti=jti
        ).first()

        return revoked is not None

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
    with app.app_context():
        db.create_all()

    app.run(
        host="127.0.0.1",
        port=5000,
        debug=True
    )