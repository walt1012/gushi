"""Shared repository and integration constants."""

from datetime import timedelta, timezone
from pathlib import Path

CHINA = timezone(timedelta(hours=8))
PUBLIC_IP_ECHO = "https://api.ipify.org"
REPO_ROOT = Path(__file__).resolve().parents[2]
