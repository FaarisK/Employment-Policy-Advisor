"""Run with python -m app.db.seed.sample_data --confirm-demo-database."""

import argparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.db.models import Category, Country, Policy, User
from app.db.policy_repository import ConflictError, PolicyRepository


def seed_sample_data(session: Session) -> dict[str, int]:
    """Seed an empty demo database through the same approval path as the services."""
    if session.scalar(select(func.count()).select_from(User)) or session.scalar(
        select(func.count()).select_from(Policy)
    ) or session.scalar(select(func.count()).select_from(Country)) or session.scalar(
        select(func.count()).select_from(Category)
    ):
        raise ConflictError("Demo seeding requires empty user, policy, country and category tables.")
    session.add_all([
        Country(code="US", name="United States"),
        Country(code="GB", name="United Kingdom"),
        Country(code="CA", name="Canada"),
        Category(name="leave", description="Synthetic leave examples."),
        Category(name="benefits", description="Synthetic benefits examples."),
    ])
    session.flush()
    users = {}
    for country in ("US", "GB"):
        for role in ("employee", "people_operations", "people_business_partner",
                     "people_function_leader"):
            user = User(
                display_name=f"Demo {country} {role.replace('_', ' ')}",
                email=f"{country.lower()}.{role}@example.test", country=country, role=role,
            )
            session.add(user)
            users[country, role] = user
    session.flush()
    repository = PolicyRepository(session)
    ids = {}
    for country in ("US", "GB"):
        writer = users[country, "people_operations"]
        leader = users[country, "people_function_leader"]
        policy = repository.create_policy(
            f"Example {country} Leave Policy", country, "leave",
            "Synthetic leave example, first edition. Not employment advice.",
            writer, summary="Demonstration only.",
            sources=[{
                "title": f"Synthetic {country} leave source", "source_type": "internal",
                "excerpt": "Synthetic leave example, first edition.",
                "section": "Example eligibility", "metadata": {"demo": True},
            }],
        )
        update = repository.save_proposed_update(policy.id, {"change_reason": "Demo review"}, writer)
        repository.publish_approved_version(update.update_id, leader)
        update = repository.save_proposed_update(policy.id, {
            "content": "Synthetic leave example, second edition. Not employment advice.",
            "change_reason": "Demonstrate preserved history",
            "sources": [{
                "title": f"Synthetic {country} leave source", "source_type": "internal",
                "excerpt": "Synthetic leave example, second edition.",
                "section": "Example eligibility", "metadata": {"demo": True, "edition": 2},
            }],
        }, writer)
        repository.publish_approved_version(update.update_id, leader)
        ids[f"{country.lower()}_approved_policy"] = policy.id
    draft = repository.create_policy(
        "Example Draft Benefits Policy", "US", "benefits",
        "Unapproved synthetic benefits text; never authoritative.",
        users["US", "people_operations"],
    )
    ids["draft_policy"] = draft.id
    return ids


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed an empty, non-production demo database.")
    parser.add_argument("--confirm-demo-database", action="store_true", required=True)
    parser.parse_args()
    with get_db() as session:
        ids = seed_sample_data(session)
    print(f"Created synthetic demo data: {ids}")


if __name__ == "__main__":
    main()
