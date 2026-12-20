"""Prepare next week's daily covers."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from gushi.io.covers import main

if __name__ == "__main__":
    main()
