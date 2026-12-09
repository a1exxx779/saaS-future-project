from fastapi import Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.auth import require_current_user
from app.db.models import ClusterDB, UserDB

ROLE_LEVELS = {
    "viewer": 1,
    "operator": 2,
    "admin": 3,
}


def require_role(min_role: str):
    """FastAPI dependency enforcing a minimum RBAC role (viewer < operator < admin)."""
    required_level = ROLE_LEVELS[min_role]

    def _checker(user: UserDB = Depends(require_current_user)) -> UserDB:
        user_role = (getattr(user, "role", None) or "viewer").lower()
        if ROLE_LEVELS.get(user_role, 0) < required_level:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions: '{min_role}' role required (current role: '{user_role}').",
            )
        return user

    return _checker


def scoped_query(db: Session, model, user: UserDB):
    """Scopes a SQLAlchemy query to the authenticated user's organization.

    Rows always carry their organization (org_id is NOT NULL with a foreign key), so the filter is exact: a row with
    no organization is nobody's, not the default organization's. A user without one is refused, not scoped to
    org-default.
    """
    if not (getattr(user, "org_id", None) or "").strip():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Your account is not in an organization.")
    return db.query(model).filter(model.org_id == user.org_id)


def get_scoped_cluster(db: Session, cluster_id: str, user: UserDB) -> ClusterDB:
    """Fetches a cluster belonging to the user's organization or raises 404."""
    cluster = scoped_query(db, ClusterDB, user).filter(ClusterDB.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Cluster '{cluster_id}' not found.")
    return cluster
