"""Fast persistence tests; live PostgreSQL tests use an isolated disposable schema."""

import os
import subprocess
import sys
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timezone
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.autogenerate import compare_metadata
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import (
    AuditRecord, Base, Category, ConflictError, Document, NotFoundError, Policy,
    PolicyRepository, PolicySource, PolicyUpdate, PolicyVersion, PermissionDataError,
    User, ValidationError,
)
from app.db.database import get_database_url
from app.db.seed.sample_data import seed_sample_data

ROOT = Path(__file__).resolve().parents[1]


class RepositoryTestCase(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")

        @event.listens_for(self.engine, "connect")
        def configure_sqlite(connection, _):
            connection.isolation_level = None
            connection.execute("PRAGMA foreign_keys = ON")

        @event.listens_for(self.engine, "begin")
        def begin_sqlite(connection):
            connection.exec_driver_sql("BEGIN")

        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine, expire_on_commit=False)
        with self.session.begin():
            self.ids = seed_sample_data(self.session)
        self.repo = PolicyRepository(self.session)
        self.employee = self.user("US", "employee")
        self.writer = self.user("US", "people_operations")
        self.leader = self.user("US", "people_function_leader")
        self.gb_leader = self.user("GB", "people_function_leader")
        self.policy_id = self.ids["us_approved_policy"]

    def user(self, country, role):
        return self.session.scalar(select(User).where(User.country == country, User.role == role))

    def tearDown(self):
        self.session.close()
        self.engine.dispose()


