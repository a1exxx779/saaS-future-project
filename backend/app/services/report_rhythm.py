"""How often a cluster's agent reports, measured from its reports (UX item 5).

The interval is set where the agent runs (30 seconds with Helm, 15 as a script, or what the operator chose), and the
agent doesn't say which. The server sees when each report arrives, so it keeps the last few gaps between them in the
stored report (`report_gaps`). The usual one is their median: one long gap, as after an outage, doesn't change it.
"""

from __future__ import annotations

import json
from datetime import datetime
from statistics import median
from typing import Any, Optional

from app.core.time_utils import parse_utc_datetime

KEPT_GAPS = 9
# Fewer say nothing about what is usual.
MIN_GAPS = 3


def _gaps(report: Any) -> list[int]:
    kept = report.get("report_gaps") if isinstance(report, dict) else None
    return [g for g in kept if isinstance(g, int) and not isinstance(g, bool) and g > 0] if isinstance(kept, list) else []


def remember_gap(previous_report: Optional[str], previous_at: Any, now: Optional[datetime]) -> Optional[list[int]]:
    """The gaps to store with a report that arrives `now`: those of the previous report (JSON), and the one since it."""
    before = parse_utc_datetime(previous_at)
    if not previous_report or before is None or now is None:
        return None
    try:
        gaps = _gaps(json.loads(previous_report))
    except ValueError:
        gaps = []
    gap = round((now - before).total_seconds())
    return (gaps + [gap] if gap > 0 else gaps)[-KEPT_GAPS:] or None


def usual_gap(report: Any) -> Optional[int]:
    """The seconds between two reports of the cluster, usually; None until enough of them arrived."""
    gaps = _gaps(report)
    return round(median(gaps)) if len(gaps) >= MIN_GAPS else None
