from types import SimpleNamespace

import pytest

import auth_service
import auth_routes
import access_control

from auth_app import create_app
from access_control import require_roles


EMPLOYEE = SimpleNamespace(
    id=1,
    email="employee@example.test",
    display_name="Demo Employee",
    role="employee",
    country="US",
    is_active=True,
)

OPERATIONS = SimpleNamespace(
    id=2,
    email="operations@example.test",
    display_name="Demo Operations",
    role="people_operations",
    country="US",
    is_active=True,
)


@pytest.fixture
def app(monkeypatch):
    app = create_app({
        "TESTING": True,
        "JWT_SECRET_KEY": "test-secret-key-for-auth-testing-123456789",
    })

    users_by_id = {
        1: EMPLOYEE,
        2: OPERATIONS,
    }

    def fake_load_user(user_id):
        return users_by_id.get(user_id)

    def fake_authenticate_user(email, password):
        if password != "demo-password":
            return None

        if email == "employee@example.test":
            return EMPLOYEE

        if email == "operations@example.test":
            return OPERATIONS

        return None

    monkeypatch.setattr(
        access_control,
        "load_user",
        fake_load_user
    )

    monkeypatch.setattr(
        auth_routes,
        "authenticate_user",
        fake_authenticate_user
    )

    auth_service._revoked_tokens.clear()

    @app.get("/api/test/operations")
    @require_roles("people_operations")
    def operations_only():
        return {
            "message": "Access granted"
        }, 200

    return app


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, email, password):
    return client.post(
        "/api/auth/login",
        json={
            "email": email,
            "password": password,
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
    assert data["user"]["id"] == 1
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
    response = login(
        client,
        "employee@example.test",
        "demo-password"
    )

    token = response.get_json()["access_token"]

    response = client.get(
        "/api/auth/me",
        headers={
            "Authorization": f"Bearer {token}"
        }
    )

    assert response.status_code == 200

    user = response.get_json()["user"]

    assert user["id"] == 1
    assert user["display_name"] == "Demo Employee"
    assert user["role"] == "employee"


def test_employee_denied_operations_route(client):
    response = login(
        client,
        "employee@example.test",
        "demo-password"
    )

    token = response.get_json()["access_token"]

    response = client.get(
        "/api/test/operations",
        headers={
            "Authorization": f"Bearer {token}"
        }
    )

    assert response.status_code == 403


def test_operations_user_allowed(client):
    response = login(
        client,
        "operations@example.test",
        "demo-password"
    )

    token = response.get_json()["access_token"]

    response = client.get(
        "/api/test/operations",
        headers={
            "Authorization": f"Bearer {token}"
        }
    )

    assert response.status_code == 200


def test_logout_revokes_token(client):
    response = login(
        client,
        "employee@example.test",
        "demo-password"
    )

    token = response.get_json()["access_token"]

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