class RepositoryTests(RepositoryTestCase):
    def proposal(self, content="Synthetic revised leave text"):
        return self.repo.save_proposed_update(self.policy_id, {
            "content": content, "sources": [{
                "title": "Reviewed synthetic source", "source_type": "internal",
                "excerpt": content, "metadata": {"demo": True},
            }],
        }, self.writer)

    def test_visible_only_approved_current_and_own_country(self):
        for role in ("employee", "people_operations", "people_business_partner",
                     "people_function_leader"):
            result = self.repo.get_visible_policies(self.user("US", role))
            self.assertEqual(result["total"], 1)
            self.assertEqual([p.id for p in result["items"]], [self.policy_id])
            self.assertEqual(result["items"][0].current_version, 3)
        self.assertEqual(self.repo.get_visible_policies(self.employee, country="GB")["total"], 0)
        self.assertEqual(self.repo.get_visible_policies(self.employee, category="benefits")["total"], 0)
        self.assertEqual(self.repo.get_visible_policies(self.employee, query="second edition")["total"], 1)
        self.assertEqual(self.repo.get_visible_policies(self.employee, query="%")["total"], 0)

    def test_pagination_and_validation(self):
        result = self.repo.get_visible_policies(self.employee, page=2, page_size=1)
        self.assertEqual(result, {"items": [], "total": 1, "page": 2, "page_size": 1})
        for kwargs in ({"page": 0}, {"page": True}, {"page_size": 101},
                       {"page_size": -1}, {"status": "draft"}, {"country": "usa"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValidationError):
                self.repo.get_visible_policies(self.employee, **kwargs)

    def test_passages_have_version_bound_sources_and_no_drafts(self):
        passages = self.repo.get_approved_policy_passages(self.employee, "What is the leave policy?")
        self.assertEqual(len(passages), 1)
        passage = passages[0]
        self.assertEqual(passage["version"], 3)
        self.assertIn("second edition", passage["content"])
        self.assertEqual(passage["sources"][0].version, passage["version"])
        self.assertEqual(passage["sources"][0].source_metadata["edition"], 2)
        self.assertEqual(self.repo.get_approved_policy_passages(self.employee, "benefits"), [])
        self.assertEqual(self.repo.get_approved_policy_passages(self.employee, "what is the"), [])

    def test_history_and_hidden_records(self):
        self.assertEqual(
            [v.version_number for v in self.repo.get_policy_versions(self.policy_id, self.employee)],
            [2, 3],
        )
        self.assertEqual(
            [v.version_number for v in self.repo.get_policy_versions(self.policy_id, self.writer)],
            [1, 2, 3],
        )
        with self.assertRaises(NotFoundError):
            self.repo.get_policy_version(self.policy_id, 1, self.employee)
        for user in (self.employee, self.leader):
            with self.assertRaises(NotFoundError):
                self.repo.get_policy_version(self.ids["gb_approved_policy"], 3, user)

    def test_management_metadata_does_not_grant_employee_draft_access(self):
        self.assertEqual(self.repo.get_policy(
            self.ids["draft_policy"], self.writer).status, "draft")
        with self.assertRaises(NotFoundError):
            self.repo.get_policy(self.ids["draft_policy"], self.employee)
        with self.assertRaises(NotFoundError):
            self.repo.get_policy(self.ids["gb_approved_policy"], self.writer)
        self.repo.archive_policy(self.policy_id, self.writer)
        self.assertTrue(self.repo.get_policy(self.policy_id, self.writer).is_archived)
        with self.assertRaises(NotFoundError):
            self.repo.get_policy(self.policy_id, self.employee)

    def test_identity_claims_do_not_grant_permissions(self):
        with self.assertRaises(PermissionDataError):
            self.repo.create_policy("Example", "US", "leave", "Draft", {
                "id": self.employee.id, "role": "people_function_leader", "country": "GB",
            })
        with self.assertRaises(PermissionDataError):
            self.repo.get_visible_policies({"role": "employee", "country": "US"})

    def test_inactive_users_and_inactive_categories(self):
        self.employee.is_active = False
        self.session.flush()
        with self.assertRaises(PermissionDataError):
            self.repo.get_visible_policies(self.employee)
        self.employee.is_active = True
        self.session.scalar(select(Category).where(Category.name == "leave")).is_active = False
        self.session.flush()
        self.assertEqual(self.repo.get_visible_policies(self.employee)["total"], 0)
        with self.assertRaises(NotFoundError):
            self.repo.get_policy_version(self.policy_id, 3, self.employee)

    def test_creation_is_draft_and_validated(self):
        policy = self.repo.create_policy("New example", "US", "leave", "Draft only", self.writer)
        self.assertIsNone(policy.current_version)
        self.assertEqual(policy.status, "draft")
        self.assertEqual(self.repo.get_visible_policies(self.employee)["total"], 1)
        with self.assertRaises(ValidationError):
            self.repo.create_policy("New", "US", "leave", "Text", self.writer, status="approved")
        with self.assertRaises(ValidationError):
            self.repo.create_policy("", "US", "leave", "Text", self.writer)
        with self.assertRaises(ValidationError):
            self.repo.create_policy("New", "US", "nonexistent", "Text", self.writer)
        with self.assertRaises(PermissionDataError):
            self.repo.create_policy("New", "GB", "leave", "Text", self.writer)
        with self.assertRaises(ValidationError):
            self.repo.create_policy("New", "US", "leave", "Text", self.writer, sources={})

    def test_edit_draft_and_snapshot_proposal(self):
        draft_id = self.ids["draft_policy"]
        self.repo.update_policy(draft_id, {"content": "First draft"}, self.writer)
        update = self.repo.save_proposed_update(draft_id, {"summary": "Reviewed snapshot"}, self.writer)
        self.repo.update_policy(draft_id, {"content": "Later unreviewed text"}, self.writer)
        version = self.repo.publish_approved_version(update.update_id, self.leader)
        self.assertEqual(version.content, "First draft")
        self.assertEqual(version.summary, "Reviewed snapshot")

    def test_approved_edits_preserve_published_content_until_approval(self):
        current = self.repo.get_current_policy_version(self.policy_id, self.employee)
        old_content = current.content
        update = self.repo.update_policy(self.policy_id, {
            "title": "Revised title", "content": "Proposed text", "sources": [],
        }, self.writer)
        self.assertIsInstance(update, PolicyUpdate)
        self.assertEqual(current.content, old_content)
        self.assertEqual(update.status, "pending_approval")
        with self.assertRaises(PermissionDataError):
            self.repo.publish_approved_version(update.update_id, self.writer)
        with self.assertRaises(NotFoundError):
            self.repo.publish_approved_version(update.update_id, self.gb_leader)
        version = self.repo.publish_approved_version(update.update_id, self.leader, "Reviewed")
        self.assertEqual(version.version_number, 4)
        self.assertEqual(version.content, "Proposed text")
        self.assertTrue(version.is_current)
        self.assertFalse(current.is_current)
        self.assertEqual(current.content, old_content)
        self.assertEqual(update.published_version, 4)
        self.assertEqual(update.reviewed_by, self.leader.id)
        self.assertEqual(self.repo.get_visible_policies(self.employee)["items"][0].title, "Revised title")
        self.assertEqual(self.session.scalar(select(func.count()).select_from(
            PolicyVersion).where(PolicyVersion.policy_id == self.policy_id,
                                 PolicyVersion.is_current.is_(True))), 1)

    def test_stale_and_repeated_approvals_conflict(self):
        first, second = self.proposal("First proposal"), self.proposal("Second proposal")
        self.repo.publish_approved_version(first.update_id, self.leader)
        with self.assertRaises(ConflictError):
            self.repo.publish_approved_version(first.update_id, self.leader)
        with self.assertRaises(ConflictError):
            self.repo.publish_approved_version(second.update_id, self.leader)
        self.assertEqual(second.status, "pending_approval")

    def test_reject_keeps_current_version(self):
        update = self.proposal()
        with self.assertRaises(ValidationError):
            self.repo.reject_proposed_update(update.update_id, self.leader, "")
        self.repo.reject_proposed_update(update.update_id, self.leader, "Synthetic rejection")
        self.assertEqual(update.status, "rejected")
        self.assertEqual(self.repo.get_current_policy_version(self.policy_id, self.employee).version_number, 3)
        with self.assertRaises(ConflictError):
            self.repo.publish_approved_version(update.update_id, self.leader)

    def test_publication_rolls_back_all_steps_on_audit_failure(self):
        update = self.proposal()
        audits_before = self.session.scalar(select(func.count()).select_from(AuditRecord))
        with patch.object(self.repo, "record_audit", side_effect=RuntimeError("Injected audit failure")):
            with self.assertRaises(RuntimeError):
                self.repo.publish_approved_version(update.update_id, self.leader)
        self.assertEqual(self.repo.get_current_policy_version(self.policy_id, self.employee).version_number, 3)
        self.assertEqual(self.session.get(PolicyUpdate, update.update_id).status, "pending_approval")
        self.assertEqual(self.session.scalar(select(func.count()).select_from(
            PolicyVersion).where(PolicyVersion.policy_id == self.policy_id)), 3)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(AuditRecord)), audits_before)

    def test_caller_rollback_undoes_successful_publication(self):
        update = self.proposal()
        self.session.commit()
        self.repo.publish_approved_version(update.update_id, self.leader)
        self.session.rollback()
        self.assertEqual(self.repo.get_current_policy_version(self.policy_id, self.employee).version_number, 3)
        self.assertEqual(self.session.get(PolicyUpdate, update.update_id).status, "pending_approval")

    def test_content_changes_require_reviewed_citations(self):
        with self.assertRaises(ValidationError):
            self.repo.save_proposed_update(self.policy_id, {"content": "Changed"}, self.writer)
        with self.assertRaises(ValidationError):
            self.repo.save_proposed_update(self.policy_id, {"status": "approved"}, self.writer)
        with self.assertRaises(ValidationError):
            self.repo.save_proposed_update(self.policy_id, {"sources": [{"title": "Invalid"}]}, self.writer)

    def test_versions_never_auto_publish_and_activation_requires_approval(self):
        pending = self.repo.create_policy_version(self.policy_id, "Unreviewed", self.writer)
        self.assertEqual(pending.version_number, 4)
        self.assertEqual(pending.status, "pending_review")
        with self.assertRaises(ValidationError):
            self.repo.set_current_version(self.policy_id, pending.id, self.leader)
        older = self.repo.get_policy_version(self.policy_id, 2, self.employee)
        self.repo.set_current_version(self.policy_id, older.id, self.leader)
        self.assertEqual(self.repo.get_current_policy_version(self.policy_id, self.employee).id, older.id)

    def test_archive_preserves_history_but_hides_authoritative_reads(self):
        update = self.proposal()
        self.repo.archive_policy(self.policy_id, self.writer)
        self.assertEqual(self.repo.get_visible_policies(self.employee)["total"], 0)
        self.assertEqual(self.repo.get_approved_policy_passages(self.employee, "leave"), [])
        with self.assertRaises(NotFoundError):
            self.repo.get_current_policy_version(self.policy_id, self.employee)
        historical = self.repo.get_policy_version(self.policy_id, 3, self.employee)
        self.assertTrue(historical.policy.is_archived)
        self.assertEqual(historical.policy.status, "archived")
        self.assertEqual(len(self.repo.get_policy_versions(self.policy_id, self.employee)), 2)
        with self.assertRaises(ConflictError):
            self.repo.publish_approved_version(update.update_id, self.leader)

    def test_documents_and_extraction_remain_unapproved(self):
        document = self.repo.create_pending_document({
            "file_name": "synthetic.pdf", "file_type": "application/pdf",
            "uploaded_by": self.writer.id, "country": "US",
        }, "private/demo/synthetic.pdf")
        self.assertEqual(document.status, "uploaded")
        fields = {"fields": [{"name": "eligibility", "value": "Synthetic text"}]}
        self.repo.save_extraction(document.document_id, fields, self.writer)
        self.assertEqual(document.status, "extraction_review")
        fields["fields"][0]["value"] = "Changed outside repository"
        self.assertEqual(document.extracted_fields["fields"][0]["value"], "Synthetic text")
        with self.assertRaises(NotFoundError):
            self.repo.save_extraction(document.document_id, {}, self.gb_leader)
        with self.assertRaises(PermissionDataError):
            self.repo.save_extraction(document.document_id, {}, self.employee)
        document.status = "approved"
        self.session.flush()
        with self.assertRaises(ConflictError):
            self.repo.save_extraction(document.document_id, {}, self.writer)
        self.assertEqual(self.repo.get_visible_policies(self.employee)["total"], 1)

    def test_escalations_preserve_context_and_check_sources(self):
        source = self.repo.get_policy_version(self.policy_id, 3, self.employee).sources[0]
        escalation = self.repo.create_escalation({
            "question": "Synthetic question", "submitted_by": self.employee.id,
            "prior_answer": "Synthetic prior answer", "source_ids": [source.source_id],
            "context": {"category": "leave"}, "assigned_to": self.writer.id,
        })
        self.assertEqual(escalation.status, "open")
        self.assertEqual(escalation.previous_answer, "Synthetic prior answer")
        self.assertEqual(escalation.context["source_ids"], [source.source_id])
        gb_source = self.repo.get_policy_version(
            self.ids["gb_approved_policy"], 3, self.gb_leader).sources[0]
        with self.assertRaises(NotFoundError):
            self.repo.create_escalation({
                "question": "Synthetic", "submitted_by": self.employee.id,
                "source_ids": [gb_source.source_id],
            })

    def test_database_constraints(self):
        for version_number, status, current in ((3, "draft", False), (99, "draft", True)):
            with self.subTest(version=version_number), self.assertRaises(IntegrityError):
                with self.session.begin_nested():
                    self.session.add(PolicyVersion(
                        policy_id=self.policy_id, version_number=version_number,
                        content="Invalid", status=status, is_current=current,
                    ))
                    self.session.flush()
        with self.assertRaises(IntegrityError):
            with self.session.begin_nested():
                self.session.add(PolicyVersion(
                    policy_id=self.policy_id, version_number=99, content="Invalid",
                    status="approved", is_current=True, approved_by=self.leader.id,
                    approved_at=self.repo.get_current_policy_version(
                        self.policy_id, self.employee).approved_at,
                ))
                self.session.flush()
        with self.assertRaises(IntegrityError):
            with self.session.begin_nested():
                self.session.add(PolicySource(
                    policy_id=self.policy_id, version=999,
                    title="Invalid reference", source_type="internal",
                ))
                self.session.flush()

    def test_seed_rejects_repeat_without_duplicate_records(self):
        with self.assertRaises(ConflictError):
            seed_sample_data(self.session)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(User)), 8)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(Policy)), 3)

    def test_failed_sensitive_operations_can_audit_inactive_actors(self):
        self.employee.is_active = False
        self.session.flush()
        audit = self.repo.record_audit(
            "policy_create", self.employee.id, "policy", self.policy_id, "denied")
        self.assertEqual(audit.result, "denied")
        with self.assertRaises(NotFoundError):
            self.repo.record_audit("policy_create", 99999, "policy", self.policy_id, "denied")

    def test_effective_dates_require_timezone(self):
        for date in ("2026-11-21", "not-a-date"):
            with self.subTest(date=date), self.assertRaises(ValidationError):
                self.repo.save_proposed_update(self.policy_id, {"effective_at": date}, self.writer)
        parsed = self.repo._effective_at("2026-11-21T12:00:00-06:00")
        self.assertEqual(parsed.hour, 18)
        self.assertEqual(parsed.tzinfo, timezone.utc)


