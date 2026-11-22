from datetime import datetime, timezone
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

EMPLOYEE = "employee"
PEOPLE_OPERATIONS = "people_operations"
PEOPLE_BUSINESS_PARTNER = "people_business_partner"
PEOPLE_FUNCTION_LEADER = "people_function_leader"

VALID_ROLES = {
    EMPLOYEE,
    PEOPLE_OPERATIONS,
    PEOPLE_BUSINESS_PARTNER,
    PEOPLE_FUNCTION_LEADER,
}


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)

    email = db.Column(
        db.String(255),
        unique=True,
        nullable=False,
        index=True
    )

    display_name = db.Column(
        db.String(120),
        nullable=False
    )

    password_hash = db.Column(
        db.String(255),
        nullable=False
    )

    role = db.Column(
        db.String(50),
        nullable=False,
        default=EMPLOYEE
    )

    country = db.Column(
        db.String(2),
        nullable=False,
        default="US"
    )

    is_active = db.Column(
        db.Boolean,
        nullable=False,
        default=True
    )

    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc)
    )

    def public_dict(self):
        return {
            "id": self.id,
            "display_name": self.display_name,
            "role": self.role,
            "country": self.country,
        }


class RevokedToken(db.Model):
    __tablename__ = "revoked_tokens"

    id = db.Column(db.Integer, primary_key=True)

    jti = db.Column(
        db.String(255),
        unique=True,
        nullable=False,
        index=True
    )

    revoked_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc)
    )