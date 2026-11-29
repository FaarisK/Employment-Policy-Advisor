"""PostgreSQL backup and atomic restore using PostgreSQL client utilities."""

import hashlib
import json
import os
import secrets
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy.engine import make_url

from app.db.database import get_database_url
from app.db.policy_repository import NotFoundError, ValidationError, positive_id


class BackupError(Exception):
    """A backup or restore operation could not be completed."""


def backup_directory():
    root = Path(os.environ.get("POLICY_BACKUP_DIR", "instance/private_backups")).resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    return root


def connection_arguments():
    url = make_url(get_database_url())
    if not url.database:
        raise BackupError("Database name is required.")
    args = ["--dbname", url.database]
    if url.host:
        args += ["--host", url.host]
    if url.port:
        args += ["--port", str(url.port)]
    if url.username:
        args += ["--username", url.username]
    env = os.environ.copy()
    if url.password is not None:
        env["PGPASSWORD"] = url.password
    if url.query:
        raise BackupError("Database URL options are not supported for backups.")
    return args, env


def run_client(command, env):
    try:
        subprocess.run(command, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                       check=True, timeout=300)
    except (OSError, subprocess.SubprocessError) as error:
        raise BackupError("PostgreSQL backup utility failed.") from error


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def read_metadata(identifier):
    identifier = positive_id(identifier, "backup_id")
    root = backup_directory()
    metadata_path = root / f"{identifier}.json"
    try:
        with metadata_path.open(encoding="utf-8") as stream:
            metadata = json.load(stream)
    except FileNotFoundError as error:
        raise NotFoundError("Backup not found.") from error
    except (ValueError, OSError) as error:
        raise BackupError("Backup metadata is invalid.") from error
    if metadata.get("backup_id") != identifier or not isinstance(metadata.get("sha256"), str):
        raise BackupError("Backup metadata is invalid.")
    return metadata, root / f"{identifier}.dump"


def create_backup():
    root = backup_directory()
    args, env = connection_arguments()
    identifier = secrets.randbelow(2147483646) + 1
    path = root / f"{identifier}.dump"
    metadata_path = root / f"{identifier}.json"
    archive_created = False
    metadata_created = False
    try:
        descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        archive_created = True
        os.close(descriptor)
        run_client(["pg_dump", "--format=custom", "--no-owner", "--no-privileges",
                    "--file", str(path), *args], env)
        run_client(["pg_restore", "--file", os.devnull, str(path)], env)
        metadata = {"backup_id": identifier, "created_at": datetime.now(timezone.utc).isoformat(),
                    "validated": True, "sha256": digest(path)}
        descriptor = os.open(metadata_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        metadata_created = True
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(metadata, stream)
        return metadata
    except FileExistsError as error:
        if archive_created:
            path.unlink(missing_ok=True)
        raise BackupError("Could not allocate a backup identifier; retry.") from error
    except Exception:
        if archive_created:
            path.unlink(missing_ok=True)
        if metadata_created:
            metadata_path.unlink(missing_ok=True)
        raise


def list_backups():
    results = []
    for path in backup_directory().glob("*.json"):
        if path.stem.isdigit():
            metadata, archive = read_metadata(int(path.stem))
            if archive.is_file():
                results.append({key: metadata[key] for key in ("backup_id", "created_at", "validated")})
    return sorted(results, key=lambda item: item["created_at"], reverse=True)


def restore_backup(identifier, actor_id):
    metadata, path = read_metadata(identifier)
    if not path.is_file() or digest(path) != metadata["sha256"]:
        raise BackupError("Backup integrity check failed.")
    args, env = connection_arguments()
    actor_id = positive_id(actor_id, "actor_id")
    # Append the restore audit to the same transaction as the restored data.
    with tempfile.NamedTemporaryFile(mode="w", dir=backup_directory(), suffix=".sql") as script:
        run_client(["pg_restore", "--clean", "--if-exists", "--no-owner", "--no-privileges",
                    "--file", script.name, str(path)], env)
        with open(script.name, "a", encoding="utf-8") as stream:
            stream.write("\nINSERT INTO public.audit_records (action, actor_id, target_type, target_id, result) "
                         f"VALUES ('admin_restore', {actor_id}, 'backup', {identifier}, 'success');\n")
        run_client(["psql", "--single-transaction", "--set", "ON_ERROR_STOP=1",
                    "--file", script.name, *args], env)
    return {"restore_id": secrets.randbelow(2147483646) + 1, "status": "completed", "validated": True}


def require_confirmation(body):
    if body.get("confirm") is not True:
        raise ValidationError("Explicit confirmation is required.")
