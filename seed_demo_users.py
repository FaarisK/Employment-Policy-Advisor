from app import create_app
from user_model import User
from auth_service import create_user


app = create_app()


DEMO_USERS = [
    {
        "email": "employee@example.test",
        "display_name": "Demo Employee",
        "password": "demo-password",
        "role": "employee",
        "country": "US",
    },
    {
        "email": "operations@example.test",
        "display_name": "Demo People Operations",
        "password": "demo-password",
        "role": "people_operations",
        "country": "US",
    },
    {
        "email": "partner@example.test",
        "display_name": "Demo Business Partner",
        "password": "demo-password",
        "role": "people_business_partner",
        "country": "US",
    },
    {
        "email": "leader@example.test",
        "display_name": "Demo Function Leader",
        "password": "demo-password",
        "role": "people_function_leader",
        "country": "US",
    },
]


with app.app_context():
    from user_model import db

    db.create_all()

    for demo in DEMO_USERS:
        existing = User.query.filter_by(
            email=demo["email"]
        ).first()

        if existing:
            print(f"Already exists: {demo['email']}")
            continue

        create_user(
            email=demo["email"],
            display_name=demo["display_name"],
            password=demo["password"],
            role=demo["role"],
            country=demo["country"],
        )

        print(f"Created: {demo['email']}")


print("Demo users ready.")