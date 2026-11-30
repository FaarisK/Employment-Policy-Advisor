# Employment-Policy-Advisor
Cloud-based, country-specific employment policy search and AI advisory system for Sabre Corporation / SE 4485.

## Run the application locally

These steps run the application with synthetic demo data. You need Python 3.10 or later, PostgreSQL, Node.js 20.19 or later in the 20.x series or Node.js 22.12 or later, and a Gemini API key for the AI advisor and document extraction.

### 1. Install dependencies

Run these commands from the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

### 2. Start a local PostgreSQL database

One option is Docker Desktop. Start Docker Desktop, then create a new demo database container:

```bash
docker run --detach --name policy-advisor-db \
  --publish 127.0.0.1:5432:5432 \
  --env POSTGRES_USER=demo_user \
  --env POSTGRES_PASSWORD=demo_password \
  --env POSTGRES_DB=policy_advisor \
  postgres:16
```

Wait until this command reports `accepting connections`:

```bash
docker exec policy-advisor-db pg_isready -U demo_user -d policy_advisor
```

If the container already exists, use `docker start policy-advisor-db` to restart it instead of running `docker run` again. If you already have PostgreSQL, use a dedicated empty demo database and matching credentials instead. See [DATABASE_HANDOFF.md](DATABASE_HANDOFF.md) for more database details.

### 3. Configure and seed the demo database

In the terminal where Flask will run, export the database URL and a local JWT secret:

```bash
export DATABASE_URL='postgresql+psycopg://demo_user:demo_password@localhost:5432/policy_advisor'
export JWT_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
```

On a fresh, empty demo database, run the migrations and both seed scripts in this order:

```bash
python -m alembic upgrade head
python -m app.db.seed.sample_data --confirm-demo-database
python seed_demo_users.py
```

For an existing demo database, run `python -m alembic upgrade head` to apply any new migrations and keep its existing data. Do not repeat the sample-data seed against populated tables. The demo user script can be run again to create missing accounts.

The first seed requires empty tables and creates synthetic policies and identity records. The second creates login accounts for the four roles. The demo employee account is `employee@example.test` with password `demo-password`. Use synthetic data only. Do not run demo seeding against a production database.

All four seeded accounts use `demo-password`:

| Role | Email |
| --- | --- |
| Employee | `employee@example.test` |
| People Operations | `operations@example.test` |
| People Business Partner | `partner@example.test` |
| People Function Leader | `leader@example.test` |

### 4. Configure Gemini and start Flask

