"""v5 item 9, part A: nightly backups, a restore that refuses to overwrite, and the check that nothing is missing.

The whole way with PostgreSQL and the real images is scripts/backup_rehearsal.sh, which CI runs. Here: the check itself
on SQLite, and the scripts with stand-ins for PostgreSQL's programs."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
import yaml
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from app import check_database
from app.core import crypto
from app.db.database import Base, SessionLocal
from app.db.models import ClusterDB, RemediationPolicyDB, UserDB
from app.services.backup_restore_service import import_tenant_backup_bundle_service
from app.services.remediation_policy import DEFAULT_ALLOWED_ACTIONS
from tests.db_cleanup import ensure_orgs
from tests.fill_every_table import fill

ROOT = Path(__file__).resolve().parents[2]


# --- The check --------------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def filled_file(tmp_path_factory):
    """A migrated SQLite database with rows in every table."""
    from alembic.config import Config

    from alembic import command

    path = tmp_path_factory.mktemp("filled") / "filled.db"
    url = f"sqlite:///{path.as_posix()}"
    cfg = Config(str(ROOT / "backend" / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "backend" / "alembic"))
    before = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    try:
        command.upgrade(cfg, "head")
    finally:
        os.environ["DATABASE_URL"] = before
    engine = create_engine(url)
    event.listen(engine, "connect", lambda conn, _record: conn.execute("PRAGMA foreign_keys=ON"))
    with sessionmaker(bind=engine)() as db:
        assert set(fill(db)) == set(Base.metadata.tables)
    engine.dispose()
    return path


@pytest.fixture
def restored(filled_file, tmp_path):
    """A copy of the filled database: sessions on it, and a function that runs SQL in it."""
    path = tmp_path / "restored.db"
    shutil.copyfile(filled_file, path)
    engine = create_engine(f"sqlite:///{path.as_posix()}")

    class Restored:
        session = sessionmaker(bind=engine)

        def run(self, *statements: str) -> None:
            with engine.begin() as conn:
                for statement in statements:
                    assert conn.execute(text(statement)).rowcount != 0

    yield Restored()
    engine.dispose()


@pytest.fixture
def saved(restored, tmp_path, capsys):
    file = str(tmp_path / "before.json")
    assert check_database.main(["--save", file], restored.session) == 0
    capsys.readouterr()
    return file


def test_a_complete_database_passes(restored, saved, capsys):
    assert check_database.main([], restored.session) == 0
    assert check_database.main(["--compare", saved], restored.session) == 0
    assert "exactly what was saved" in capsys.readouterr().err
    # Only numbers and checksums are saved: the file may be kept anywhere.
    assert "secret" not in Path(saved).read_text().replace('"', " ").split() and "quoted" not in Path(saved).read_text()


def test_the_order_of_the_rows_does_not_matter(restored, saved):
    restored.run("CREATE TABLE kept AS SELECT * FROM runbooks", "DELETE FROM runbooks", "INSERT INTO runbooks SELECT * FROM kept ORDER BY id DESC")
    assert check_database.main(["--compare", saved], restored.session) == 0


@pytest.mark.parametrize(
    ("change", "said"),
    [
        ("DELETE FROM telemetry_snapshots WHERE id = (SELECT max(id) FROM telemetry_snapshots)", "telemetry_snapshots: 3 rows were saved, 2 are there now."),
        ("UPDATE clusters SET name = name || ' ' WHERE id = (SELECT min(id) FROM clusters)", "clusters: as many rows as were saved (3), but not the same contents."),
        ("UPDATE users SET is_active = NOT is_active", "users: as many rows"),
        ("UPDATE incidents SET created_at = datetime(created_at, '+1 second')", "incidents: as many rows"),
    ],
)
def test_what_is_missing_or_changed_is_named(restored, saved, capsys, change, said):
    restored.run(change)
    assert check_database.main(["--compare", saved], restored.session) == 1
    problems = [line for line in capsys.readouterr().err.splitlines() if line]
    assert len(problems) == 1 and said in problems[0]


def test_two_rows_that_swapped_a_value_are_noticed(restored, saved):
    restored.run("UPDATE runbooks SET name = CASE id WHEN (SELECT min(id) FROM runbooks) THEN (SELECT max(name) FROM runbooks) WHEN (SELECT max(id) FROM runbooks) THEN (SELECT min(name) FROM runbooks) ELSE name END")
    assert check_database.main(["--compare", saved], restored.session) == 1


def test_a_backup_of_another_key_is_noticed(restored, monkeypatch, capsys):
    monkeypatch.setattr(crypto, "current_key", lambda: "another-key-0123456789abcdef0123456789")
    monkeypatch.setattr(crypto, "previous_keys", lambda: [])
    assert check_database.main([], restored.session) == 1
    said = capsys.readouterr().err
    assert "can't be read with this server's ZELQORA_ENC_KEY: kubeconfigs." in said and "Git repositories" in said


def test_a_changed_or_unprotected_audit_log_is_noticed(restored, capsys):
    with restored.session() as db:
        names = db.execute(text("SELECT name FROM sqlite_master WHERE type = 'trigger' AND tbl_name = 'audit_logs'")).scalars().all()
        for name in names:
            db.execute(text(f'DROP TRIGGER "{name}"'))
        db.execute(text("UPDATE audit_logs SET target = 'something else' WHERE target = 'entry 4'"))
        db.commit()
    assert names and check_database.main([], restored.session) == 1
    said = capsys.readouterr().err
    assert "The audit log of organizations-id-1 is not intact." in said and said.count("not intact") == 1
    assert "its triggers are missing" in said


def test_an_old_schema_and_a_wrong_file_are_refused(restored, tmp_path, capsys):
    other = tmp_path / "other.json"
    for content in ("", "[]", '{"tables": 3}'):
        other.write_text(content)
        assert check_database.main(["--compare", str(other)], restored.session) == 1
        assert "isn't a file written by --save" in capsys.readouterr().err
    assert check_database.main(["--compare", str(tmp_path / "missing.json")], restored.session) == 1
    restored.run("UPDATE alembic_version SET version_num = '036_rollback_change'")
    assert check_database.main([], restored.session) == 1
    assert "Run the migrations first" in capsys.readouterr().err


def test_a_database_in_use_is_not_filled(restored):
    with restored.session() as db, pytest.raises(RuntimeError, match="in use"):
        fill(db)


# --- The scripts ------------------------------------------------------------------------------------------------------

SH = shutil.which("sh")
needs_sh = pytest.mark.skipif(SH is None, reason="the scripts need a POSIX shell (always there on Linux)")


class Scripts:
    """Runs backup.sh and restore.sh with stand-ins for pg_dump, pg_restore, psql and sleep."""

    def __init__(self, folder: Path):
        self.bin, self.backups, self.calls = folder / "bin", folder / "backups", folder / "calls"
        self.bin.mkdir()
        self.backups.mkdir()
        self.calls.write_text("")
        self.program("pg_dump", 'for a in "$@"; do case $a in --file=*) echo dump > "${a#--file=}";; esac; done')
        self.program("pg_restore", "")
        self.program("psql", "echo 0")

    def program(self, name: str, body: str) -> None:
        path = self.bin / name
        path.write_bytes(f'#!/bin/sh\necho "{name} $*" >> "{self.calls.as_posix()}"\n{body}\n'.encode())
        path.chmod(0o755)

    def run(self, script: str, *args: str, **env: str) -> subprocess.CompletedProcess:
        # The folder goes in front inside the shell: on Windows its PATH is written in another way than ours.
        command = 'PATH="$(cd "$0" && pwd):$PATH"; export PATH; exec sh "$@"'
        values = {**os.environ, "BACKUP_DIR": self.backups.as_posix(), "PGDATABASE": "db", **env}
        for name in ("DATABASE_URL", "BACKUP_KEEP", "BACKUP_HOUR_UTC", "BACKUP_STATUS_FILE"):
            if name not in env:
                values.pop(name, None)
        line = [SH, "-c", command, self.bin.as_posix(), (ROOT / "deploy" / "backup" / script).as_posix(), *args]
        return subprocess.run(line, env=values, capture_output=True, text=True, timeout=60)

    def files(self) -> list[str]:
        return sorted(p.name for p in self.backups.iterdir())

    def called(self, name: str) -> list[str]:
        return [line for line in self.calls.read_text().splitlines() if line.startswith(f"{name} ")]


@pytest.fixture
def scripts(tmp_path):
    return Scripts(tmp_path)


OLD = [f"zelqora-202612{day:02d}T020000Z.dump" for day in range(1, 6)]


@needs_sh
def test_a_backup_is_checked_before_the_oldest_goes(scripts):
    for name in (*OLD, "notes.txt"):
        (scripts.backups / name).write_text("old")
    done = scripts.run("backup.sh", "once", BACKUP_KEEP="3")
    assert done.returncode == 0, done.stderr
    kept = scripts.files()
    assert kept[:3] == ["notes.txt", *OLD[-2:]] and len(kept) == 4  # and the new one
    assert (scripts.backups / kept[-1]).read_text() == "dump\n"
    [dump], [check] = scripts.called("pg_dump"), scripts.called("pg_restore")
    assert "--format=custom --no-owner --no-privileges" in dump and "--dbname" not in dump
    assert "--file=/dev/null" in check


@needs_sh
def test_the_time_of_a_good_backup_is_left_for_the_worker(scripts, tmp_path):
    status = tmp_path / "last-backup"
    scripts.program("pg_dump", "exit 1")
    assert scripts.run("backup.sh", "once", BACKUP_STATUS_FILE=status.as_posix()).returncode == 1 and not status.exists()
    scripts.program("pg_dump", 'for a in "$@"; do case $a in --file=*) echo dump > "${a#--file=}";; esac; done')
    assert scripts.run("backup.sh", "once", BACKUP_STATUS_FILE=status.as_posix()).returncode == 0 and status.exists()
    # A backup is still a backup when its time can't be written down.
    done = scripts.run("backup.sh", "once", BACKUP_STATUS_FILE=(tmp_path / "no" / "folder").as_posix())
    assert done.returncode == 0 and "could not be written" in done.stderr


@needs_sh
@pytest.mark.parametrize("broken", ["pg_dump", "pg_restore"])
def test_a_failed_backup_keeps_the_ones_there_are(scripts, broken):
    for name in OLD:
        (scripts.backups / name).write_text("old")
    scripts.program(broken, 'for a in "$@"; do case $a in --file=/dev/null) ;; --file=*) echo half > "${a#--file=}";; esac; done; exit 1')
    done = scripts.run("backup.sh", "once", BACKUP_KEEP="1")
    assert done.returncode == 1 and "BACKUP FAILED" in done.stderr
    assert scripts.files() == OLD


@needs_sh
def test_the_address_of_the_database_can_be_given(scripts):
    url = "postgresql://user:p%40ss@host:5432/name?sslmode=require"
    assert scripts.run("backup.sh", "once", DATABASE_URL=url).returncode == 0
    [backup] = scripts.files()
    assert scripts.run("restore.sh", (scripts.backups / backup).as_posix(), DATABASE_URL=url).returncode == 0
    for call in (*scripts.called("pg_dump"), *scripts.called("psql"), scripts.called("pg_restore")[-1]):
        assert f"--dbname={url} " in call


@needs_sh
def test_every_night_and_at_once_when_the_newest_is_old(scripts):
    # The stand-in for sleep writes down how long, and stops the script the second time.
    scripts.program("sleep", f'[ "$(grep -c "^sleep " "{scripts.calls.as_posix()}")" -lt 2 ] || kill "$PPID"')
    old = scripts.backups / OLD[0]
    old.write_text("old")
    os.utime(old, (time.time() - 25 * 3600,) * 2)
    now = datetime.now(timezone.utc)
    done = scripts.run("backup.sh", "nightly", BACKUP_HOUR_UTC="08")
    assert done.returncode == 0, done.stderr
    assert done.stdout.index("Backup made") < done.stdout.index("The next backup is in")
    waited = int(scripts.called("sleep")[0].split()[1])
    due = now.replace(hour=8, minute=0, second=0, microsecond=0)
    due += timedelta(days=1) if due <= now else timedelta()
    assert abs((due - now).total_seconds() - waited) < 60
    # With a new enough one it waits first.
    scripts.calls.write_text("")
    scripts.program("sleep", 'kill "$PPID"')
    assert scripts.run("backup.sh", "nightly").returncode == 0
    assert scripts.called("sleep") and not scripts.called("pg_dump")


@needs_sh
def test_a_failed_night_is_tried_again_soon(scripts):
    scripts.program("pg_dump", "exit 1")
    scripts.program("sleep", 'kill "$PPID"')
    done = scripts.run("backup.sh", "nightly")
    assert "BACKUP FAILED" in done.stderr and scripts.called("sleep") == ["sleep 900"]


@needs_sh
def test_the_health_check_wants_a_recent_backup(scripts):
    assert scripts.run("backup.sh", "check").returncode == 1
    backup = scripts.backups / OLD[0]
    backup.write_text("old")
    assert scripts.run("backup.sh", "check").returncode == 0
    os.utime(backup, (time.time() - 27 * 3600,) * 2)
    assert scripts.run("backup.sh", "check").returncode == 1


@needs_sh
@pytest.mark.parametrize("env", [{"BACKUP_KEEP": "0"}, {"BACKUP_KEEP": "all"}, {"BACKUP_KEEP": "-1"}, {"BACKUP_HOUR_UTC": "24"}, {"BACKUP_HOUR_UTC": "2am"}])
def test_a_setting_that_makes_no_sense_is_refused(scripts, env):
    done = scripts.run("backup.sh", "once", **env)
    assert done.returncode == 2 and next(iter(env)) in done.stderr and not scripts.files()


@needs_sh
def test_a_restore_never_overwrites(scripts):
    (scripts.backups / OLD[0]).write_text("dump")
    file = (scripts.backups / OLD[0]).as_posix()
    scripts.program("psql", "echo 1")
    done = scripts.run("restore.sh", file)
    assert done.returncode == 1 and "isn't empty" in done.stderr
    scripts.program("psql", "exit 2")
    done = scripts.run("restore.sh", file)
    assert done.returncode == 1 and "can't be reached" in done.stderr
    assert scripts.run("restore.sh", f"{file}.missing").returncode == 1 and scripts.run("restore.sh").returncode == 1
    assert not scripts.called("pg_restore")
    scripts.program("psql", "echo 0")
    assert scripts.run("restore.sh", file).returncode == 0
    [call] = scripts.called("pg_restore")
    assert "--exit-on-error --single-transaction" in call and "--clean" not in call and "--dbname=dbname=db " in call
    scripts.program("pg_restore", "exit 1")
    done = scripts.run("restore.sh", file)
    assert done.returncode == 1 and "was not restored" in done.stderr and "Restored" not in done.stdout


def test_the_compose_service_uses_the_servers_own_version():
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))["services"]
    assert services["backup"]["image"] == services["postgres"]["image"]
    assert "ports" not in services["backup"]
    assert f"POSTGRES_PASSWORD={services['backup']['environment']['PGPASSWORD']}" in services["postgres"]["environment"]


# --- The import of an organization's rules -----------------------------------------------------------------------------


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize(
    ("policy", "mode", "actions"),
    [
        ({"mode": "auto", "allowed_actions": ["scale_replicas"]}, "auto", ["scale_replicas"]),
        ({"mode": "approve", "allowed_actions": ["restart", "scale_replicas", "*"]}, "approve", ["restart", "scale_replicas", "*"]),
        ({"mode": "off", "allowed_actions": []}, "off", []),
        ({"mode": "auto", "allowed_actions": ["of_a_newer_version"]}, "auto", []),
        ({"allowed_actions": ["restart"]}, "approve", ["restart"]),
        ({"mode": "sometimes", "allowed_actions": ["restart"]}, "approve", ["restart"]),
    ],
)
def test_imported_rules_are_never_looser_than_the_file(existing, policy, mode, actions):
    cluster = f"c-item9-{existing}-{abs(hash(json.dumps(policy)))}"
    with SessionLocal() as db:
        ensure_orgs(db, "org-alpha")
        user = UserDB(id=f"u-{cluster}", email=f"{cluster}@example.com", hashed_password="x", org_id="org-alpha", role="admin")
        db.add(user)
        if existing:
            db.add(ClusterDB(id=cluster, name=cluster, org_id="org-alpha", connection_mode="mock"))
            db.flush()
            db.add(RemediationPolicyDB(cluster_id=cluster, org_id="org-alpha", mode="auto", allowed_actions_json=json.dumps(DEFAULT_ALLOWED_ACTIONS)))
        db.commit()
        try:
            bundle = {"clusters": [{"id": cluster, "name": cluster, "connection_mode": "mock"}], "policies": [{"cluster_id": cluster, **policy}]}
            import_tenant_backup_bundle_service(db, user=user, bundle=bundle)
            row = db.query(RemediationPolicyDB).filter_by(cluster_id=cluster).one()
            assert (row.mode, json.loads(row.allowed_actions_json)) == (mode, actions)
        finally:
            db.query(RemediationPolicyDB).filter_by(cluster_id=cluster).delete()
            db.query(ClusterDB).filter_by(id=cluster).delete()
            db.query(UserDB).filter_by(id=f"u-{cluster}").delete()
            db.commit()
