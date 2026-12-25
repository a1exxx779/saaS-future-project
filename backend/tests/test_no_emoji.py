"""Text the server sends (Copilot answers, terminal, suggestions, chat alerts) has no emoji.

The agent is left out: its log lines only change with a new agent version.
"""
import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]")


def test_server_text_has_no_emoji():
    files = [p for p in APP.rglob("*.py") if "agent" not in p.relative_to(APP).parts]
    assert len(files) > 50
    found = [
        f"{p.relative_to(APP)}:{number} {line.strip()}"
        for p in files
        for number, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if EMOJI.search(line)
    ]
    assert found == []
