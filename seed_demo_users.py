from auth_service import create_user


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


def seed_demo_users():
    for demo in DEMO_USERS:
        try:
            create_user(
                email=demo["email"],
                display_name=demo["display_name"],
                password=demo["password"],
                role=demo["role"],
                country=demo["country"],
            )

            print(f"Created: {demo['email']}")

        except ValueError as error:
            print(f"Skipped {demo['email']}: {error}")


if __name__ == "__main__":
    seed_demo_users()