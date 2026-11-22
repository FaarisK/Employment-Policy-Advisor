"""Visible, assertion-backed policy demo; uses isolated data and synthetic auth."""

import json
import os
import unittest

from sqlalchemy.orm import Session

from app.db import PolicyRepository
from tests import test_policy_routes as route_tests
from tests.test_policy_repository import PostgreSQLTestCase, RepositoryTestCase


class PolicyWorkflowDemoTests(RepositoryTestCase):
    def setUp(self):
        super().setUp()
        route_tests.PolicyRouteTests.configure_routes(self)

    def show_http(self, label, response, expected_status):
        print(f"\n{label} -> HTTP {response.status_code}", flush=True)
        self.assertTrue(response.is_json, "The route must return JSON.")
        print(json.dumps(response.json, indent=2), flush=True)
        self.assertEqual(response.status_code, expected_status)
        return response.json

    def publish(self, update_id):
        # Approval is a repository call, not a pretend HTTP approval endpoint.
        with Session(self.engine) as session, session.begin():
            version = PolicyRepository(session).publish_approved_version(
                update_id, self.leader.id, review_comment="Reviewed synthetic demo content.")
            result = {
                "policy_id": version.policy_id, "version": version.version_number,
                "status": version.status, "is_current": version.is_current,
                "content": version.content,
            }
        print("\nLeader approval via repository (not HTTP):", flush=True)
        print(json.dumps(result, indent=2), flush=True)
        self.assertEqual(result["status"], "approved")
        self.assertTrue(result["is_current"])
        return result

    def test_visible_policy_lifecycle(self):
        print(
            f"\n=== VISIBLE POLICY DEMO: {self.engine.dialect.name} ===\n"
            "Synthetic authentication and isolated sample data; no real login or employee data.",
            flush=True,
        )
        original_content = "Synthetic leave text, first edition. Not employment advice."
        revised_content = "Synthetic leave text, second edition. Not employment advice."
        body = {
            "title": "Visible Demo Leave Policy", "country": "US", "category": "leave",
            "content": original_content, "summary": "First synthetic edition.",
            "sources": [{
                "title": "Synthetic demo source", "source_type": "internal",
                "excerpt": original_content, "section": "Demo section",
                "metadata": {"demo": True},
            }],
        }

        self.actor = self.writer.id
        created = self.show_http(
            "People Operations: POST /api/policies",
            self.client.post("/api/policies", json=body), 201,
        )
        policy_id = created["policy"]["id"]
        self.assertEqual(created["policy"]["status"], "draft")
        self.assertIsNone(created["policy"]["current_version"])

        with Session(self.engine) as session:
            repository = PolicyRepository(session)
            policy = repository.get_policy(policy_id, self.writer.id)
            versions = repository.get_policy_versions(policy_id, self.writer.id)
            saved = {
                "id": policy.id, "title": policy.title, "status": policy.status,
                "created_by": policy.created_by, "version": versions[0].version_number,
                "content": versions[0].content,
            }
        print("\nIndependent database read: the draft was actually saved:", flush=True)
        print(json.dumps(saved, indent=2), flush=True)
        self.assertEqual(saved["id"], policy_id)
        self.assertEqual(saved["created_by"], self.writer.id)
        self.assertEqual(saved["content"], original_content)

        self.actor = self.employee.id
        hidden = self.show_http(
            "Employee: draft detail is hidden",
            self.client.get(f"/api/policies/{policy_id}"), 404,
        )
        self.assertEqual(hidden["error"]["code"], "NOT_FOUND")
        listing = self.show_http(
            "Employee: draft is absent from approved listings",
            self.client.get("/api/policies"), 200,
        )
        self.assertNotIn(policy_id, [policy["id"] for policy in listing["items"]])

        with Session(self.engine) as session, session.begin():
            update = PolicyRepository(session).save_proposed_update(
                policy_id, {"change_reason": "Initial synthetic review"}, self.writer.id)
            update_id = update.update_id
        first_approval = self.publish(update_id)
        self.assertEqual(first_approval["version"], 2)
        approved = self.show_http(
            "Employee: approved policy is now retrievable",
            self.client.get(f"/api/policies/{policy_id}"), 200,
        )
        self.assertEqual(approved["policy"]["status"], "approved")
        self.assertEqual(approved["policy"]["current_version"], 2)
        self.assertEqual(approved["sources"][0]["version"], 2)
        self.assertEqual(approved["sources"][0]["excerpt"], original_content)
        visible = self.show_http(
            "Employee: approved policy now appears in listings",
            self.client.get("/api/policies"), 200,
        )
        self.assertIn(policy_id, [policy["id"] for policy in visible["items"]])

        denied = self.show_http(
            "Employee: creating a policy is forbidden",
            self.client.post("/api/policies", json=body), 403,
        )
        self.assertEqual(denied["error"]["code"], "FORBIDDEN")

        self.actor = self.writer.id
        proposed = self.show_http(
            "People Operations: PUT saves a proposal, not an approved replacement",
            self.client.put(f"/api/policies/{policy_id}", json={
                "content": revised_content, "summary": "Second synthetic edition.",
                "sources": [{
                    "title": "Revised synthetic demo source", "source_type": "internal",
                    "excerpt": revised_content, "section": "Demo section",
                    "metadata": {"demo": True, "edition": 2},
                }],
            }), 200,
        )
        self.assertTrue(proposed["approval_required"])
        self.assertEqual(proposed["policy"]["current_version"], 2)
        self.actor = self.employee.id
        unchanged = self.show_http(
            "Employee: previous approved edition remains current while review is pending",
            self.client.get(f"/api/policies/{policy_id}"), 200,
        )
        self.assertEqual(unchanged["policy"]["current_version"], 2)
        self.assertEqual(unchanged["sources"][0]["excerpt"], original_content)

        second_approval = self.publish(proposed["update_id"])
        self.assertEqual(second_approval["version"], 3)
        published = self.show_http(
            "Employee: newly approved edition and matching citation",
            self.client.get(f"/api/policies/{policy_id}"), 200,
        )
        self.assertEqual(published["policy"]["current_version"], 3)
        self.assertEqual(published["policy"]["summary"], "Second synthetic edition.")
        self.assertEqual(published["sources"][0]["version"], 3)
        self.assertEqual(published["sources"][0]["excerpt"], revised_content)

        with Session(self.engine) as session:
            versions = PolicyRepository(session).get_policy_versions(policy_id, self.writer.id)
            history = [{
                "version": version.version_number, "status": version.status,
                "is_current": version.is_current, "content": version.content,
            } for version in versions]
        print("\nIndependent database read: preserved version history:", flush=True)
        print(json.dumps(history, indent=2), flush=True)
        self.assertEqual([version["version"] for version in history], [1, 2, 3])
        self.assertEqual([version["is_current"] for version in history], [False, False, True])
        self.assertEqual(history[1]["content"], original_content)
        self.assertEqual(history[2]["content"], revised_content)

        self.actor = self.writer.id
        archived = self.show_http(
            "People Operations: PATCH archives the policy",
            self.client.patch(f"/api/policies/{policy_id}/archive"), 200,
        )
        self.assertEqual(archived, {"policy_id": policy_id, "status": "archived"})
        self.actor = self.employee.id
        self.show_http(
            "Employee: archived policy is no longer authoritative",
            self.client.get(f"/api/policies/{policy_id}"), 404,
        )
        with Session(self.engine) as session:
            historical = PolicyRepository(session).get_policy_versions(policy_id, self.employee.id)
            self.assertEqual([version.version_number for version in historical], [2, 3])
            self.assertEqual(historical[0].content, original_content)
            self.assertEqual(historical[1].content, revised_content)
        print(
            "\nPASS: creation, persistence, draft hiding, permissions, approval, "
            "proposals, citations, history, and archive assertions all passed.\n",
            flush=True,
        )


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "Set TEST_DATABASE_URL for live PostgreSQL")
class PostgreSQLPolicyWorkflowDemoTests(PolicyWorkflowDemoTests):
    def setUp(self):
        PostgreSQLTestCase.setUp(self)
        route_tests.PolicyRouteTests.configure_routes(self)

    def tearDown(self):
        PostgreSQLTestCase.tearDown(self)
