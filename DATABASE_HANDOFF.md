# PostgreSQL database handoff

## Integration handoff

`app/db/` provides the repository interfaces described in
[API_CONTRACTS.md](API_CONTRACTS.md) as methods on `PolicyRepository(session)`;
see [service integration](#service-integration) below.
All roles are restricted to their assigned country. Approved edits use
`PolicyUpdate` review snapshots; only People Function Leaders publish or reject.
Services own the transaction and HTTP serialization. `save_extraction` requires
an explicit `reviewed_by` actor, and version activation requires `approved_by`.
These are persistence-level clarifications, not new HTTP endpoints.
Database document states (`uploaded`, `processing`, `extraction_review`) map to
HTTP `pending_review`; escalation `clarification_requested`/`referred` map to
`awaiting_clarification`/`forwarded` in their owning services. Malik still owns
login credentials and authentication; the seeded `users` are identities only.

## Setup

`app/db/` contains SQLAlchemy models, caller-owned sessions, callable repository
methods, Alembic migrations, and synthetic seeds. It contains no routes,
controllers, authentication tokens, AI calls, or file-upload handlers. Policy
HTTP adapters are implemented separately in `app/routes/policy_routes.py`.
Python 3.9+ and PostgreSQL are required.

### Dependencies

The database dependencies are documented here instead of a separate
`requirements.txt` file:

```text
SQLAlchemy>=2.0.36,<3
alembic>=1.14,<2
psycopg[binary]>=3.2,<4
typing_extensions>=4.12,<5
Flask>=3.0,<4
```

Install them directly in your virtual environment:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install \
  'SQLAlchemy>=2.0.36,<3' \
  'alembic>=1.14,<2' \
  'psycopg[binary]>=3.2,<4' \
  'typing_extensions>=4.12,<5' \
  'Flask>=3.0,<4'
```

### Environment configuration

Provision an empty PostgreSQL database and a dedicated database role, then export
`DATABASE_URL` using the template below. Do not use production
credentials or commit local configuration. The URL must use
`postgresql+psycopg://`. This template replaces the separate `.env.example` file;
environment files are not automatically loaded.

```sh
# Synthetic local credentials only. Provision matching credentials in PostgreSQL.
# Export this variable in your shell; this package does not automatically load .env.
export DATABASE_URL='postgresql+psycopg://demo_user:demo_password@localhost:5432/policy_advisor'

# Optional: a disposable PostgreSQL database for integration tests.
# Tests create and remove only their own uniquely named schemas.
# export TEST_DATABASE_URL='postgresql+psycopg://demo_user:demo_password@localhost:5432/policy_advisor_test'
```

### Initialize the database

`alembic.ini` remains in the project because Alembic uses it to locate and run
the database migrations.

```sh
alembic upgrade head
python -m app.db.seed.sample_data --confirm-demo-database
python -m unittest discover -s tests -v
```

Seeding requires empty user/country/category/policy tables and refuses repeat
seeding. It creates eight synthetic user identities (four roles in US and GB),
three countries, two categories, two approved policies with preserved history,
and a draft benefits policy. It does **not** create login passwords or tokens;
Malik owns authentication. Each approved policy's current version is `3`:
version `1` remains the original draft, `2` is the first approved edition, and
`3` is the second approved edition.

## Database entities

An entity represents a kind of record stored in PostgreSQL. Each model in
`app/db/models.py` maps to a database table.

| Entity / table | Purpose |
|---|---|
| `User` / `users` | Stores identity, email, role, country, activity, and timestamps. Passwords and tokens belong to authentication, not this model. |
| `Country` / `countries` | Defines supported country codes and whether they are active. Users and policies reference these controlled codes. |
| `Category` / `categories` | Defines named policy categories, optional descriptions, and activity status. |
| `Policy` / `policies` | Stores stable policy identity and metadata: title, country, category, status, current-version number, archive flag, and creating/updating users. Historical content lives in PolicyVersion. |
| `PolicyVersion` / `policy_versions` | Stores each edition's content, summary, status, approval details, effective date, and current flag. Version numbers are unique within a policy; only approved versions can be marked current. |
| `PolicySource` / `policy_sources` | Stores citations supporting a specific policy and version: title, excerpt, section, source type, storage reference or URI, and JSON metadata. |
| `Document` / `documents` | Stores upload metadata, secure storage references, extracted fields, and review status. It does not store file bytes or automatically create approved policies. |
| `PolicyUpdate` / `policy_updates` | Stores proposed changes awaiting approval, a review snapshot, the base approved version, and the review decision. Approved proposals record their published version number. |
| `Escalation` / `escalations` | Stores questions, context, previous answers, submitting users, assignments, and status. Source IDs are preserved inside context. |
| `AuditRecord` / `audit_records` | Records an action, actor, target type/ID, result, and timestamp. |

One `Policy` can have many `PolicyVersion`, `PolicySource`, and `PolicyUpdate`
records. Each source identifies the exact policy/version it supports. Users
reference countries; policies reference countries and categories. Creating,
submitting, reviewing, approving, uploading, and auditing actors reference users.

`PolicyVersion.id` is a version-row ID. `Policy.current_version` and
`PolicySource.version` are version numbers, not version-row IDs.
Document, update, escalation, source, and policy IDs identify different resources.

## Service integration

```python
from app.db import PolicyRepository, get_db

# authenticated_user_id must come from the authentication layer, never a request body.
with get_db() as session:
    repository = PolicyRepository(session)
    result = repository.get_visible_policies(authenticated_user_id, category="leave")
    # Serialize SQLAlchemy objects in the API/service layer while the session is open.
    # result["items"] contains Policy objects; category is policy.category.name.
```

`get_db()` commits on successful exit and rolls back/cleans up on exceptions.
Repository mutations flush inside savepoints but **never commit independently**.
This makes publication, its audit entry, and any surrounding service work one
atomic unit. A service using `SessionLocal()` directly must commit/rollback and
close it explicitly. Do not use the repository with an autocommit connection.
`check_connection()` returns `True` on success and propagates connection errors.
Connections use UTC and `pool_pre_ping`; all timestamp columns are timezone-aware.

The repository accepts a persisted `User`, integer user ID, or mapping containing
`id`; it reads role, activity, and country from the database instead of trusting
claims supplied by the caller. Every role is restricted to its assigned active
country, as selected for this implementation. Inactive categories/countries are
hidden. Employees cannot view draft/pending/rejected versions; People roles can
review their country's history. Only People Operations and People Function
Leaders can write policies/documents; only People Function Leaders can approve,
reject, or select an already approved historical version.

| Callable on `PolicyRepository(session)` | Return / behavior |
|---|---|
| `get_visible_policies(user, country=None, category=None, query=None, page=1, page_size=20, status=None)` | `{items: list[Policy], total, page, page_size}`; approved/current only, maximum page size 100 |
| `get_approved_policy_passages(user, question, country=None, category=None)` | Native passage dictionaries with policy/version/content and `list[PolicySource]`; lexical relevance, up to 100 policies |
| `get_policy_version(policy_id, version, user)` | Visible `PolicyVersion`, including sources and parent policy/archive flag |
| `get_policy(policy_id, user)` | Country-filtered management metadata; People roles can access unpublished/archived policies, employees only published non-archived policies |
| `get_policy_versions(policy_id, user)` | Visible history ordered by version number |
| `get_current_policy_version(policy_id, user)` | Approved/current version of a non-archived policy |
| `create_policy(title, country, category, content, created_by, summary=None, status="draft", sources=None)` | `Policy` with initial draft/pending-review version, never auto-approved |
| `update_policy(policy_id, changes, updated_by)` | `Policy` for editable draft; otherwise pending `PolicyUpdate` |
| `save_proposed_update(policy_id, changes, submitted_by)` | Pending `PolicyUpdate` with a review snapshot and base approved version |
| `publish_approved_version(update_id, approved_by, review_comment=None)` | New approved/current `PolicyVersion`; also reviews the update and records audit |
| `reject_proposed_update(update_id, reviewed_by, review_comment)` | Rejected `PolicyUpdate`; current policy unchanged |
| `create_policy_version(policy_id, content, created_by, summary=None, change_reason=None, sources=None)` | New non-current pending-review version |
| `set_current_version(policy_id, version_id, approved_by)` | Activates an already approved version; requires a leader and a version row ID |
| `archive_policy(policy_id, archived_by)` | Archived `Policy`; versions and citations remain intact |
| `create_pending_document(metadata, storage_ref)` | Uploaded `Document`; metadata requires `file_name`, `file_type`, `uploaded_by` |
| `save_extraction(document_id, extracted_fields, reviewed_by)` | `Document` in `extraction_review`; fields are a JSON object, corrections allowed |
| `create_escalation(record)` | Open `Escalation`; requires question and submitting user ID |
| `record_audit(action, actor_id, target_type, target_id, result)` | `AuditRecord` in the current transaction |

`category` can be an active category name or ID. Policy change fields are
`title`, `country`, `category` **or** `category_id`, `content`, `summary`,
`effective_at`, `change_reason`, and `sources`. Effective dates are ISO-8601
strings with an explicit timezone. Changing content requires an explicit
reviewed `sources` list (which can be empty when no source is available);
metadata-only proposals copy the previous version's citations.
Sources accept `title`, `source_type` (`document`, `url`, `internal`), optional
`excerpt`, `section`, `storage_ref`, `source_uri`, and JSON `metadata`.
Document sources require a storage reference; URL sources require a URI.

```python
with get_db() as session:
    repository = PolicyRepository(session)
    update = repository.save_proposed_update(
        policy_id,
        {"content": reviewed_content, "sources": reviewed_sources},
        authenticated_writer_id,
    )
    update_id = update.update_id

with get_db() as session:
    published = PolicyRepository(session).publish_approved_version(
        update_id, authenticated_leader_id, review_comment="Reviewed"
    )
    published_version = published.version_number
```

Publication locks the update and policy, allocates unique increasing version
numbers, releases the previous current flag, and activates the new version.
Repeated decisions and stale proposals conflict. The database enforces unique
version numbers, a partial unique current-version index, approved-current
status/provenance, and policy/version foreign-key integrity. There are no
repository methods to delete historical versions.

API owners translate `NotFoundError`, `ConflictError`, `ValidationError`, and
`PermissionDataError` into the shared HTTP error envelope; database connectivity
errors propagate. Not-visible records use the same not-found behavior as missing
records. Failed sensitive operations must be audited by the service in a **new**
unit of work after rollback; an audit in the failed transaction would roll back
too. `record_audit` is an internal trusted-service interface, not a public route.
Uploaded/extracted content is not published implicitly; file bytes stay in
secure external storage. The storage/upload service owns reference validation.

## What the automated tests verify

Repository tests in `tests/test_policy_repository.py` call persistence methods
directly. HTTP tests in `tests/test_policy_routes.py` use Flask's test client,
the real repository, and a synthetic trusted authentication callback.
They do not test real login/token validation or React screens.

The suite runs 84 checks:

- 23 repository checks using an isolated SQLite database.
- 2 configuration/offline PostgreSQL migration checks.
- 27 live PostgreSQL repository checks: the same 23 scenarios plus 4
  PostgreSQL-specific checks.
- 15 policy HTTP checks using SQLite.
- The same 15 policy HTTP checks against live PostgreSQL.
- 1 visible, assertion-backed policy workflow using SQLite, plus the same
  workflow against live PostgreSQL.

| Area | Verified behavior |
|---|---|
| Policy creation | Valid policies start unapproved and stay out of authoritative searches. Invalid fields, automatic approval, unauthorized users, and cross-country creation are rejected. |
| Policy editing | Drafts are editable. Approved edits create pending proposals without overwriting published content. Proposal snapshots remain stable after later draft edits. |
| Approval and rejection | Leader-only publication is checked; approval creates a new version and rejection preserves the existing one. Repeated decisions and stale proposals conflict. |
| Search and visibility | Retrieval requires approved/current content, the user's country, and active country/category records. Filters, literal search text, pagination, and validation are checked. |
| History and citations | Older approved versions remain readable, drafts are hidden from employees, and passage citations reference the correct version. Content changes require explicit reviewed sources. |
| Version activation and archive | Pending versions cannot become current. Approved historical versions can be reactivated. Archiving hides authoritative results while preserving history. |
| Documents | Upload records and extraction corrections remain unapproved. Unauthorized extraction access and re-extraction of reviewed documents are rejected. |
| Escalations and audits | Escalations preserve context, previous answers, and source IDs; cross-country sources are rejected. Denied actions by inactive actors can still be audited. |
| Atomicity | Publication rolls back if audit recording fails. A caller's rollback also undoes successful publication. |
| Database constraints | Duplicate version numbers, unapproved current versions, multiple current versions, and invalid source/version references are rejected. |
| Seed safety | Repeated seeding is rejected without duplicating users or policies. |
| Dates | Effective dates require a timezone and are normalized to UTC. |
| PostgreSQL-specific behavior | Migration/schema equivalence and downgrade, concurrent approval conflicts, unique concurrent version allocation, and stored UTC timestamps are verified. |
| Management reads | People roles can read their country's draft/archive metadata without granting employee access to unpublished or archived policies. |
| HTTP contracts | List/detail/create/update/archive responses have the expected fields and status codes. Sources omit internal storage information. |
| HTTP authentication and authorization | A callback is required; unauthenticated requests are rejected before database access. Employees cannot write, and cross-country writes are blocked. Request bodies cannot override the authenticated actor. |
| HTTP validation and errors | Invalid JSON, unsupported content types, invalid/repeated query parameters, unsupported fields, and out-of-range IDs receive JSON errors. |
| HTTP transaction failures | Database outages return sanitized errors. A failure before commit does not return success or persist a new policy or its audit. |

Every repository test starts with fresh synthetic data. Live PostgreSQL tests
create and remove only their own uniquely named schemas.

Run the suite from the project root with your virtual environment active:

```sh
python -m unittest discover -s tests -v
```

Without `TEST_DATABASE_URL`, the expected result is `OK (skipped=43)`:
41 checks pass, and the 43 live PostgreSQL checks are skipped.
With a working `TEST_DATABASE_URL`, the expected result is `OK`:
all 84 checks pass without skips. Configuration instructions are below.

These tests do not verify real login/token validation, AI answers,
physical file uploads, backup/restore operations, or the React UI.
Those require the owning teammates' implementations and integration tests.

### Visible policy workflow demo

`tests/test_policy_workflow_demo.py` prints the actual JSON responses and
independent database reads instead of displaying only `ok`.
It still asserts expected results, so unexpected behavior fails the test.

```sh
source .venv/bin/activate
python -m unittest discover -s tests -p 'test_policy_workflow_demo.py' -v
```

The output shows authorized draft creation (201), the saved creator/content,
draft hiding (404), publication, approved retrieval and listings (200),
employee creation denial (403), pending edits, preserved approved content,
a second publication, matching citations, historical versions, and archive.
Each step prints its HTTP status and response, or explicitly labels a
repository operation. Approval is a direct repository call because Maham owns
the approval endpoint; this is not a demonstration of a real login or that
endpoint.

Without `TEST_DATABASE_URL`, the SQLite workflow runs and the PostgreSQL
workflow is skipped. With a disposable PostgreSQL test database configured,
both run. The heading identifies the actual database backend. All data and
authentication are synthetic, and the existing test fixtures clean up the
isolated database/schema.

To share this demo through GitHub, upload
`tests/test_policy_workflow_demo.py` into the existing `tests/` folder and
update this handoff. It reuses the already-delivered test fixtures; no
application code or additional dependencies are required.

## Flask policy routes

`app/routes/policy_routes.py` provides a Flask Blueprint, not a separate login
system or a standalone server. All routes stay outside `app/db/`.
Register it in the team's existing Flask application after configuring Malik's
authentication:

```python
from app.routes import create_policy_blueprint

# app is the team's Flask application.
# current_user is Malik's trusted authentication helper, not request-body data.
app.register_blueprint(create_policy_blueprint(current_user))
```

The required callback runs on each request. It returns a persisted `User`,
integer user ID, or mapping containing `id`; `None` means unauthenticated and
returns 401. It can also raise an HTTP authentication error. The repository
rechecks the stored role, country, and activity. There is no development
authentication bypass, user-ID request header, or token implementation here.
The host application remains responsible for global routing errors (404/405),
authentication infrastructure, CORS, and deployment.

| Endpoint | Behavior |
|---|---|
| `GET /api/policies` | Approved/current, country-filtered list with `items`, `total`, `page`, and `page_size`. Accepts `country`, category name, `query`, `page`, `page_size`, and optional `status=approved`. |
| `GET /api/policies/{policy_id}` | Approved/current policy and its public source fields. Draft, archived, missing, and cross-country policies return 404. |
| `POST /api/policies` | People Operations/leader only; returns 201 with a draft or pending-review policy. Requires `title`, `country`, `category` or `category_id`, and `content`. Optional `summary`, `status`, and `sources`. |
| `PUT /api/policies/{policy_id}` | People Operations/leader only; edits an editable draft or saves a pending proposal. Returns the persisted `policy` and `approval_required`; pending proposals also include `update_id`. |
| `PATCH /api/policies/{policy_id}/archive` | People Operations/leader only; returns `policy_id` and `status=archived`, preserving history. Accepts no body or query parameters. |

`update_id` is an additive handoff field on pending-update responses so Maham
can connect the proposal to `/updates/{update_id}` and the approval workflow.
The policy in that response remains the currently persisted policy, not the
unpublished proposed replacement. This addition is documented here without
editing the shared `API_CONTRACTS.md`.

Example create request body:

```json
{
  "title": "Synthetic Leave Policy",
  "country": "US",
  "category": "leave",
  "content": "Synthetic draft text, not employment advice.",
  "summary": "Demonstration only."
}
```

Never send `created_by`, `updated_by`, or approval actors in request bodies;
they come from authenticated server-side identity. PUT accepts the policy
change fields documented above. Approved content changes require an explicit
reviewed `sources` list.

Each route owns one `get_db()` unit of work and serializes objects while the
session is open. Commit finishes before the response is returned.
Repository errors map to 404/409/422/403 with the shared
`{"error": {"code": "...", "message": "..."}}` envelope. Malformed JSON returns
400, unsupported content types return 415, database connection failures return
503, and other SQLAlchemy failures return sanitized 500 errors.

To run just the policy HTTP checks:

```sh
python -m unittest discover -s tests -p 'test_policy_routes.py' -v
```

Without `TEST_DATABASE_URL`, 15 HTTP checks pass and 15 PostgreSQL HTTP checks
are skipped. With it, all 30 HTTP checks run.

## Remaining integration checklist

The database and policy Blueprint are implemented. The following tasks connect
them to the shared application; passing isolated tests does not complete these
integration tasks.

### Team responsibilities

- [ ] **Dana / backend integrators:** Install the documented dependencies in the shared backend environment.
- [ ] **Dana:** Provision a persistent PostgreSQL database, securely configure `DATABASE_URL`, and run `alembic upgrade head`. Seed only an empty demonstration database.
- [ ] **Malik:** Connect real authentication to persisted `User` identities. Implement credential/token validation separately; seeded identities are not working login accounts.
- [ ] **Malik / Flask integrator:** Register `create_policy_blueprint(current_user)` in the shared Flask app. The callback must return a trusted persisted identity or `None`, never an identity taken from request-body fields.
- [ ] **Zain, Malik, Maham, and affected owners:** Confirm country-restricted access, required content/category fields, document/escalation status mappings, and the additive `update_id` in pending-update responses.
- [ ] **Maham:** Implement the update decision endpoints. Approval must call `publish_approved_version`; rejection must call `reject_proposed_update`, using the authenticated leader.
- [ ] **Osman:** Connect search/advisor services to approved/current repository retrieval. Serialize citations and handle missing evidence without treating draft or unsupported content as authoritative.
- [ ] **Faaris:** Connect escalation creation and implement the remaining listing, routing, response/history, and status-transition behavior with coordinated persistence changes.
- [ ] **Fadel:** Connect React to the shared Flask API, handle loading/errors and approval-required responses, and use real authentication. React must not connect directly to PostgreSQL.
- [ ] **Dana / Flask integrator:** Configure CORS, deployment, and global JSON error handling, including routing-level 404/405 errors.
- [ ] **Dana / service owners:** Audit failed sensitive operations in a new transaction after rollback. Authentication failures without a persisted actor need appropriate authentication-layer logging.
- [ ] **All owners:** Run the complete database/HTTP suite against a disposable PostgreSQL database, then perform the connected acceptance flow below.

### Connected acceptance flow

Use synthetic accounts through the real login system, not the tests' mocked
authentication callback.

- [ ] Log in as People Operations and POST a valid policy. Confirm 201, draft status, and the persisted authenticated creator.
- [ ] Log in as an employee and confirm the draft does not appear in listings or approved policy details.
- [ ] Submit the draft for approval through the connected review workflow. Log in as a People Function Leader and approve it; confirm it becomes retrievable.
- [ ] Edit the approved policy. Confirm `approval_required=true` and an `update_id`, while the previously approved content remains authoritative.
- [ ] Approve the proposed change. Confirm a new current version, matching citations, preserved historical content, and an approval audit.
- [ ] Reject another proposal with a comment. Confirm the published version remains unchanged.
- [ ] Verify employees cannot create, update, archive, or approve policies. Verify cross-country policies remain hidden, including from People roles.
- [ ] Archive a policy. Confirm authoritative retrieval excludes it while explicit historical repository reads retain approved history and sources.
- [ ] Confirm malformed requests, expired authentication, stale approvals, and database failures produce appropriate JSON errors rather than success responses.
- [ ] Verify rollback behavior in a disposable environment and confirm failed-operation auditing does not disappear with the rolled-back transaction.

Record integration defects with the responsible owner. Coordinate any schema
or contract changes and update this handoff before declaring the connected
application complete.

## Contract adapters and PostgreSQL verification

The database follows the requested persistence states, not HTTP response
formatting: document `uploaded`/`processing`/`extraction_review` maps to the
contract's `pending_review`; escalation `clarification_requested` maps to
`awaiting_clarification`, and `referred` maps to `forwarded`. The owning services
must implement these mappings. `PolicySource.source_metadata` and
`Document.document_metadata` map to database columns named `metadata`, because
SQLAlchemy reserves that Python attribute name. Escalation creation accepts
`prior_answer` as an alias of `previous_answer` and preserves `source_ids` and
country inside `context`.

Unlike the suggested two-argument extraction method, `save_extraction` requires
the acting reviewer; `set_current_version` likewise requires the approver.
These explicit actors prevent writes and approvals without record-level checks.
For `GET /policies/{id}`, use `get_current_policy_version` and serialize its
`policy` and `sources`; historical citations use `get_policy_version`.
`Policy.current_version` and `PolicySource.version` are version **numbers**, not
version-row IDs. The API computes policy `summary` from its current version.

The default tests use SQLite for fast repository behavior checks and compile
PostgreSQL migration SQL offline. To also exercise the actual migration,
constraints, rollback behavior and schema/model equivalence on PostgreSQL:

```sh
export TEST_DATABASE_URL='postgresql+psycopg://demo_user:demo_password@localhost:5432/policy_advisor_test'
python -m unittest discover -s tests -v
```

Use a disposable database where the test role can create schemas. Each
PostgreSQL test creates and removes only its own UUID-named schema; it does not
drop the database or modify the application's schema. Without
`TEST_DATABASE_URL`, live PostgreSQL tests are explicitly skipped.
`alembic downgrade base` removes all application tables and their data; reserve
it for disposable databases. Future schema changes use
`alembic revision --autogenerate -m "describe change"` and must be reviewed.