class ConfigurationTests(unittest.TestCase):
    def test_url_is_explicit_and_postgresql_only(self):
        with patch.dict(os.environ, {}, clear=True), self.assertRaises(RuntimeError):
            get_database_url()
        with patch.dict(os.environ, {"DATABASE_URL": "sqlite://"}), self.assertRaises(ValueError):
            get_database_url()

    def test_postgresql_offline_upgrade_and_downgrade(self):
        env = dict(os.environ, DATABASE_URL="postgresql+psycopg://demo:demo@localhost/demo")
        for arguments in (["upgrade", "head", "--sql"], ["downgrade", "0001:base", "--sql"]):
            result = subprocess.run(
                [sys.executable, "-m", "alembic", *arguments],
                cwd=ROOT, env=env, capture_output=True, text=True, check=True,
            )
            if arguments[0] == "upgrade":
                self.assertIn("CREATE UNIQUE INDEX uq_policy_versions_current", result.stdout)
                self.assertIn("DEFERRABLE INITIALLY DEFERRED", result.stdout)
                self.assertIn("metadata JSONB", result.stdout)
            else:
                self.assertIn("DROP TABLE policies", result.stdout)


class PostgreSQLTestCase(RepositoryTestCase):
    def setUp(self):
        self.schema = f"policy_test_{uuid.uuid4().hex}"
        self.admin_engine = create_engine(os.environ["TEST_DATABASE_URL"])
        with self.admin_engine.begin() as connection:
            connection.execute(text(f'CREATE SCHEMA "{self.schema}"'))
        self.engine = create_engine(os.environ["TEST_DATABASE_URL"], connect_args={
            "options": f"-c search_path={self.schema} -c timezone=UTC",
        })
        self.config = Config(str(ROOT / "alembic.ini"))
        with self.engine.begin() as connection:
            self.config.attributes["connection"] = connection
            command.upgrade(self.config, "head")
        self.session = Session(self.engine, expire_on_commit=False)
        with self.session.begin():
            self.ids = seed_sample_data(self.session)
        self.repo = PolicyRepository(self.session)
        self.employee = self.user("US", "employee")
        self.writer = self.user("US", "people_operations")
        self.leader = self.user("US", "people_function_leader")
        self.gb_leader = self.user("GB", "people_function_leader")
        self.policy_id = self.ids["us_approved_policy"]

    def tearDown(self):
        self.session.close()
        self.engine.dispose()
        with self.admin_engine.begin() as connection:
            # Only the UUID-named schema created by this test is ever removed.
            connection.execute(text(f'DROP SCHEMA "{self.schema}" CASCADE'))
        self.admin_engine.dispose()


