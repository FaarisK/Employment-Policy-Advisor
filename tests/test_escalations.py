"""Escalation HTTP behavior with synthetic users; SQLite by default, PostgreSQL when configured."""

import os
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from flask import Flask
from flask_jwt_extended import JWTManager, create_access_token
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import AuditRecord, Escalation, PolicySource
from app.routes.escalation_routes import escalation_bp
from tests.test_policy_repository import PostgreSQLTestCase, RepositoryTestCase


class EscalationApiMixin:
    def setUp(self):
        super().setUp()
        self.gb_employee = self.user("GB", "employee")
        self.pbp = self.user("US", "people_business_partner")
        self.gb_ops = self.user("GB", "people_operations")
        self.us_source_id = self.session.scalar(
            select(PolicySource.source_id).where(
                PolicySource.policy_id == self.policy_id, PolicySource.version == 3))
        self.gb_source_id = self.session.scalar(
            select(PolicySource.source_id).where(
                PolicySource.policy_id == self.ids["gb_approved_policy"],
                PolicySource.version == 3))
        self.session.expunge_all()
        self.session.rollback()

        @contextmanager
        def scope():
            with Session(self.engine, expire_on_commit=False) as session, session.begin():
                yield session

        def load_user(user_id):
            with Session(self.engine, expire_on_commit=False) as session:
                user = session.get(type(self.employee), user_id)
                if user is not None:
                    session.expunge(user)
                return user

        for target in (patch("app.routes.escalation_routes.get_db", scope),
                       patch("access_control.load_user", load_user)):
            target.start()
            self.addCleanup(target.stop)
        self.app = Flask(__name__)
        self.app.config.update(TESTING=True, JWT_SECRET_KEY="x" * 40)
        JWTManager(self.app)
        self.app.register_blueprint(escalation_bp)
        self.client = self.app.test_client()

    def headers(self, user):
        with self.app.app_context():
            token = create_access_token(identity=str(user.id))
        return {"Authorization": f"Bearer {token}"}

    def create(self, user=None, **overrides):
        body = {"question": "What policy applies?", "country": "US", "prior_answer": None,
                "source_ids": [self.us_source_id], "context": {"category": "leave"}}
        body.update(overrides)
        return self.client.post("/api/escalations", json=body,
                                headers=self.headers(user or self.employee))

    def respond(self, escalation_id, user, **body):
        return self.client.post(f"/api/escalations/{escalation_id}/respond", json=body,
                                headers=self.headers(user))

    def assert_error(self, response, status, code):
        self.assertEqual(response.status_code, status)
        self.assertEqual(set(response.json), {"error"})
        self.assertEqual(response.json["error"]["code"], code)

    # --- creation ---
    def test_employee_creates_escalation_preserving_context(self):
        response = self.create()
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json["status"], "open")
        self.assertEqual(response.json["assigned_role"], "people_operations")
        detail = self.client.get(f"/api/escalations/{response.json['escalation_id']}",
                                 headers=self.headers(self.employee)).json
        self.assertEqual(detail["question"], "What policy applies?")
        self.assertEqual(detail["country"], "US")
        self.assertEqual(detail["source_ids"], [self.us_source_id])
        self.assertEqual(detail["sources"][0]["source_id"], self.us_source_id)
        self.assertEqual(detail["context"], {"category": "leave"})
        self.assertEqual(detail["responses"], [])

    def test_prior_answer_is_preserved(self):
        eid = self.create(prior_answer="Earlier answer").json["escalation_id"]
        detail = self.client.get(f"/api/escalations/{eid}", headers=self.headers(self.employee))
        self.assertEqual(detail.json["prior_answer"], "Earlier answer")

    def test_client_cannot_spoof_reserved_context(self):
        eid = self.create(context={"assigned_role": "people_function_leader",
                                   "responses": [{"x": 1}]}).json["escalation_id"]
        self.assertEqual(self.respond(eid, self.leader, response="a", action="resolve").status_code, 404)
        self.assertEqual(self.respond(eid, self.writer, response="a", action="resolve").status_code, 200)

    def test_create_validation_failures(self):
        for overrides, status in (
            ({"question": ""}, 422), ({"question": None}, 422), ({"country": None}, 422),
            ({"source_ids": "50"}, 422), ({"source_ids": [True]}, 422),
            ({"context": []}, 422), ({"extra": 1}, 422),
            ({"source_ids": [999999]}, 404), ({"country": "GB"}, 403),
            ({"source_ids": [self.gb_source_id]}, 404),
        ):
            with self.subTest(overrides=overrides):
                self.assertEqual(self.create(**overrides).status_code, status)

    def test_non_json_body_is_rejected(self):
        response = self.client.post("/api/escalations", data="x", headers=self.headers(self.employee))
        self.assertEqual(response.status_code, 415)

    def test_only_employees_create(self):
        for user in (self.writer, self.pbp, self.leader):
            self.assert_error(self.create(user), 403, "forbidden")

    # --- authentication ---
    def test_unauthenticated_requests_are_rejected(self):
        for method, path in (("post", "/api/escalations"), ("get", "/api/escalations"),
                             ("get", "/api/escalations/1"), ("post", "/api/escalations/1/respond")):
            with self.subTest(path=path, method=method):
                self.assertEqual(getattr(self.client, method)(path).status_code, 401)

    # --- listing / access ---
    def test_employee_sees_only_own_history(self):
        mine = self.create().json["escalation_id"]
        other = self.create(self.gb_employee, country="GB",
                            source_ids=[self.gb_source_id]).json["escalation_id"]
        result = self.client.get("/api/escalations", headers=self.headers(self.employee)).json
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0], {
            "escalation_id": mine, "status": "open", "question": "What policy applies?"})
        self.assertEqual((result["page"], result["page_size"]), (1, 20))
        self.assert_error(self.client.get(f"/api/escalations/{other}",
                          headers=self.headers(self.employee)), 404, "NOT_FOUND")

    def test_reviewer_scope_is_role_and_country(self):
        us = self.create().json["escalation_id"]
        gb = self.create(self.gb_employee, country="GB",
                         source_ids=[self.gb_source_id]).json["escalation_id"]
        listed = lambda user: [i["escalation_id"] for i in self.client.get(
            "/api/escalations", headers=self.headers(user)).json["items"]]
        self.assertEqual(listed(self.writer), [us])
        self.assertEqual(listed(self.gb_ops), [gb])
        self.assertEqual(listed(self.pbp), [])
        self.assertEqual(listed(self.leader), [])
        self.assertEqual(self.client.get(f"/api/escalations/{us}",
                         headers=self.headers(self.pbp)).status_code, 404)
        self.assertEqual(self.client.get(f"/api/escalations/{gb}",
                         headers=self.headers(self.writer)).status_code, 404)

    def test_pagination_and_filter(self):
        ids = [self.create().json["escalation_id"] for _ in range(3)]
        page = self.client.get("/api/escalations?page=2&page_size=2",
                               headers=self.headers(self.employee)).json
        self.assertEqual((page["total"], len(page["items"]), page["page"]), (3, 1, 2))
        self.respond(ids[0], self.writer, response="Done", action="resolve")
        resolved = self.client.get("/api/escalations?status=resolved",
                                   headers=self.headers(self.employee)).json
        self.assertEqual([i["escalation_id"] for i in resolved["items"]], [ids[0]])
        for query in ("page=0", "page=x", "page_size=101", "status=bogus"):
            with self.subTest(query=query):
                self.assertEqual(self.client.get(f"/api/escalations?{query}",
                                 headers=self.headers(self.employee)).status_code, 422)

    # --- reviewer actions ---
    def test_resolve_flow_updates_employee_view_and_audits(self):
        eid = self.create().json["escalation_id"]
        response = self.respond(eid, self.writer, response="See the policy owner.", action="resolve")
        self.assertEqual(response.json, {"escalation_id": eid, "status": "resolved"})
        detail = self.client.get(f"/api/escalations/{eid}", headers=self.headers(self.employee)).json
        self.assertEqual(detail["status"], "resolved")
        self.assertEqual(detail["responses"][0]["response"], "See the policy owner.")
        self.assertEqual(detail["responses"][0]["responder_role"], "people_operations")
        self.assertNotIn("responder_id", detail["responses"][0])
        with Session(self.engine) as session:
            self.assertIn("escalation_resolve", [
                a.action for a in session.scalars(select(AuditRecord))])

    def test_request_clarification_status_name(self):
        eid = self.create().json["escalation_id"]
        response = self.respond(eid, self.writer, response="Which site?", action="request_clarification")
        self.assertEqual(response.json["status"], "awaiting_clarification")
        listed = self.client.get("/api/escalations?status=awaiting_clarification",
                                 headers=self.headers(self.employee)).json
        self.assertEqual(listed["total"], 1)
        # A reviewer may still resolve after clarification.
        self.assertEqual(self.respond(eid, self.writer, response="ok", action="resolve").json["status"], "resolved")

    def test_forward_hands_off_to_leader(self):
        eid = self.create().json["escalation_id"]
        response = self.respond(eid, self.writer, response="Needs leader.", action="forward")
        self.assertEqual(response.json["status"], "forwarded")
        self.assertEqual(self.client.get(f"/api/escalations/{eid}",
                         headers=self.headers(self.leader)).json["assigned_role"], "people_function_leader")
        self.assertEqual(self.client.get(f"/api/escalations/{eid}",
                         headers=self.headers(self.writer)).status_code, 404)
        self.assertEqual(self.respond(eid, self.leader, response="Handled", action="resolve").json["status"], "resolved")

    def test_forward_to_business_partner(self):
        eid = self.create().json["escalation_id"]
        self.assertEqual(self.respond(eid, self.writer, response="Over to you", action="forward",
                                      target_role="people_business_partner").status_code, 200)
        self.assertEqual(self.respond(eid, self.pbp, response="Done", action="resolve").status_code, 200)

    def test_forwarded_case_appears_in_new_reviewer_list_only(self):
        eid = self.create().json["escalation_id"]
        self.respond(eid, self.writer, response="Over to you", action="forward",
                     target_role="people_business_partner")
        ids = lambda user: [i["escalation_id"] for i in self.client.get(
            "/api/escalations", headers=self.headers(user)).json["items"]]
        self.assertEqual(ids(self.pbp), [eid])
        self.assertEqual(ids(self.writer), [])
        self.assertEqual(ids(self.employee), [eid])

    def test_respond_requires_json_body(self):
        eid = self.create().json["escalation_id"]
        response = self.client.post(f"/api/escalations/{eid}/respond", data="x",
                                    headers=self.headers(self.writer))
        self.assertEqual(response.status_code, 415)

    def test_respond_failures(self):
        eid = self.create().json["escalation_id"]
        for body, status in (
            ({"response": "x", "action": "approve"}, 422), ({"response": "", "action": "resolve"}, 422),
            ({"response": "x"}, 422), ({"action": "resolve"}, 422),
            ({"response": "x", "action": "forward", "target_role": "employee"}, 422),
            ({"response": "x", "action": "resolve", "status": "open"}, 422),
        ):
            with self.subTest(body=body):
                self.assertEqual(self.respond(eid, self.writer, **body).status_code, status)
        self.assertEqual(self.respond(999999, self.writer, response="x", action="resolve").status_code, 404)

    def test_forbidden_and_hidden_responses(self):
        eid = self.create().json["escalation_id"]
        self.assert_error(self.respond(eid, self.employee, response="x", action="resolve"), 403, "forbidden")
        self.assert_error(self.respond(eid, self.pbp, response="x", action="resolve"), 404, "NOT_FOUND")
        self.assert_error(self.respond(eid, self.gb_ops, response="x", action="resolve"), 404, "NOT_FOUND")
        self.assertEqual(self.session.get(Escalation, eid).status, "open")

    def test_resolved_escalation_cannot_be_changed(self):
        eid = self.create().json["escalation_id"]
        self.respond(eid, self.writer, response="Done", action="resolve")
        self.assert_error(self.respond(eid, self.writer, response="Again", action="resolve"), 409, "CONFLICT")

    def test_inactive_user_token_is_rejected(self):
        headers = self.headers(self.employee)
        with Session(self.engine) as session, session.begin():
            session.get(type(self.employee), self.employee.id).is_active = False
        self.assertEqual(self.client.get("/api/escalations", headers=headers).status_code, 401)


class EscalationApiTests(EscalationApiMixin, RepositoryTestCase):
    def setUp(self):
        super().setUp()


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "TEST_DATABASE_URL is not set")
class PostgreSQLEscalationApiTests(EscalationApiMixin, PostgreSQLTestCase):
    pass


if __name__ == "__main__":
    unittest.main()
