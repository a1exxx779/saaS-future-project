#!/usr/bin/env python3
"""
ZELQORA Outbound Push Agent Entrypoint
"""
import os
import sys

# Ensure backend root is on python path
sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))

from app.agent.push_agent import main

if __name__ == "__main__":
    main()
