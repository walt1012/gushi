"""Gushi Life - Daily local news digest for Gushi County."""

import sys
from pathlib import Path

# Ensure src/ takes precedence over this shim directory when running from project root
_src = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(_src))
__path__.insert(0, str(_src / "gushi"))

__version__ = "1.0.0"