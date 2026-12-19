"""Recheck the sources of a same-day GitHub digest without another search."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from gushi.pipeline.redraft import replay