Create a Gemini API key in [Google AI Studio](https://aistudio.google.com/apikey). Set the following variables in the same terminal. Replace the placeholder locally and keep the key out of Git and shared messages. The export command can be saved in shell history.

```bash
export POLICY_AI_API_KEY='YOUR_GEMINI_API_KEY'
export POLICY_AI_MODEL='gemini-3.5-flash-lite'
python -m flask --app auth_app run
```

The API runs at `http://127.0.0.1:5000`. The app reads environment variables from the shell and does not automatically load `.env.example`. A new terminal needs its own exports. Gemini is used by both the advisor and document extraction. Model availability and API quota depend on the Google account. Uploads are stored under `instance/private_documents` by default, or in the directory set by `POLICY_DOCUMENT_DIR`.

### Start the React frontend

Keep Flask running and open a second terminal at the repository root. Install the frontend dependencies once, then start the development server:

```bash
cd frontend
npm install
npm run dev
```

Open the local URL printed by Vite, normally `http://localhost:5173/`. Keep both terminals and PostgreSQL running. Sign in with a demo account and search for `leave` to check the connection. The frontend proxies `/api` requests to Flask on `127.0.0.1:5000`.

If port 5000 is already in use, for example by macOS Control Center, either free that port or run Flask on port 15021 with a temporary frontend proxy. In the Flask terminal, after setting the same environment variables described above, run:

```bash
python -m flask --app auth_app run --host 127.0.0.1 --port 15021
```

In the frontend terminal, from the `frontend` directory, run the following instead of `npm run dev`:

```bash
node --input-type=module -e 'import { createServer } from "vite"; import react from "@vitejs/plugin-react"; const server = await createServer({ configFile: false, plugins: [react()], server: { host: "127.0.0.1", port: 5173, strictPort: true, proxy: { "/api": { target: "http://127.0.0.1:15021", changeOrigin: true } } } }); await server.listen(); server.printUrls();'
```

Open `http://127.0.0.1:5173/`. This proxy setting lasts only while that frontend process is running.

### 5. Check login and search

Leave Flask running and open another terminal. These commands use the default Flask port 5000. If using the port 15021 workaround above, replace `5000` with `15021` in each URL:

```bash
TOKEN=$(curl -fsS http://127.0.0.1:5000/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"employee@example.test","password":"demo-password"}' \
  | python3 -c 'import json,sys; print(json.load(sys.stdin)["access_token"])')

curl -sS http://127.0.0.1:5000/api/auth/me \
  -H "Authorization: Bearer $TOKEN"

curl -sS 'http://127.0.0.1:5000/api/policies/search?query=leave&country=US&category=leave' \
  -H "Authorization: Bearer $TOKEN"

curl -sS http://127.0.0.1:5000/api/advisor/ask \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"question":"What does the example leave policy say?","country":"US","category":"leave"}'
```

The search should return the synthetic US leave policy. With Gemini configured, the advisor can return its approved excerpt and citation. Tokens expire after one hour, so log in again if necessary.

### 6. Run tests

With the virtual environment active:

```bash
python -m unittest discover -s tests -v
python -m pytest test_auth.py -v
```

Without `TEST_DATABASE_URL`, live PostgreSQL tests are skipped. To run them, create a **separate disposable database**, for example in the Docker container above:

```bash
docker exec policy-advisor-db createdb -U demo_user policy_advisor_test
export TEST_DATABASE_URL='postgresql+psycopg://demo_user:demo_password@localhost:5432/policy_advisor_test'
python -m unittest discover -s tests -v
```

The PostgreSQL tests create and drop their own uniquely named schemas in the test database. Do not point `TEST_DATABASE_URL` at production. The authentication tests use mocked user lookup, and the repository HTTP tests use a synthetic authentication callback. Live advisor and document extraction checks require Gemini configuration.

### Administration

The administration API supports CSV policy import and export, audit viewing, and PostgreSQL backup and restore. The exact CSV headers and role permissions are in [API_CONTRACTS.md](API_CONTRACTS.md). Imports produce pending approval updates. A People Function Leader must approve each update before its content becomes searchable.

Backups require the `pg_dump`, `pg_restore`, and `psql` client utilities and a database user with the permissions needed to back up and restore the database. Use client tools compatible with the PostgreSQL server version. Backups are stored in `POLICY_BACKUP_DIR`, which defaults to `instance/private_backups`. They contain the entire database, including user records. Document bytes are stored separately in `POLICY_DOCUMENT_DIR` and require separate backup. Restore replaces database contents and runs as one transaction. Test backup and restore against a disposable database before using them in a shared environment.

### Docker Compose backend demo

The Compose setup runs PostgreSQL and Flask with persistent named volumes for database data, uploads, and backups. It applies migrations at backend startup. Set `SEED_DEMO_DATA=true` only for a synthetic demo database. On startup, synthetic policy data is seeded only when the relevant tables are empty, and demo login accounts are created if missing.

```bash
export POSTGRES_USER='demo_user'
export POSTGRES_PASSWORD='demo_password'
export POSTGRES_DB='policy_advisor'
export DATABASE_URL='postgresql+psycopg://demo_user:demo_password@db:5432/policy_advisor'
export JWT_SECRET_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
export SEED_DEMO_DATA=true
export POLICY_AI_API_KEY='YOUR_GEMINI_API_KEY'
export POLICY_AI_MODEL='gemini-3.5-flash-lite'
docker compose up --build -d
docker compose ps
```

The Compose backend binds to `127.0.0.1:5000`. Stop any other server using that port first. Reuse the same PostgreSQL credentials when restarting an existing database volume. `docker compose down` stops the services and preserves the named volumes. Avoid `docker compose down -v` unless intentionally deleting the local database and stored files.

The Compose setup covers the backend and database. Start React separately using the frontend instructions above. If the frontend accesses Flask directly from a different origin, set `CORS_ALLOWED_ORIGINS` to a comma-separated list of its exact origins, such as `http://localhost:5173`.

## Demo recording walkthrough

Each presenter should test their complete segment before recording, use synthetic data, and record a screen capture with voice narration. Aim for 30–60 seconds per segment. When running separately, each presenter has their own local database, so create any escalation or upload needed for your own segment. Use **Sign out** to switch demo accounts.

1. **Malik — Employee login.** Sign in as the employee and explain the role-based access shown in the interface.
2. **Fadel — Employee dashboard.** Show the employee navigation and open Policy Search.
3. **Zain — Policy search.** Search for `leave`, filter by United States and Leave, and open the current approved policy.
4. **Osman — AI Advisor.** Ask what the example US leave policy says and show the answer and source. Ask an unsupported question and show the insufficient-information response or escalation option. Check Gemini access before recording.
5. **Faaris — Escalation.** As the employee, submit a synthetic unanswered question. Sign in as People Operations, open and respond to or resolve it, then return to the employee account to show the status and response.
6. **Maham — Document review and approval.** As People Operations, upload a synthetic policy PDF or DOCX, review and correct the extracted information, and submit it for approval. Sign in as the People Function Leader to approve it. Check document extraction and the complete workflow before recording.
7. **Dana — Administration.** Sign in with an authorized account, demonstrate a tested administration feature such as CSV export or audit history, and wrap up the presentation.

Confirm each demonstrated feature works in your local setup before recording. Live AI responses and extraction depend on the configured provider and available quota.

## Development Guidelines

All team members must follow these two documents:

1. **[Implementation Plan](Implementation%20Plan.pdf)** — Defines each member's coding responsibilities and expected deliverables.
2. **[API Contracts](API_CONTRACTS.md)** — Defines the shared API endpoints, request/response formats, dependencies, and individual deadlines.

### GitHub Workflow

- Each team member must create their **own feature branch** before starting development.
- Do not push code directly to `main`.
- Follow the shared API contracts to ensure components work together.
- Coordinate with teammates responsible for any dependencies.
- Submit a pull request when your assigned functionality is complete.
- Test your functionality before requesting a merge.
- Communicate blockers or delays as soon as possible.

**Important Deadlines:**
- November 20 — API contracts and shared interfaces finalized.
- November 25 — All assigned features completed.
- November 27 — Frontend and backend fully integrated.
- November 28 — Integration testing and deployment completed.
- November 30 — Final demo rehearsal and code freeze.
- **December 1 — Final presentation and demo.**
