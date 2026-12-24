#!/usr/bin/env python3
"""Build a daily review packet and a WeChat-ready article."""

import sys
from pathlib import Path

# Ensure src/ is importable when run as a script
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from gushi.pipeline import main

if __name__ == "__main__":
    main()
