"""Administration routes with real JWT authentication and an isolated database."""

import csv
import io
import os
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from werkzeug.security import generate_password_hash

from app.db import AuditRecord, PolicyUpdate, User
from auth_app import create_app
from tests.test_policy_repository import PostgreSQLTestCase, RepositoryTestCase


class AdminRouteTests(RepositoryTestCase):
    def setUp(self):
        super().setUp()
        for user in self.session.scalars(select(User)):
            user.password_hash = generate_password_hash("synthetic-password")
        self.session.commit()
        factory = sessionmaker(bind=self.engine, expire_on_commit=False)

        @contextmanager
        def database():
            with factory() as session, session.begin():
                yield session

        self.patches = [patch("access_control.SessionLocal", factory),
                        patch("auth_service.SessionLocal", factory),
                        patch("app.routes.admin_routes.get_db", database),
                        patch("app.routes.search_routes.get_db", database),
                        patch("app.routes.upload_routes.get_db", database)]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        self.client = create_app({"TESTING": True, "JWT_SECRET_KEY": "synthetic-secret-key-long-enough"}).test_client()

    def login(self, role):
        response = self.client.post("/api/auth/login", json={
            "email": f"us.{role}@example.test", "password": "synthetic-password"})
        self.assertEqual(response.status_code, 200)
        return {"Authorization": "Bearer " + response.json["access_token"]}

    def upload(self, text, headers):
        return self.client.post("/api/admin/import", headers=headers, data={
            "file": (io.BytesIO(text.encode()), "policies.csv")}, content_type="multipart/form-data")

    def test_import_approval_and_export(self):
        employee = self.login("employee")
        writer = self.login("people_operations")
        leader = self.login("people_function_leader")
        category_id = self.repo.get_policy(self.policy_id, self.writer).category_id
        self.session.rollback()
        text = ("policy_id,title,country,category_id,content,summary,effective_at\n"
                f",Synthetic CSV Leave,US,{category_id},Unique imported nectar456,Example,\n")
        response = self.upload(text, writer)
        self.assertEqual(response.status_code, 201, response.json)
        update_id = response.json["update_ids"][0]
        self.assertEqual(response.json["imported_count"], 1)
        search = "/api/policies/search?query=nectar456"
        self.assertEqual(self.client.get(search, headers=employee).json["results"], [])
        denied = self.client.post(f"/api/updates/{update_id}/decision", headers=employee,
                                  json={"decision": "approve"})
        self.assertEqual(denied.status_code, 403)
        decision = self.client.post(f"/api/updates/{update_id}/decision", headers=leader,
                                    json={"decision": "approve"})
        self.assertEqual(decision.status_code, 200, decision.json)
        self.assertEqual(len(self.client.get(search, headers=employee).json["results"]), 1)
        exported = self.client.get("/api/admin/export?country=US&format=csv", headers=writer)
        self.assertEqual(exported.status_code, 200)
        rows = list(csv.DictReader(io.StringIO(exported.get_data(as_text=True))))
        self.assertTrue(any(row["content"] == "Unique imported nectar456" for row in rows))
        self.assertFalse(any(row["country"] != "US" for row in rows))

    def test_invalid_batch_is_atomic(self):
        writer = self.login("people_operations")
        category_id = self.repo.get_policy(self.policy_id, self.writer).category_id
        self.session.rollback()
        text = ("policy_id,title,country,category_id,content,summary,effective_at\n"
                f",Good,US,{category_id},Synthetic text,,\n"
                f",Invalid,GB,{category_id},Wrong country,,\n")
        response = self.upload(text, writer)
        self.assertEqual(response.status_code, 422)
        self.session.expire_all()
        self.assertEqual(self.repo.get_visible_policies(self.writer, query="Good")["total"], 0)
        self.assertEqual(self.session.scalars(select(PolicyUpdate).where(
            PolicyUpdate.changes["title"].as_string() == "Good")).all(), [])

    def test_permissions_and_failure_audit(self):
        self.assertEqual(self.client.get("/api/admin/export").status_code, 401)
        for role in ("employee", "people_business_partner"):
            response = self.client.get("/api/admin/export", headers=self.login(role))
            self.assertEqual(response.status_code, 403)
        response = self.client.post("/api/admin/restore", headers=self.login("people_operations"),
                                    json={"confirm": True, "backup_id": 1})
        self.assertEqual(response.status_code, 403)
        self.session.expire_all()
        denied = self.session.scalars(select(AuditRecord).where(
            AuditRecord.action.in_(["admin_export", "admin_restore"]),
            AuditRecord.result == "denied")).all()
        self.assertEqual(len(denied), 3)

    def test_existing_policy_edit_keeps_approved_version_until_decision(self):
        writer = self.login("people_operations")
        employee = self.login("employee")
        category_id = self.repo.get_policy(self.policy_id, self.writer).category_id
        self.session.rollback()
        text = ("policy_id,title,country,category_id,content,summary,effective_at\n"
                f"{self.policy_id},Example US Leave Policy,US,{category_id},Revised CSV moon112,,\n")
        response = self.upload(text, writer)
        self.assertEqual(response.status_code, 201, response.json)
        result = self.client.get("/api/policies/search?query=moon112", headers=employee)
        self.assertEqual(result.json["results"], [])
        current = self.client.get("/api/policies/search?query=second%20edition", headers=employee)
        self.assertEqual(len(current.json["results"]), 1)
        update_id = response.json["update_ids"][0]
        result = self.client.post(f"/api/updates/{update_id}/decision",
                                  headers=self.login("people_function_leader"),
                                  json={"decision": "approve"})
        self.assertEqual(result.status_code, 200, result.json)
        result = self.client.get("/api/policies/search?query=moon112", headers=employee)
        self.assertEqual(len(result.json["results"]), 1)

    def test_admin_operations_deny_employee_and_partner(self):
        for role in ("employee", "people_business_partner"):
            headers = self.login(role)
            for path in ("/api/admin/audit", "/api/admin/backups", "/api/admin/export"):
                with self.subTest(role=role, path=path):
                    self.assertEqual(self.client.get(path, headers=headers).status_code, 403)
            for path in ("/api/admin/backup", "/api/admin/restore"):
                with self.subTest(role=role, path=path):
                    self.assertEqual(self.client.post(path, headers=headers,
                                                      json={"confirm": True}).status_code, 403)
            self.assertEqual(self.upload("", headers).status_code, 403)

    def test_backup_confirmation_and_roles(self):
        operations = self.login("people_operations")
        leader = self.login("people_function_leader")
        self.assertEqual(self.client.post("/api/admin/backup", headers=operations,
                                          json={}).status_code, 422)
        with patch("app.routes.admin_routes.create_backup", return_value={
            "backup_id": 12, "created_at": "2026-11-29T00:00:00+00:00", "validated": True}):
            response = self.client.post("/api/admin/backup", headers=operations,
                                        json={"confirm": True})
        self.assertEqual(response.status_code, 200)
        with patch("app.routes.admin_routes.restore_backup", return_value={
            "restore_id": 13, "status": "completed", "validated": True}):
            response = self.client.post("/api/admin/restore", headers=leader,
                                        json={"backup_id": 12, "confirm": True})
        self.assertEqual(response.status_code, 200)

    def test_operations_and_leader_can_read_admin_records(self):
        for role in ("people_operations", "people_function_leader"):
            headers = self.login(role)
            self.assertEqual(self.client.get("/api/admin/audit", headers=headers).status_code, 200)
            self.assertEqual(self.client.get("/api/admin/export", headers=headers).status_code, 200)
            with patch("app.routes.admin_routes.list_backups", return_value=[]):
                self.assertEqual(self.client.get("/api/admin/backups", headers=headers).status_code, 200)

    def test_cors_preflight_is_limited_to_configured_origins(self):
        self.client.application.config["CORS_ALLOWED_ORIGINS"] = "http://localhost:5173"
        response = self.client.options("/api/admin/import", headers={
            "Origin": "http://localhost:5173", "Access-Control-Request-Method": "POST"})
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.headers.get("Access-Control-Allow-Origin"), "http://localhost:5173")
        response = self.client.options("/api/admin/import", headers={"Origin": "http://untrusted.test"})
        self.assertNotIn("Access-Control-Allow-Origin", response.headers)


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "Set TEST_DATABASE_URL for live PostgreSQL")
class AdminPostgreSQLRouteTests(AdminRouteTests, PostgreSQLTestCase):
    """Run the same authenticated HTTP scenarios in a disposable PostgreSQL schema."""

