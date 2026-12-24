"""The operator's command for plans (roadmap item 22, part B); no API sets a plan.

    python -m app.manage_plans list
    python -m app.manage_plans set <organization id> free|pro|enterprise|none

`list` shows under OVER what an organization uses more of than its plan includes: nothing is cut off for that, so it's
yours to follow up. `none` removes the plan and its limits. Each change is written to the organization's audit log.
"""

from __future__ import annotations

import argparse
import sys
from typing import Optional

from sqlalchemy.orm import Session

from app.db.database import SessionLocal
from app.db.models import OrganizationDB
from app.services.audit import record_audit_event
from app.services.plans import PLANS, count_clusters, count_nodes, count_users, limits_exceeded

NO_PLAN = "none"


def set_plan(db: Session, org_id: str, plan_id: str) -> tuple[Optional[str], Optional[str]]:
    """Sets the plan and returns the old and the new one (None: no plan). LookupError when there's no such organization."""
    org = db.get(OrganizationDB, org_id)
    if org is None:
        raise LookupError(f"There is no organization {org_id!r}. `list` shows them.")
    before, after = org.plan, None if plan_id == NO_PLAN else plan_id
    if before != after:
        org.plan = after
        db.commit()
        record_audit_event(
            db,
            action="ORG_PLAN_CHANGED",
            org_id=org_id,
            actor_email="ZELQORA operator",
            target=org_id,
            details=f"plan:{before or NO_PLAN}->{after or NO_PLAN}",
        )
    return before, after


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.manage_plans", description="Lists or sets organizations' plans.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="every organization with its plan, what it uses and which limits it is over")
    setter = commands.add_parser("set", help="set an organization's plan")
    setter.add_argument("org_id")
    setter.add_argument("plan", choices=[*PLANS, NO_PLAN])
    args = parser.parse_args(argv)

    with SessionLocal() as db:
        if args.command == "list":
            print(f"{'ORGANIZATION':<42} {'PLAN':<11} {'CLUSTERS':>8} {'USERS':>6} {'NODES':>6}  {'OVER':<20} NAME")
            for org in db.query(OrganizationDB).order_by(OrganizationDB.created_at, OrganizationDB.id):
                over = ",".join(limits_exceeded(db, org.id)) or "-"
                print(
                    f"{org.id:<42} {org.plan or NO_PLAN:<11} {count_clusters(db, org.id):>8} {count_users(db, org.id):>6} "
                    f"{count_nodes(db, org.id):>6}  {over:<20} {org.name}"
                )
            return 0
        try:
            before, after = set_plan(db, args.org_id, args.plan)
        except LookupError as exc:
            print(exc, file=sys.stderr)
            return 1
        print(f"{args.org_id}: {before or NO_PLAN} -> {after or NO_PLAN}")
        return 0


if __name__ == "__main__":
    sys.exit(main())
