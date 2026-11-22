import logging

from werkzeug.security import generate_password_hash, check_password_hash

from user_model import db, User, VALID_ROLES


logger = logging.getLogger(__name__)


def hash_password(password):
    return generate_password_hash(password)


def verify_password(password_hash, password):
    return check_password_hash(password_hash, password)


def create_user(email, display_name, password, role, country="US"):
    email = email.strip().lower()
    country = country.strip().upper()

    if role not in VALID_ROLES:
        raise ValueError("Invalid role")

    if len(country) != 2:
        raise ValueError("Country must use a two-letter code")

    existing_user = User.query.filter_by(email=email).first()

    if existing_user:
        raise ValueError("User already exists")

    user = User(
        email=email,
        display_name=display_name,
        password_hash=hash_password(password),
        role=role,
        country=country
    )

    db.session.add(user)
    db.session.commit()

    return user


def authenticate_user(email, password):
    email = email.strip().lower()

    user = User.query.filter_by(email=email).first()

    if user is None:
        record_auth_failure(email, "user_not_found")
        return None

    if not user.is_active:
        record_auth_failure(email, "inactive_account")
        return None

    if not verify_password(user.password_hash, password):
        record_auth_failure(email, "invalid_password")
        return None

    return user


def record_auth_failure(email, reason):
    logger.warning(
        "Authentication failure email=%s reason=%s",
        email,
        reason
    )