# Employment-Policy-Advisor
Cloud-based, country-specific employment policy search and AI advisory system for Sabre Corporation / SE 4485.

## Run the backend locally

These steps run the Flask backend with synthetic demo data. The React client and other planned features are still being integrated. Python 3.10 or later, PostgreSQL, and a Gemini API key are needed for the complete demo.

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

To restart this container later, use `docker start policy-advisor-db`. If you already have PostgreSQL, use a dedicated empty demo database and matching credentials instead. See [DATABASE_HANDOFF.md](DATABASE_HANDOFF.md) for more database details.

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

The first seed requires empty tables and creates synthetic policies and identity records. The second creates login accounts for the four roles. The demo employee account is `employee@example.test` with password `demo-password`. Use synthetic data only. Do not run demo seeding against a production database.

### 4. Configure Gemini and start Flask

Create a Gemini API key in [Google AI Studio](https://aistudio.google.com/apikey). Set the following variables in the same terminal. Replace the placeholder locally and keep the key out of Git and shared messages. The export command can be saved in shell history.

```bash
export POLICY_AI_API_KEY='YOUR_GEMINI_API_KEY'
export POLICY_AI_MODEL='gemini-3.5-flash-lite'
python -m flask --app auth_app run
```

The API runs at `http://127.0.0.1:5000`. The app reads environment variables from the shell and does not automatically load `.env.example`. A new terminal needs its own exports. Gemini is used by both the advisor and document extraction. Model availability and API quota depend on the Google account. Uploads are stored under `instance/private_documents` by default, or in the directory set by `POLICY_DOCUMENT_DIR`.

### 5. Check login and search

Leave Flask running and open a second terminal:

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

Without `TEST_DATABASE_URL`, 43 live PostgreSQL tests are skipped. To run them, create a **separate disposable database**, for example in the Docker container above:

```bash
docker exec policy-advisor-db createdb -U demo_user policy_advisor_test
export TEST_DATABASE_URL='postgresql+psycopg://demo_user:demo_password@localhost:5432/policy_advisor_test'
python -m unittest discover -s tests -v
```

The PostgreSQL tests create and drop their own uniquely named schemas in the test database. Do not point `TEST_DATABASE_URL` at production. The authentication tests use mocked user lookup, and the repository HTTP tests use a synthetic authentication callback. Live advisor and document extraction checks require Gemini configuration.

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
