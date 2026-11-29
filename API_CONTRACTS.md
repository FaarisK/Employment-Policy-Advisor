# Employment Policy Advisor — Shared API Contracts & Integration Handoffs

**SE 4485 · Group 2 · Sabre Corporation · Final demo: December 1, 2026**  
**Status:** PROPOSED BASELINE — everyone must review and approve these interfaces by **November 20**.  
**Read alongside:** [Implementation Plan.pdf](Implementation%20Plan.pdf) (the team's four-page coding assignment PDF). The PDF defines **who implements what**; this file defines **how the pieces connect, shared data formats, handoffs, and acceptance checks**. The detailed design and final requirements remain the functional source of truth.

> **Important:** Endpoints, field names, method signatures, and date targets below are **proposed team agreements**, not proof that code already exists or sponsor-approved implementation decisions. Once approved, do not silently rename them. Propose changes through a pull request and notify dependent owners.

## 1. Decisions the team needs to lock first (November 19–20)

| Decision | Proposed default for this contract | Who confirms |
|---|---|---|
| API prefix and serialization | `/api`; JSON request/response; UTF-8; snake_case fields | All backend owners + Fadel |
| Authentication transport | Bearer access token in `Authorization: Bearer <token>`; store token in React memory, not `localStorage`; no real employee data in demo | Malik + Fadel + Dana |
| Roles | `employee`, `people_operations`, `people_business_partner`, `people_function_leader`; manager uses employee permissions unless sponsor says otherwise | Malik + all |
| Policy states | `draft`, `pending_review`, `pending_approval`, `approved`, `rejected`, `archived` | Zain + Maham + Osman |
| Country IDs and dates | ISO 3166-1 alpha-2 country strings (`US`, `GB`); UTC ISO-8601 timestamps | Zain + all |
| Primary key types | Integer IDs for policy, document, update, escalation and user in this demo | Zain + all |
| Approved policy storage | PostgreSQL stores records, versions, and source metadata; file bytes in configured secure storage with a DB reference | Zain + Maham + Dana |
| AI provider and document types | Team-selected approved service; confirm PDF/DOCX and any size limits rather than assuming | Osman + Maham |
| Demo hosting | One shared Flask API URL and React URL; CORS/secrets configured for chosen hosting | Dana + Fadel + all |

If the group prefers secure server sessions instead of bearer tokens, **update this entire contract before implementation** (frontend credentials, login response, CSRF, and tests). Never mix two authentication approaches unintentionally.

## 2. Common rules for EVERY endpoint

- Base URL locally: `http://localhost:5000/api` (proposed). Production: `https://<deployed-host>/api` with HTTPS. React reads `VITE_API_BASE_URL` from configuration.
- All private routes require authentication. Flask validates permissions **server-side**, not just by hiding React controls. Use one shared decorator/helper from Malik.
- All successful JSON responses use the shapes shown below; errors always use `{ "error": { "code": "...", "message": "..." } }`.
- Typical codes: `200` success; `201` created; `202` accepted for asynchronous processing; `400` bad input; `401` not logged in; `403` forbidden; `404` not found or not visible; `409` conflict; `413` oversized upload; `422` validation failure; `500` server fault; `503` dependency unavailable.
- Do not send stack traces, raw secrets, full sensitive policy text, or employee records in error responses/logs.
- JSON requests use `Content-Type: application/json`; **document and import uploads** use `multipart/form-data`.
- Paginated collection response: `{ "items": [...], "total": 0, "page": 1, "page_size": 20 }` unless explicitly overridden below.
- All policy retrieval and advisor results must filter on **both approved/current status and user visibility**. Never provide unapproved policy content as authoritative answers.
- For demo/testing, use synthetic accounts and non-sensitive policy examples, not real Sabre employee or confidential policy data.
- Do not edit another owner's data schema or endpoint behavior unilaterally; use a PR and update this file.

### Shared data models (names/types must match)

```json
{
  "user": {
    "id": 1, "display_name": "Demo Employee",
    "role": "employee", "country": "US"
  },
  "policy": {
    "id": 12, "title": "Example Leave Policy", "country": "US",
    "category": "leave", "status": "approved", "current_version": 2,
    "summary": "Demonstration policy only"
  },
  "source": {
    "source_id": 50, "policy_id": 12, "version": 2,
    "title": "Example Leave Policy", "excerpt": "Example approved text",
    "section": "Eligibility"
  }
}
```

`policy_id`, `document_id`, `update_id`, `escalation_id`, `source_id` are distinct fields. Do not confuse a document upload with an approved policy. `status` values are **different by resource** (see below). `country` is a code, not a free-text name. The team should agree which fields can be null and whether IDs are integers before migrations land.

## 3. Endpoint contracts by owner

All paths below are relative to `/api`. Example payloads illustrate **shapes**, not actual employment policy guidance. Fields listed as required must be accepted consistently by backend and frontend.

### A. Malik — Authentication & authorization

**POST `/auth/login`** (public):

```jsonc
// request
{ "email": "employee@example.test", "password": "demo-password" }
// 200 response (proposed bearer-token option)
{ "access_token": "<opaque-or-JWT-token>", "user": { "id": 1, "display_name": "Demo Employee", "role": "employee", "country": "US" } }
```

**GET `/auth/me`** (authenticated): `{ "user": { "id": 1, "display_name": "Demo Employee", "role": "employee", "country": "US" } }`.  
**POST `/auth/logout`** (authenticated): `{ "success": true }`; token invalidation semantics must be agreed with Malik (short token expiry or server-side revocation).  
**Backend shared helper:** `require_roles(*roles)` (or one agreed equivalent) and `current_user()`; endpoints must also perform **record-level access checks**.  
**Owner handoff:** give Fadel a demo account for each role, a working login flow, and the precise client authentication instructions; give every backend owner the authorization helper and user claims/schema.

### B. Zain — PostgreSQL, policies and version management

**GET `/policies`** (authorized, visible policies) with optional `country`, `category`, `page`, `page_size` → `{ "items": [Policy], "total": 1, "page": 1, "page_size": 20 }`.  
**GET `/policies/{policy_id}`** → `{ "policy": Policy, "sources": [Source] }` (permission-filtered).  
**POST `/policies`** (People Operations or authorized leader) → `201 { "policy": Policy }`; new content remains `draft`/pending, never auto-approved.  
**PUT `/policies/{policy_id}`** (authorized) → `{ "policy": Policy, "approval_required": true }` for substantive proposed changes. Must not overwrite an approved version until approval workflow authorizes publication.  
**PATCH `/policies/{policy_id}/archive`** (authorized) → `{ "policy_id": 12, "status": "archived" }` with version/audit history.

**Internal Python repository interfaces** (names are suggested; settle with dependent owners before coding):

```python
get_visible_policies(user, country=None, category=None, query=None)
get_approved_policy_passages(user, question, country=None, category=None)
get_policy_version(policy_id, version, user)
create_pending_document(metadata, storage_ref)
save_extraction(document_id, extracted_fields)
save_proposed_update(policy_id, changes, submitted_by)
publish_approved_version(update_id, approved_by)  # transactional
create_escalation(record)
record_audit(action, actor_id, target_type, target_id, result)
```

**Handoff:** publish migrations + seed script + model definitions and callable repository methods first; don't force Osman, Maham, Faaris, or Dana to query tables directly in incompatible ways. Coordinate the `users` table with Malik.

### C. Osman — Policy search & AI advisor

**GET `/policies/search?query=leave&country=US&category=leave`** (authenticated):

```json
{ "results": [
  { "id": 12, "title": "Example Leave Policy", "country": "US",
    "category": "leave", "current_version": 2,
    "summary": "Demonstration policy only" }
] }
```

**POST `/advisor/ask`** (authenticated):

```jsonc
// request
{ "question": "What is the leave policy?", "country": "US", "category": "leave", "previous_question": null }
// 200 — supported answer, example only
{ "status": "answered", "answer": "See the applicable approved policy.",
  "sources": [{ "source_id": 50, "policy_id": 12, "version": 2,
    "title": "Example Leave Policy", "excerpt": "Example approved text", "section": "Eligibility" }],
  "can_escalate": true }
// 200 — not enough approved evidence
{ "status": "insufficient_information", "answer": null, "sources": [], "can_escalate": true }
```

Also permit `status: "needs_clarification"` when context is missing; service failure uses `503` error envelope. **Never label unsupported AI output as an official answer.** Supply source IDs that Zain's DB can resolve and escalation context Faaris can store.  
**Handoff:** example requests/responses, citations shape, uncertainty statuses, and tested endpoints for Fadel and Faaris.

### D. Maham — Document upload, extraction review, approval

**POST `/documents/upload`** (People Operations or authorized leader, `multipart/form-data`): fields `file`, `country`, `category`, `title` → `201 { "document_id": 20, "status": "pending_review" }` or `202` if extraction is queued.  
**GET `/documents/{document_id}/extraction`** (authorized reviewer):

```json
{ "document_id": 20, "status": "pending_review",
  "original_filename": "example-policy.pdf",
  "fields": [{ "name": "eligibility", "value": "Example text", "source_page": 1 }] }
```

**PUT `/documents/{document_id}/review`** (authorized reviewer):

```jsonc
// request
{ "fields": [{ "name": "eligibility", "value": "Corrected example text", "source_page": 1 }], "submit_for_approval": true }
// response
{ "document_id": 20, "review_status": "reviewed", "update_id": 30, "update_status": "pending_approval" }
```

**GET `/updates/{update_id}`** (authorized leader) → `{ "update_id": 30, "policy_id": 12, "status": "pending_approval", "proposed_changes": { ... } }`.  
**POST `/updates/{update_id}/decision`** (People Function Leader only):

```jsonc
// request
{ "decision": "approve", "comment": "Reviewed" }
// response
{ "update_id": 30, "status": "approved", "published_version": 3 }
```

Reject request uses `"decision": "reject"` with required `comment`, response `"status": "rejected"`, `"published_version": null`. Only **approval** publishes a new approved version and only through Zain's transactional repository method. If AI extraction fails, retain original upload and permit manual review.  
**Handoff:** publish document/update model fields and review/approval status values to Zain; expose endpoints and demo review/leader accounts to Fadel.

### E. Faaris — Escalation management

**POST `/escalations`** (employee):

```jsonc
// request — no personally sensitive example content
{ "question": "What policy applies?", "country": "US",
  "prior_answer": null, "source_ids": [50], "context": { "category": "leave" } }
// 201 response
{ "escalation_id": 40, "status": "open", "assigned_role": "people_operations" }
```

**GET `/escalations`** (authenticated; filtered by owner/assigned role) → `{ "items": [ { "escalation_id": 40, "status": "open", "question": "What policy applies?" } ], "total": 1, "page": 1, "page_size": 20 }`.  
**GET `/escalations/{escalation_id}`** (request owner or authorized reviewer) → request context, sources, status and permitted response history.  
**POST `/escalations/{escalation_id}/respond`** (assigned authorized reviewer):

```jsonc
// request
{ "response": "Please consult the applicable policy owner.", "action": "resolve" }
// response
{ "escalation_id": 40, "status": "resolved" }
```

Also support `action: "request_clarification"` (status `awaiting_clarification`) and `action: "forward"` (status `forwarded`, authorized leader target). Initial routing goes to **People Operations**; People Business Partners can handle appropriately assigned escalations. `source_ids` refer to Osman's citation IDs; retain the original question/context rather than losing it.  
**Handoff:** give Fadel reviewer and employee flows, escalation status enum, and demo records. Align source ID format with Osman and policy/user relationships with Zain/Malik.

### F. Dana — Administration, audit, integration and deployment

For the demo, People Operations and People Function Leaders may import and export
policies, view audit records, and create or list backups. Only People Function
Leaders may restore. All actions use the authenticated user and policy access is
restricted to that user's country. Audit results are restricted to the current
country of the recorded actor.

Policy import and export use UTF-8 CSV with these headers in this exact order:

```csv
policy_id,title,country,category_id,content,summary,effective_at
```

`policy_id` is empty for a new policy and is a positive existing policy ID for
an edit. `category_id` is an existing active category ID. `title`, `country`,
`category_id`, and `content` are required. `summary` and `effective_at` may be
empty. A supplied `effective_at` must be a timezone-aware ISO-8601 timestamp.
The import accepts up to 1,000 rows and 10 MB. It validates the complete file
before creating any records and commits the batch atomically. Each row creates a
pending approval update, with its IDs returned in `update_ids`. The imported
content is recorded as an internal CSV source. Export includes current approved
policies and their content; it does not preserve all source metadata or history.

**GET `/admin/audit`** returns up to 100 of the latest country-scoped audit
records as `{ "items": [...] }`. Administrative attempts are recorded as
success, denied, or failure when an authenticated persisted actor is available.

**POST `/admin/import`** (authorized People Operations/admin; `multipart/form-data`, `file`) →
`{ "transfer_id": 60, "status": "completed", "imported_count": 5, "rejected_count": 0 }`. Imported content must be validated first and **must not bypass review/approval** for new policy content. Define and publish sample CSV headers/JSON format with Zain and Maham.  
**GET `/admin/export?country=US&format=csv`** (authorized) → downloadable CSV (or agreed JSON format) with `Content-Disposition`; only permitted data.  
**POST `/admin/backup`** (authorized administrator; explicit confirmation required):

```jsonc
// request
{ "confirm": true }
// response (synchronous demo option)
{ "backup_id": 70, "status": "completed", "validated": true }
```

**GET `/admin/backups`** (authorized) → `{ "items": [{ "backup_id": 70, "created_at": "2026-11-25T18:00:00Z", "validated": true }] }`.  
**POST `/admin/restore`** (authorized admin; explicit confirmation):

```jsonc
// request
{ "backup_id": 70, "confirm": true }
// response
{ "restore_id": 71, "status": "completed", "validated": true }
```

If the operation is long-running, use `202 {"operation_id": ..., "status": "running"}` and agree on `GET /admin/operations/{operation_id}` before building frontend progress indicators. Restore must check integrity and have a recoverable failure plan, not partially replace the active database. Log actor, action, timestamp, target, and result. Never expose server backup files through public static URLs.  
**Handoff:** publish scripts/README for database setup, `.env.example` without real secrets, deployment command, test entry point, and a working staging URL to everyone. Dana coordinates integration; **each feature owner fixes their own feature's integration defects**.

### G. Fadel — React client expectations (consumes every team's APIs)

- Centralize calls in `api.js` using `VITE_API_BASE_URL` and the single approved auth transport; display messages from the shared error envelope.
- Screens: login, dashboard, search and refine, AI question/answer with clickable source details, escalations, upload/review/approval, policy management, admin. Show only actions appropriate to role, but never rely on frontend hiding for security.
- Implement loading and error/permission-denied states; use mock JSON following these **exact** contract shapes until endpoints are available.
- Ensure a source link resolves an authorized policy/version and escalation submission preserves the question and `source_ids`.
- **Handoff:** tell every backend owner when a React screen is connected and provide one screenshot or test result for success and one failure case.

## 4. Individual owners, deadlines, and prerequisites

These are **proposed completion deadlines** for the responsibilities in [Implementation Plan.pdf](Implementation%20Plan.pdf). Dates refer to **November 2026** unless stated otherwise. Everyone starts independent work immediately; a prerequisite is needed for *integration*, not necessarily for writing initial code with fixtures or mocks.

| Owner | Assigned component | Must deliver by | Required earlier handoff(s) |
|---|---|---|---|
| **Zain** | PostgreSQL schema, migrations, sample data, repository methods | **Nov 20** (foundation); **Nov 22** (policy CRUD/version APIs) | Coordinate shared user fields/roles with Malik and policy fields/statuses with Osman and Maham |
| **Malik** | Login/logout, authentication, reusable server-side role and record access checks | **Nov 21** (working auth interfaces); **Nov 22** (tests/integration-ready) | Zain's agreed user model; confirm token/session choice with Fadel |
| **Osman** | Approved policy search, AI advisor, citations, uncertainty responses | **Nov 23** (working API); **Nov 25** (tested and merged) | Zain's approved-policy/source retrieval by Nov 22 and Malik's permission helper |
| **Maham** | Document upload, AI extraction, human review, approval/rejection, version publication | **Nov 24** (working API); **Nov 25** (tested and merged) | Zain's policy/document/update models and publish interface by Nov 22–23; Malik's permissions |
| **Faaris** | Escalation creation, routing, reviewer actions, history, status | **Nov 24** (working API); **Nov 25** (tested and merged) | Zain's escalation persistence; Malik's access checks; Osman's advisor-to-escalation payload by Nov 23 |
| **Dana** | Import/export, backup/restore, audit, automated integration tests, deployment | **Nov 25** (admin API); **Nov 28** (integrated tests and deployment) | Zain's DB schema/migrations, Malik's access checks, Maham's approval/import rules by Nov 22–23; all feature endpoints for final tests |
| **Fadel** | React screens, role-aware states, backend API integration | **Nov 25** (screens ready); **Nov 27** (live integration complete) | Everyone's agreed endpoint shapes by Nov 20; Malik's login; working backend feature APIs by Nov 24–25 |

**Shared milestones:** Nov 20 — contracts approved; Nov 25 — all feature PRs ready/merged; Nov 27 — end-to-end flows connected; Nov 28 — tested deployed build; Nov 30 — demo rehearsal/code freeze; **Dec 1 — final presentation and demo**.

### Integration order: who needs what, and when

**These are handoff deadlines, not start dates.** Work in parallel with mocks; don't wait idly for whole subsystems to finish.

| Handoff target | Provider → Consumer | Exact dependency | Needed by | Consumer can start meanwhile |
|---|---|---|---|---|
| Shared contract | All → All | Lock naming, auth choice, models, response codes; create `.env.example` | **Nov 20** | Scaffold routes/screens/tests |
| Database foundation | Zain → Malik, Osman, Maham, Faaris, Dana | User/policy/version/document/escalation model decisions, migrations, sample data, repository signatures | **Nov 20–21** | Use fixture objects and a stub repository |
| Auth middleware | Malik → all backend owners, Fadel | `require_roles`, current user, login/me/logout, demo role accounts | **Nov 21–22** | Mock user principal and authorization outcomes |
| Approved policy read | Zain → Osman | Approved + permission-filtered policy passage lookup and source/version IDs | **Nov 22** | Test search/AI against fixture passages |
| Proposed update publication | Zain ↔ Maham | Document/update schemas; transactional publish approved version | **Nov 22–23** | Validate/extract/review without publishing |
| AI escalation handoff | Osman → Faaris | `question`, `country`, `prior_answer`, `source_ids`, uncertainty statuses | **Nov 23** | Build escalation DB/service with sample payload |
| Data format and permissions | Zain + Malik + Maham → Dana | Import column types, role checks, policy state/approval rules, backup schema | **Nov 22–23** | Build parser/validator, admin routes, deployment baseline |
| Frontend API integration | All backend owners → Fadel | Functional routes and sample success/error JSON | **Nov 24–25** | Build screens against mocks now |
| Feature code merged | Each owner → shared branch | Passing unit tests, documented routes, seeded demo paths | **Nov 25** | — |
| System integrated | Fadel + each backend owner → Dana | Working end-to-end role-based flows | **Nov 27** | Dana configures deployment and integration tests earlier |
| Deployment / acceptance | Dana + all → whole team | Tested deploy, sample accounts, smoke tests, reproducible setup | **Nov 28** | — |
| Demo freeze / rehearsal | All | No new features; repair blockers; presentation and demo rehearsal | **Nov 30** | — |
| Presentation | All | Live or locally reproducible demo | **Dec 1** | — |

**Critical path:** shared schema/auth → approved policy access → search/AI + upload/approval → UI integration → test/deploy. Escalations and admin flows can progress in parallel once the contracts are fixed.

## 5. Minimum acceptance criteria before a feature is called "done"

1. Endpoint URL/method, required request fields, response shape, and required role match this file.
2. One successful scenario **and** one invalid/unauthorized/failure scenario are tested.
3. All protected APIs reject unauthenticated/unauthorized requests server-side.
4. Database changes use the shared models/migrations; no unapproved content leaks into official search/answers.
5. A PR includes a concise description, setup notes, tests or demo steps, and any contract change.
6. The owner has tested with Fadel's React UI where applicable. **Dana is not the default owner for fixing someone else's route.**
7. The feature works with sample data in the agreed shared environment (not only on the developer's machine).

## 6. Integration smoke tests to run by November 28

- **Employee:** login → search approved policies by country → ask a question → see source/version → insufficient answer → submit escalation → see status.
- **Reviewer:** login as an appropriately authorized reviewer → open assigned escalation → request clarification or resolve → employee receives updated status.
- **Policy governance:** People Operations uploads demo document → reviews/edits extraction → leader approves → new policy version becomes searchable; rejected version remains unpublished.
- **Administration:** authorized role imports a valid sample file → rejects invalid sample → exports permitted records → performs validated backup and documented restore test.
- **Security:** employee denied upload/approval/restore; restricted policy hidden; failed login recorded; no secrets exposed in responses.
- **Resilience:** AI outage/empty retrieval shows uncertainty; invalid upload does not corrupt approved policies; restore failure leaves consistent state.

## 7. How to propose a change

Open a PR editing `API_CONTRACTS.md` **before** changing a shared endpoint or model. In the PR say: old field/route, proposed new one, impacted owners, migration/compatibility plan, and tests. Get approval from both the provider and consumer of the affected interface. For demo week, prefer keeping the interface stable rather than redesigning it.

