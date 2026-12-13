#!/usr/bin/env python3
"""Runs the ZELQORA agent from a checkout. Its only source is backend/app/agent/push_agent.py (the server serves the
same file as /agent.py, and the agent image is built from it)."""

import importlib.util
import os

_SOURCE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backend", "app", "agent", "push_agent.py")
_spec = importlib.util.spec_from_file_location("zelqora_agent", _SOURCE)
_agent = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_agent)

if __name__ == "__main__":
    _agent.main()
