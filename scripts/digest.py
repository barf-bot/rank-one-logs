#!/usr/bin/env python3
"""Backwards-compatible shortcut that runs scripts/analyze.py."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import analyze  # noqa: E402

if __name__ == "__main__":
    analyze.main()
