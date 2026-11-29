"""Operator commands. There is no public sign-up, so the first firm and admin are made here.

    python -m app.cli create-firm --name "Demo & Associates" \\
        --admin-email admin@example.com --admin-name "Asha Admin"

The password is read from an interactive prompt (never from the command line, which would
leak it into shell history and process listings), or from COMPLIANCEPING_ADMIN_PASSWORD
for scripted setups.
"""

import argparse
import getpass
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from app.db.session import get_session_factory
from app.models import Firm, User
from app.services.auth import normalise_email
from app.services.compliance import seed_demo
from app.services.firms import EmailAlreadyRegistered, create_firm_with_admin


def _read_password() -> str:
    env_value = os.environ.get("COMPLIANCEPING_ADMIN_PASSWORD")
    if env_value:
        return env_value
    first = getpass.getpass("Admin password: ")
    if first != getpass.getpass("Repeat password: "):
        raise ValueError("Passwords do not match")
    return first


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create-firm", help="Create a firm and its first admin user")
    create.add_argument("--name", required=True)
    create.add_argument("--admin-email", required=True)
    create.add_argument("--admin-name", required=True)
    create.add_argument("--timezone", default="Asia/Kolkata")
    demo = sub.add_parser(
        "seed-demo",
        help="Create clearly-labelled SAMPLE compliance types and periods (invented dates)",
    )
    demo.add_argument("--admin-email", required=True, help="Email of any user in the target firm")
    args = parser.parse_args(argv)

    if args.command == "seed-demo":
        return _seed_demo(args.admin_email)

    try:
        password = _read_password()
        with get_session_factory()() as db:
            firm, user = create_firm_with_admin(
                db,
                firm_name=args.name,
                admin_email=args.admin_email,
                admin_name=args.admin_name,
                password=password,
                timezone=args.timezone,
            )
            db.commit()
            print(f"Created firm '{firm.name}' ({firm.id}) with admin {user.email}")
    except EmailAlreadyRegistered:
        print("That email address is already registered.", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except OperationalError:
        print(
            "Could not connect to the database. Check DATABASE_URL and that PostgreSQL is running.",
            file=sys.stderr,
        )
        return 3
    return 0


def _seed_demo(email: str) -> int:
    try:
        with get_session_factory()() as db:
            user = db.scalar(select(User).where(func.lower(User.email) == normalise_email(email)))
            firm = db.get(Firm, user.firm_id) if user else None
            if user is None or firm is None:
                print("No user with that email.", file=sys.stderr)
                return 1
            today = datetime.now(ZoneInfo(firm.timezone)).date()
            created = seed_demo(db, firm.id, user.id, today)
            db.commit()
            if created == 0:
                print("Demo compliance data already exists for this firm; nothing changed.")
            else:
                print(f"Created {created} DEMO compliance types for {firm.name} (invented dates).")
                print("These are NOT real deadlines. Deactivate them before real use.")
    except OperationalError:
        print(
            "Could not connect to the database. Check DATABASE_URL and that PostgreSQL is running.",
            file=sys.stderr,
        )
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
