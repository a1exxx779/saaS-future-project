#!/usr/bin/env python3
"""Thin entrypoint delegating to the canonical agent implementation in agent/main.py."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent"))

from main import main  # noqa: E402

if __name__ == "__main__":
    main()
