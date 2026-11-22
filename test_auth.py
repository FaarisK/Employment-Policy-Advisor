import pytest

from app import create_app
from user_model import db
from auth_service import create_user
from access_control import require_roles


@pytest.fixture
def app():
    app = create_app({
        "TESTING": True,
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
        "JWT_SECRET_KEY": "test-secret-key-for-auth-testing-123456",
    })

    @app.get("/api/test/operations")
    @require_roles("people_operations")
    def operations_only():
        return {
            "message": "Access granted"
        }, 200

    with app.app_context():
        db.create_all()

        create_user(
            email="employee@example.test",
            display_name="Demo Employee",
            password="demo-password",
            role="employee",
            country="US"
        )

        create_user(
            email="operations@example.test",
            display_name="Demo Operations",
            password="demo-password",
            role="people_operations",
            country="US"
        )

        yield app

        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, email, password):
    return client.post(
        "/api/auth/login",
        json={
            "email": email,
            "password": password
        }
    )


def test_successful_login(client):
    response = login(
        client,
        "employee@example.test",
        "demo-password"
    )

    assert response.status_code == 200

    data = response.get_json()

    assert "access_token" in data
    assert data["user"]["role"] == "employee"
    assert data["user"]["country"] == "US"


def test_wrong_password(client):
    response = login(
        client,
        "employee@example.test",
        "wrong-password"
    )

    assert response.status_code == 401

    data = response.get_json()

    assert data["error"]["code"] == "invalid_credentials"


def test_missing_password(client):
    response = client.post(
        "/api/auth/login",
        json={
            "email": "employee@example.test"
        }
    )

    assert response.status_code == 400


def test_me_without_token(client):
    response = client.get("/api/auth/me")

    assert response.status_code == 401


def test_me_with_token(client):
    login_response = login(
        client,
        "employee@example.test",
        "demo-password"
    )

    token = login_response.get_json()["access_token"]

    response = client.get(
        "/api/auth/me",
        headers={
            "Authorization": f"Bearer {token}"
        }
    )

    assert response.status_code == 200

    user = response.get_json()["user"]

    assert user["display_name"] == "Demo Employee"
    assert user["role"] == "employee"


def test_employee_denied_operations_route(client):
    login_response = login(
        client,
        "employee@example.test",
        "demo-password"
    )

    token = login_response.get_json()["access_token"]

    response = client.get(
        "/api/test/operations",
        headers={
            "Authorization": f"Bearer {token}"
        }
    )

    assert response.status_code == 403


def test_operations_user_allowed(client):
    login_response = login(
        client,
        "operations@example.test",
        "demo-password"
    )

    token = login_response.get_json()["access_token"]

    response = client.get(
        "/api/test/operations",
        headers={
            "Authorization": f"Bearer {token}"
        }
    )

    assert response.status_code == 200


def test_logout_revokes_token(client):
    login_response = login(
        client,
        "employee@example.test",
        "demo-password"
    )

    token = login_response.get_json()["access_token"]

    logout_response = client.post(
        "/api/auth/logout",
        headers={
            "Authorization": f"Bearer {token}"
        }
    )

    assert logout_response.status_code == 200
    assert logout_response.get_json()["success"] is True

    me_response = client.get(
        "/api/auth/me",
        headers={
            "Authorization": f"Bearer {token}"
        }
    )

    assert me_response.status_code == 401