@unittest.skipUnless(os.environ.get("TEST_DATABASE_URL"), "Set TEST_DATABASE_URL for live PostgreSQL")
class PostgreSQLTests(PostgreSQLTestCase, RepositoryTests):
    def test_migration_matches_metadata_and_downgrades(self):
        self.session.rollback()
        with self.engine.begin() as connection:
            context = MigrationContext.configure(connection, opts={
                "compare_type": True, "compare_server_default": True,
            })
            self.assertEqual(compare_metadata(context, Base.metadata), [])
            self.config.attributes["connection"] = connection
            command.downgrade(self.config, "base")
            self.assertIsNone(connection.scalar(text("SELECT to_regclass('policies')")))

    def test_concurrent_approvals_publish_only_one_stale_base(self):
        updates = [self.proposal("Concurrent first"), self.proposal("Concurrent second")]
        update_ids = [update.update_id for update in updates]
        leader_id = self.leader.id
        self.session.commit()
        barrier = Barrier(2)

        def publish(update_id):
            with Session(self.engine) as session:
                barrier.wait(timeout=10)
                try:
                    with session.begin():
                        PolicyRepository(session).publish_approved_version(update_id, leader_id)
                    return "approved"
                except ConflictError:
                    return "stale"

        with ThreadPoolExecutor(max_workers=2) as workers:
            outcomes = list(workers.map(publish, update_ids))
        self.assertCountEqual(outcomes, ["approved", "stale"])
        self.assertEqual(self.repo.get_current_policy_version(
            self.policy_id, self.employee).version_number, 4)
        self.assertEqual(self.session.scalar(select(func.count()).select_from(
            PolicyVersion).where(PolicyVersion.policy_id == self.policy_id,
                                 PolicyVersion.is_current.is_(True))), 1)

    def test_concurrent_version_allocations_are_unique(self):
        writer_id = self.writer.id
        self.session.commit()
        barrier = Barrier(2)

        def create(_):
            with Session(self.engine) as session, session.begin():
                barrier.wait(timeout=10)
                return PolicyRepository(session).create_policy_version(
                    self.policy_id, "Synthetic concurrent draft", writer_id).version_number

        with ThreadPoolExecutor(max_workers=2) as workers:
            numbers = list(workers.map(create, range(2)))
        self.assertCountEqual(numbers, [4, 5])

    def test_published_timestamps_are_utc(self):
        update = self.repo.save_proposed_update(
            self.policy_id, {"effective_at": "2026-11-21T12:00:00-06:00"}, self.writer)
        version = self.repo.publish_approved_version(update.update_id, self.leader)
        self.session.commit()
        self.session.refresh(version)
        self.assertEqual(version.effective_at.hour, 18)
        self.assertEqual(version.effective_at.utcoffset().total_seconds(), 0)
        self.assertEqual(version.approved_at.utcoffset().total_seconds(), 0)


if __name__ == "__main__":
    unittest.main()
