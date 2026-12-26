"""UI item 12, part A: every entry of the audit log can be reached, and the actions to choose from are those it has."""

from app.db.database import SessionLocal
from app.services.audit import record_audit_event
from tests.test_v4_clusters_pagination import _sign_in_as
from tests.test_v5_light_cluster_list import _get, client, org  # noqa: F401  (org is a fixture)


def _record(org_id, *actions):
    _sign_in_as(org_id, "admin")
    with SessionLocal() as db:
        for action in actions:
            record_audit_event(db, action=action, org_id=org_id, actor_id=None, actor_email="ana@example.com", target="t", result="SUCCESS")


def test_pages_hold_every_entry_once_and_the_newest_first(org):  # noqa: F811
    _record(org.org_id, *["POLICY_UPDATE"] * 4, "RUNBOOK_RUN")
    everything = _get("/audit-logs?limit=500")
    assert everything["total"] == everything["count"] >= 5
    assert everything["logs"][0]["action"] == "RUNBOOK_RUN"
    paged = [e["id"] for start in range(0, everything["total"], 2) for e in _get(f"/audit-logs?limit=2&offset={start}")["logs"]]
    assert paged == [e["id"] for e in everything["logs"]]


def test_a_filter_counts_its_own_entries_and_still_offers_every_action(org):  # noqa: F811
    _record(org.org_id, "POLICY_UPDATE", "POLICY_UPDATE", "RUNBOOK_RUN")
    answer = _get("/audit-logs?action=POLICY_UPDATE&limit=1")
    assert (answer["count"], answer["total"]) == (1, 2)
    assert {"POLICY_UPDATE", "RUNBOOK_RUN"} <= set(answer["actions"]) and answer["actions"] == sorted(answer["actions"])


def test_a_page_past_the_end_is_empty_and_a_negative_one_is_refused(org):  # noqa: F811
    _record(org.org_id, "POLICY_UPDATE")
    assert _get("/audit-logs?offset=100000")["logs"] == []
    assert client.get("/api/v1/audit-logs?offset=-1").status_code == 422
