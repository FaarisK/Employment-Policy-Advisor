import logging

from sqlalchemy import select
from werkzeug.security import generate_password_hash, check_password_hash

from app.db.database import SessionLocal
from app.db.models import User, ROLES


logger = logging.getLogger(__name__)

_revoked_tokens = set()


def hash_password(password):
    return generate_password_hash(password)


def verify_password(password_hash, password):
    if not password_hash:
        return False

    return check_password_hash(password_hash, password)


def create_user(
    email,
    display_name,
    password,
    role,
    country="US"
):
    email = email.strip().lower()
    country = country.strip().upper()

    if role not in ROLES:
        raise ValueError("Invalid role")

    with SessionLocal() as session:
        existing = session.scalar(
            select(User).where(User.email == email)
        )

        if existing:
            raise ValueError("User already exists")

        user = User(
            email=email,
            display_name=display_name,
            password_hash=hash_password(password),
            role=role,
            country=country,
            is_active=True
        )

        session.add(user)
        session.commit()
        session.refresh(user)

        return user


def authenticate_user(email, password):
    email = email.strip().lower()

    with SessionLocal() as session:
        user = session.scalar(
            select(User).where(User.email == email)
        )

        if user is None:
            record_auth_failure(email, "user_not_found")
            return None

        if not user.is_active:
            record_auth_failure(email, "inactive_account")
            return None

        if not verify_password(user.password_hash, password):
            record_auth_failure(email, "invalid_password")
            return None

        session.expunge(user)

        return user


def record_auth_failure(email, reason):
    logger.warning(
        "Authentication failure email=%s reason=%s",
        email,
        reason
    )


def revoke_token(jti):
    _revoked_tokens.add(jti)


def is_token_revoked(jti):
    return jti in _revoked_tokens