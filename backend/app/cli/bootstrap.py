"""Create the first Super Admin and seed default settings.

    python -m app.cli.bootstrap                  # uses INITIAL_ADMIN_* from .env
    python -m app.cli.bootstrap --username admin --email ops@example.com   (prompts for password)

Idempotent: refuses to create a second admin with the same username.
"""
from __future__ import annotations

import argparse
import getpass
import sys

from app.core.config import get_settings
from app.core.permissions import SUPER_ADMIN
from app.core.security import hash_password, password_problems
from app.database.session import get_session_factory
from app.models import Role, User
from app.services.settings_service import ensure_defaults


def main(argv: list[str] | None = None) -> int:
    s = get_settings()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--username", default=s.initial_admin_username or None)
    ap.add_argument("--email", default=s.initial_admin_email or None)
    ap.add_argument("--password-stdin", action="store_true", help="read password from stdin")
    args = ap.parse_args(argv)
    sf = get_session_factory()
    with sf() as db:
        ensure_defaults(db)
        db.commit()
        if not args.username:
            print("Default settings seeded. No admin requested (pass --username).")
            return 0
        if db.query(User).filter(User.username == args.username).first():
            print(f"User '{args.username}' already exists; nothing to do.")
            return 0
        if args.password_stdin:
            password = sys.stdin.readline().strip()
        elif s.initial_admin_password:
            password = s.initial_admin_password
        else:
            password = getpass.getpass("New Super Admin password: ")
            if getpass.getpass("Repeat password: ") != password:
                print("Passwords do not match", file=sys.stderr)
                return 1
        problems = password_problems(password)
        if problems:
            print("Password " + "; ".join(problems), file=sys.stderr)
            return 1
        role = db.query(Role).filter(Role.name == SUPER_ADMIN).one()
        db.add(User(username=args.username, email=args.email, full_name="Platform Administrator",
                    password_hash=hash_password(password), role_id=role.id, is_active=True,
                    must_change_password=bool(s.initial_admin_password and not args.password_stdin)))
        db.commit()
        print(f"Super Admin '{args.username}' created.")
        if s.initial_admin_password:
            print("Remove INITIAL_ADMIN_PASSWORD from .env now that the account exists.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
