#!/usr/bin/env python3
"""Fail if .agents/tasks.json breaks its schema or its field rules.

Thin entry point for `tasktool.py check`; see that file for the rules.
Usage: scripts/agents/check-tasks.py [--base REF]
"""
import runpy
import sys
from pathlib import Path

sys.argv = [sys.argv[0], "check", *sys.argv[1:]]
runpy.run_path(str(Path(__file__).with_name("tasktool.py")), run_name="__main__")
