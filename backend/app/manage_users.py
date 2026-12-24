"""The operator's commands for accounts, without an email (roadmap item 31): for a server that can't send any.

    python -m app.manage_users create you@example.com                       # the admin of a new organization
    python -m app.manage_users create you@example.com --org <id> --role viewer
    python -m app.manage_users set-password you@example.com                 # and end the account's sessions

They ask for the password, or read it from standard input with --password-stdin, and write to the organization's audit log.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from typing import Optional

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.core.password_policy import password_policy_violation
from app.core.security import get_password_hash
from app.db.database import SessionLocal
from app.db.models import OrganizationDB, UserDB
from app.models.schemas import UserRegister
from app.services.audit import record_audit_event
from app.services.password_reset import set_password
from app.services.signup import ROLES, create_account


def create_user(
    db: Session, *, email: str, password: str, name: Optional[str] = None, org_id: Optional[str] = None, role: str = "viewer"
) -> UserDB:
    """Creates the account under the same rules as sign-up. Raises ValueError with the reason when it can't."""
    try:
        req = UserRegister(email=email, password=password, full_name=name)
    except ValidationError as exc:
        # Not str(exc): it repeats the password.
        raise ValueError(" ".join(e["msg"].removeprefix("Value error, ") for e in exc.errors())) from None
    address = req.email.lower()
    if db.query(UserDB.id).filter(UserDB.email == address).first():
        raise ValueError(f"{address} already has an account.")
    if org_id is not None and db.get(OrganizationDB, org_id) is None:
        raise ValueError(f"There is no organization {org_id!r}. `python -m app.manage_plans list` shows them.")
    try:
        user = create_account(
            db, email=address, hashed_password=get_password_hash(password), full_name=name, org_id=org_id, role=role
        )
    except HTTPException as exc:  # the plan is full, or the address was taken meanwhile
        db.rollback()
        raise ValueError(str(exc.detail)) from exc
    record_audit_event(
        db,
        action="AUTH_REGISTER",
        org_id=user.org_id,
        actor_email="ZELQORA operator",
        target=user.id,
        details=f"role={user.role}, created_by_operator=true",
    )
    return user


def change_password(db: Session, *, email: str, password: str) -> UserDB:
    """Sets an existing account's password and ends its sessions. Raises ValueError with the reason when it can't."""
    address = email.strip().lower()
    user = db.query(UserDB).filter(UserDB.email == address).first()
    if user is None:
        raise ValueError(f"{address} has no account.")
    reason = password_policy_violation(password, email=address)
    if reason:
        raise ValueError(reason)
    if not set_password(db, user, password):
        raise ValueError("The password was changed by somebody else at the same moment. Try again.")
    record_audit_event(
        db,
        action="AUTH_PASSWORD_RESET",
        org_id=user.org_id,
        actor_email="ZELQORA operator",
        target=user.id,
        details="sessions_ended=true",
    )
    return user


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.manage_users", description="Creates accounts and sets passwords.")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="create an account that can sign in at once")
    create.add_argument("email")
    create.add_argument("--name")
    create.add_argument("--org", help="an existing organization's id (default: a new organization, with this user as admin)")
    create.add_argument("--role", choices=ROLES, help="the role in --org (default: viewer)")
    setter = commands.add_parser("set-password", help="set an account's password and end its sessions")
    setter.add_argument("email")
    for command in (create, setter):
        command.add_argument("--password-stdin", action="store_true", help="read the password from standard input")
    args = parser.parse_args(argv)
    if args.command == "create" and args.role and not args.org:
        parser.error("--role needs --org: the first user of a new organization is its admin")

    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Password (at least 12 characters): ")
        if getpass.getpass("Again: ") != password:
            print("The two passwords differ.", file=sys.stderr)
            return 1
    with SessionLocal() as db:
        try:
            if args.command == "set-password":
                user = change_password(db, email=args.email, password=password)
            else:
                user = create_user(
                    db, email=args.email, password=password, name=args.name, org_id=args.org, role=args.role or "viewer"
                )
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 1
        done = "password set, sessions ended" if args.command == "set-password" else f"{user.role} of {user.org_id}"
        print(f"{user.email}: {done}")
        return 0


if __name__ == "__main__":
    sys.exit(main())
