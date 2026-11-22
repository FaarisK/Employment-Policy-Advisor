"""Exercise actual HTTP adapters with synthetic authenticated identities."""

import os
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from flask import Flask
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from werkzeug.exceptions import Unauthorized

from app.db import AuditRecord, Policy, PolicyRepository, PolicyUpdate
from app.routes import create_policy_blueprint
from tests.test_policy_repository import PostgreSQLTestCase, RepositoryTestCase


class PolicyRouteTests(RepositoryTestCase):
    def setUp(self):
        super().setUp()
        self.configure_routes()

    def configure_routes(self):
        self.actor = self.employee.id
        # Close the fixture's read transaction before requests use independent sessions.
        self.session.expunge_all()
        self.session.rollback()

        @contextmanager
        def session_scope():
            with Session(self.engine, expire_on_commit=False) as session, session.begin():
                yield session

        self.scope_patch = patch("app.routes.policy_routes.get_db", session_scope)
        self.scope_patch.start()
        self.addCleanup(self.scope_patch.stop)
        self.application = Flask(__name__)
        self.application.config["TESTING"] = True
        self.application.register_blueprint(create_policy_blueprint(lambda: self.actor))
        self.client = self.application.test_client()

    def creation_body(self):
        return {
            "title": "Synthetic HTTP policy", "country": "US",
            "category": "leave", "content": "Unapproved HTTP example",
            "summary": "Synthetic draft summary",
        }

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status)
        self.assertEqual(set(response.json), {"error"})
        self.assertEqual(set(response.json["error"]), {"code", "message"})
        self.assertEqual(response.json["error"]["code"], code)

    def test_authentication_callback_is_required(self):
        with self.assertRaises(TypeError):
            create_policy_blueprint(None)

    def test_unauthenticated_requests_are_rejected_before_database_access(self):
        self.actor = None
        with patch("app.routes.policy_routes.get_db") as database:
            for method, path in (
                ("get", "/api/policies"),
                ("get", f"/api/policies/{self.policy_id}"),
                ("post", "/api/policies"),
                ("put", f"/api/policies/{self.policy_id}"),
                ("patch", f"/api/policies/{self.policy_id}/archive"),
            ):
                with self.subTest(method=method):
                    self.assert_error(getattr(self.client, method)(path), 401, "UNAUTHORIZED")
            database.assert_not_called()

    def test_authentication_callback_http_errors_use_shared_envelope(self):
        application = Flask("auth_callback_test")

        def unauthenticated():
            raise Unauthorized("The authentication session has expired.")

        application.register_blueprint(create_policy_blueprint(unauthenticated))
        self.assert_error(application.test_client().get("/api/policies"), 401, "UNAUTHORIZED")

    def test_list_serialization_filters_and_pagination(self):
        response = self.client.get("/api/policies?category=leave&query=second")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json), {"items", "total", "page", "page_size"})
        self.assertEqual(response.json["total"], 1)
        policy = response.json["items"][0]
        self.assertEqual(set(policy), {
            "id", "title", "country", "category", "status", "current_version", "summary",
        })
        self.assertEqual(policy["country"], "US")
        self.assertEqual(policy["category"], "leave")
        self.assertEqual(policy["current_version"], 3)
        self.assertEqual(self.client.get("/api/policies?country=GB").json["total"], 0)
        self.assertEqual(self.client.get("/api/policies?page=2&page_size=1").json["items"], [])

    def test_detail_has_current_sources_without_internal_storage_data(self):
        response = self.client.get(f"/api/policies/{self.policy_id}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json), {"policy", "sources"})
        self.assertEqual(response.json["policy"]["current_version"], 3)
        for source in response.json["sources"]:
            self.assertEqual(set(source), {
                "source_id", "policy_id", "version", "title", "excerpt", "section",
            })
            self.assertEqual(source["version"], 3)
        for policy_id in (self.ids["draft_policy"], self.ids["gb_approved_policy"], 99999):
            with self.subTest(policy=policy_id):
                self.assert_error(self.client.get(f"/api/policies/{policy_id}"), 404, "NOT_FOUND")

    def test_create_returns_draft_and_persists_authenticated_actor(self):
        self.actor = self.writer.id
        response = self.client.post("/api/policies", json=self.creation_body())
        self.assertEqual(response.status_code, 201)
        self.assertEqual(set(response.json), {"policy"})
        self.assertEqual(response.json["policy"]["status"], "draft")
        self.assertIsNone(response.json["policy"]["current_version"])
        self.assertEqual(response.json["policy"]["summary"], "Synthetic draft summary")
        with Session(self.engine) as session:
            policy = session.get(Policy, response.json["policy"]["id"])
            self.assertEqual(policy.created_by, self.writer.id)
        self.actor = self.employee.id
        self.assertEqual(self.client.get("/api/policies").json["total"], 1)

    def test_request_body_cannot_override_actor_or_publish(self):
        self.actor = self.writer.id
        for field, value in (
            ("created_by", self.leader.id), ("updated_by", self.leader.id),
            ("is_archived", False), ("status", "approved"),
        ):
            body = self.creation_body()
            body[field] = value
            with self.subTest(field=field):
                self.assert_error(self.client.post("/api/policies", json=body),
                                  422, "VALIDATION_ERROR")

    def test_employee_cannot_create_update_or_archive(self):
        self.assert_error(self.client.post("/api/policies", json=self.creation_body()),
                          403, "FORBIDDEN")
        self.assert_error(self.client.put(
            f"/api/policies/{self.policy_id}", json={"title": "Not permitted"}), 403, "FORBIDDEN")
        self.assert_error(self.client.patch(
            f"/api/policies/{self.policy_id}/archive"), 403, "FORBIDDEN")

    def test_update_approved_policy_returns_proposal_and_preserves_current(self):
        self.actor = self.writer.id
        response = self.client.put(f"/api/policies/{self.policy_id}", json={
            "title": "Pending new title", "content": "Pending HTTP content", "sources": [],
        })
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json["approval_required"])
        self.assertEqual(response.json["policy"]["current_version"], 3)
        self.assertNotEqual(response.json["policy"]["title"], "Pending new title")
        with Session(self.engine) as session:
            update = session.get(PolicyUpdate, response.json["update_id"])
            self.assertEqual(update.status, "pending_approval")
            self.assertEqual(update.submitted_by, self.writer.id)
            self.assertEqual(update.changes["content"], "Pending HTTP content")

    def test_update_draft_returns_edited_metadata_without_approval(self):
        self.actor = self.writer.id
        response = self.client.put(f"/api/policies/{self.ids['draft_policy']}", json={
            "title": "Corrected draft title", "content": "Corrected draft content",
            "summary": "Corrected draft summary",
        })
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json["approval_required"])
        self.assertEqual(response.json["policy"]["title"], "Corrected draft title")
        self.assertEqual(response.json["policy"]["summary"], "Corrected draft summary")
        self.assertNotIn("update_id", response.json)

    def test_archive_persists_and_preserves_repository_history(self):
        self.actor = self.writer.id
        response = self.client.patch(f"/api/policies/{self.policy_id}/archive")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, {"policy_id": self.policy_id, "status": "archived"})
        self.assertEqual(self.client.get("/api/policies").json["total"], 0)
        self.assert_error(self.client.get(f"/api/policies/{self.policy_id}"), 404, "NOT_FOUND")
        self.assert_error(self.client.patch(
            f"/api/policies/{self.policy_id}/archive"), 409, "CONFLICT")
        with Session(self.engine) as session:
            versions = PolicyRepository(session).get_policy_versions(self.policy_id, self.employee.id)
            self.assertEqual([version.version_number for version in versions], [2, 3])

    def test_cross_country_writes_are_hidden_or_forbidden(self):
        self.actor = self.writer.id
        body = self.creation_body()
        body["country"] = "GB"
        self.assert_error(self.client.post("/api/policies", json=body), 403, "FORBIDDEN")
        policy_id = self.ids["gb_approved_policy"]
        self.assert_error(self.client.put(
            f"/api/policies/{policy_id}", json={"title": "Not visible"}), 404, "NOT_FOUND")
        self.assert_error(self.client.patch(
            f"/api/policies/{policy_id}/archive"), 404, "NOT_FOUND")

    def test_invalid_bodies_and_query_parameters(self):
        self.actor = self.writer.id
        for body in ([], {}, {"title": "Incomplete"}, {
            **self.creation_body(), "category_id": 1,
        }, {
            **{key: value for key, value in self.creation_body().items() if key != "category"},
            "category_id": 9223372036854775808,
        }):
            with self.subTest(body=body):
                self.assert_error(self.client.post("/api/policies", json=body),
                                  422, "VALIDATION_ERROR")
        self.assert_error(self.client.post("/api/policies", data="not JSON"),
                          415, "UNSUPPORTED_MEDIA_TYPE")
        self.assert_error(self.client.post(
            "/api/policies", data="{broken", content_type="application/json"), 400, "BAD_REQUEST")
        for query in ("page=abc", "page=0", "page_size=101", "status=draft",
                      "page=1&page=2", "unexpected=value"):
            with self.subTest(query=query):
                self.assert_error(self.client.get(f"/api/policies?{query}"),
                                  422, "VALIDATION_ERROR")
        self.assert_error(self.client.patch(
            f"/api/policies/{self.policy_id}/archive", json={"actor_id": self.leader.id}),
            422, "VALIDATION_ERROR")
        for policy_id in (0, 9223372036854775808):
            with self.subTest(policy_id=policy_id):
                self.assert_error(self.client.get(f"/api/policies/{policy_id}"),
                                  422, "VALIDATION_ERROR")

    def test_database_outage_returns_sanitized_error(self):
        error = OperationalError("Sensitive SQL content", {}, Exception("Private credentials"))
        with patch("app.routes.policy_routes.get_db", side_effect=error):
            with self.assertLogs(self.application.logger, level="ERROR") as logs:
                response = self.client.get("/api/policies")
        self.assert_error(response, 503, "DATABASE_UNAVAILABLE")
        self.assertNotIn("Sensitive SQL", response.get_data(as_text=True))
        self.assertNotIn("Private credentials", " ".join(logs.output))

    def test_commit_failure_does_not_return_success_or_persist_policy(self):
        self.actor = self.writer.id

        @contextmanager
        def fail_commit():
            with Session(self.engine) as session, session.begin():
                yield session
                raise OperationalError("Commit failed", {}, Exception("Synthetic outage"))

        with patch("app.routes.policy_routes.get_db", fail_commit):
            with self.assertLogs(self.application.logger, level="ERROR"):
                response = self.client.post("/api/policies", json=self.creation_body())
        self.assert_error(response, 503, "DATABASE_UNAVAILABLE")
        with Session(self.engine) as session:
            self.assertEqual(session.scalar(select(func.count()).select_from(Policy)), 3)
            self.assertEqual(session.scalar(select(func.count()).select_from(
                AuditRecord).where(AuditRecord.action == "policy_create")), 3)


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "Set TEST_DATABASE_URL for live PostgreSQL")
class PostgreSQLPolicyRouteTests(PolicyRouteTests):
    def setUp(self):
        PostgreSQLTestCase.setUp(self)
        self.configure_routes()

    def tearDown(self):
        PostgreSQLTestCase.tearDown(self)
