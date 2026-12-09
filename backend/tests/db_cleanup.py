"""Test cleanup that respects foreign keys, which PostgreSQL and (with app.db.database) SQLite both enforce."""

from sqlalchemy.orm import Session

from app.db.database import Base


def purge_clusters(db: Session, *cluster_ids: str) -> None:
    """Deletes the clusters and every row that belongs to them, children before parents.

    Commits what the session still holds first: with autoflush off, a pending row (an incident event queued by the
    code under test) would otherwise be inserted after its cluster is gone.
    """
    if db.is_active:
        db.commit()
    else:  # a failed flush in the test left the transaction unusable
        db.rollback()
    ids = [c for c in cluster_ids if c]
    if not ids:
        return
    for table in reversed(Base.metadata.sorted_tables):
        if table.name == "clusters":
            db.execute(table.delete().where(table.c.id.in_(ids)))
        elif "cluster_id" in table.c and table.name != "audit_logs":
            db.execute(table.delete().where(table.c.cluster_id.in_(ids)))
    db.commit()
