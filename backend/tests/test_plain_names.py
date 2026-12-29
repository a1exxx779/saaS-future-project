"""v5 item 12: one plain name for each fix, on the website and in what the server writes."""

import re
from pathlib import Path

import pytest

from app.services import audit
from app.services.fix_names import FIX_NAMES, fix_name
from app.services.remediation_policy import RUNBOOK_ONLY_ACTIONS, SUPPORTED_ACTIONS

WEBSITE = Path(__file__).resolve().parents[2] / "frontend" / "src" / "utils" / "remediationStatus.ts"


def test_the_website_and_the_server_use_the_same_names():
    names = re.search(r"const ACTIONS[^{]*\{(.*?)\n\};", WEBSITE.read_text(encoding="utf-8").replace("\r\n", "\n"), re.DOTALL)
    assert dict(re.findall(r"(\w+): '([^']+)'", names.group(1))) == FIX_NAMES


def test_every_kind_of_fix_has_a_name():
    assert SUPPORTED_ACTIONS | RUNBOOK_ONLY_ACTIONS <= FIX_NAMES.keys()
    assert (fix_name("something_new"), fix_name(None)) == ("something new", "fix")


@pytest.mark.parametrize("total, words", [(1, "The only entry matches its hash."), (3, "All 3 entries match their hashes.")])
def test_what_a_check_of_the_audit_log_says(total, words):
    assert audit.entries_match(total) == words
