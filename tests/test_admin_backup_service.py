"""Backup metadata, integrity, and transactional restore command tests."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.services import admin_backup_service as backups


class BackupServiceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        settings = {"POLICY_BACKUP_DIR": self.directory.name,
                    "DATABASE_URL": "postgresql+psycopg://test:secret@localhost:5432/test"}
        self.environment = patch.dict(os.environ, settings)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.commands = []

    def client(self, command, env):
        self.commands.append(command)
        if command[0] == "pg_dump":
            Path(command[command.index("--file") + 1]).write_bytes(b"synthetic archive")
        elif command[0] == "pg_restore" and command[command.index("--file") + 1] != os.devnull:
            Path(command[command.index("--file") + 1]).write_text("SELECT 1;\n")
        elif command[0] == "psql":
            self.restore_script = Path(command[command.index("--file") + 1]).read_text()

    def test_backup_list_integrity_and_restore(self):
        with patch.object(backups, "run_client", side_effect=self.client):
            metadata = backups.create_backup()
            self.assertEqual(backups.list_backups()[0]["backup_id"], metadata["backup_id"])
            result = backups.restore_backup(metadata["backup_id"], 2)
        self.assertTrue(result["validated"])
        self.assertIn("admin_restore", self.restore_script)
        self.assertIn("--single-transaction", self.commands[-1])
        self.assertIn("ON_ERROR_STOP=1", self.commands[-1])
        archive = Path(self.directory.name) / f'{metadata["backup_id"]}.dump'
        archive.write_bytes(b"tampered")
        with self.assertRaises(backups.BackupError):
            backups.restore_backup(metadata["backup_id"], 2)

    def test_failed_backup_removes_incomplete_archive(self):
        with patch.object(backups, "run_client", side_effect=backups.BackupError("failed")):
            with self.assertRaises(backups.BackupError):
                backups.create_backup()
        self.assertEqual(list(Path(self.directory.name).iterdir()), [])
