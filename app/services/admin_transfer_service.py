"""CSV policy transfers through the shared policy repository."""

import csv
import io

from app.db.policy_repository import ValidationError, required_text


CSV_COLUMNS = ("policy_id", "title", "country", "category_id", "content", "summary", "effective_at")
MAX_IMPORT_BYTES = 10 * 1024 * 1024


def import_policies(repository, user, file):
    if file is None or not file.filename or not file.filename.lower().endswith(".csv"):
        raise ValidationError("A CSV file is required.")
    raw = file.stream.read(MAX_IMPORT_BYTES + 1)
    if len(raw) > MAX_IMPORT_BYTES:
        raise ValidationError("CSV file exceeds 10 MB.")
    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if reader.fieldnames != list(CSV_COLUMNS):
            raise ValidationError("CSV headers must match the documented columns in order.")
        rows = list(reader)
    except (UnicodeDecodeError, csv.Error) as error:
        raise ValidationError("CSV must be valid UTF-8 CSV.") from error
    if not rows or len(rows) > 1000:
        raise ValidationError("CSV must contain between 1 and 1000 records.")

    actor = repository._user(user, {"people_operations", "people_function_leader"})
    prepared = []
    policy_ids = set()
    for line, row in enumerate(rows, start=2):
        if None in row or any(value is None for value in row.values()):
            raise ValidationError(f"CSV row {line} has the wrong number of fields.")
        try:
            category_id = int(row["category_id"])
            policy_id = int(row["policy_id"]) if row["policy_id"] else None
        except ValueError as error:
            raise ValidationError(f"CSV row {line} has an invalid ID.") from error
        required_text(row["title"], "title", 300)
        required_text(row["content"], "content")
        if row["country"] != actor.country:
            raise ValidationError(f"CSV row {line} must use your assigned country.")
        repository._category(category_id)
        if policy_id is not None:
            if policy_id in policy_ids:
                raise ValidationError(f"CSV row {line} repeats a policy ID.")
            policy_ids.add(policy_id)
            policy = repository._policy(policy_id, actor)
            repository._editable(policy)
        effective_at = row["effective_at"] or None
        repository._effective_at(effective_at)
        prepared.append((policy_id, row, category_id, effective_at))

    updates = []
    for policy_id, row, category_id, effective_at in prepared:
        sources = [{"title": row["title"], "source_type": "internal", "excerpt": row["content"],
                    "metadata": {"origin": "csv_import"}}]
        if policy_id is None:
            policy = repository.create_policy(
                row["title"], row["country"], category_id, row["content"], actor,
                summary=row["summary"] or None, sources=sources,
            )
            policy_id = policy.id
        changes = {
            "title": row["title"], "country": row["country"], "category_id": category_id,
            "content": row["content"], "summary": row["summary"] or None,
            "effective_at": effective_at, "sources": sources,
        }
        update = repository.save_proposed_update(policy_id, changes, actor)
        updates.append(update.update_id)
    audit = repository.record_audit("admin_import", actor.id, "user", actor.id, "success")
    repository.session.flush()
    return {"transfer_id": audit.audit_id, "status": "completed", "imported_count": len(rows),
            "rejected_count": 0, "update_ids": updates}


def export_policies(repository, user, country=None):
    actor = repository._user(user, {"people_operations", "people_function_leader"})
    if country is not None and country != actor.country:
        raise ValidationError("Country must match your assigned country.")
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=CSV_COLUMNS, lineterminator="\n")
    writer.writeheader()
    page = 1
    while True:
        batch = repository.get_visible_policies(actor, country=country, page=page, page_size=100)
        for policy in batch["items"]:
            version = repository.get_current_policy_version(policy.id, actor)
            writer.writerow({"policy_id": policy.id, "title": policy.title, "country": policy.country,
                             "category_id": policy.category_id, "content": version.content,
                             "summary": version.summary or "", "effective_at":
                             version.effective_at.isoformat() if version.effective_at else ""})
        if page * 100 >= batch["total"]:
            break
        page += 1
    repository.record_audit("admin_export", actor.id, "user", actor.id, "success")
    return output.getvalue()
