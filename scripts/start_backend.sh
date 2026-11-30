#!/bin/sh
set -eu

python -m alembic upgrade head

if [ "${SEED_DEMO_DATA:-false}" = "true" ]; then
  python - <<'PY'
from sqlalchemy import func, select
from app.db import Category, Country, Policy, User, get_db
from app.db.seed.sample_data import seed_sample_data

with get_db() as session:
    counts = [session.scalar(select(func.count()).select_from(model))
              for model in (Country, Category, User, Policy)]
    if not any(counts):
        seed_sample_data(session)
        print("Created synthetic demo policies and identities.")
    else:
        print("Existing data found; skipped demo policy seeding.")
PY
  python seed_demo_users.py
fi

exec python -m flask --app auth_app run --host=0.0.0.0
