import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

"""Refresh the GitHub Actions IPv4 snapshot only when the merged allowlist changes."""

import ipaddress
import json
from datetime import UTC, datetime
from pathlib import Path

import requests

from gushi.utils.env import get_env
from gushi.utils.exceptions import NoIPv4Ranges
from gushi.utils.logging import get_logger

GITHUB_META = "https://api.github.com/meta"
IP_PROBE = "https://api.ipify.org"
IP_SNAPSHOT = Path(__file__).resolve().with_name("github-actions-ipv4.json")
IPV4_VERSION = 4

logger = get_logger("daily_ipv4")


def observed_runner_ipv4(session):
    if get_env("RUNNER_ENVIRONMENT") != "github-hosted":
        return None
    try:
        response = session.get(IP_PROBE, timeout=(5, 10))
        response.raise_for_status()
        address = ipaddress.IPv4Address(response.text.strip())
        if address.is_global:
            return str(address)
    except (requests.RequestException, ValueError):
        logger.warning("The current runner's public IPv4 probe was unavailable.")
    return None


def update_ipv4_snapshot(session, checked_at):
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2026-03-10"}
    if token := get_env("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    response = session.get(GITHUB_META, headers=headers, timeout=(5, 15))
    response.raise_for_status()
    meta_json = response.json()

    # Collect all IPv4 ranges across all categories in GitHub Meta (actions, web, api, git, etc.)
    all_raw_ranges = []
    for key, value in meta_json.items():
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str) and "." in item and ":" not in item:
                    all_raw_ranges.append(item)

    if not all_raw_ranges:
        raise NoIPv4Ranges()
    networks = [ipaddress.ip_network(value) for value in all_raw_ranges]
    ipv4 = [network for network in networks if network.version == IPV4_VERSION]
    if not ipv4:
        raise NoIPv4Ranges()
    cidrs = [str(network) for network in ipaddress.collapse_addresses(ipv4)]
    allowlist = IP_SNAPSHOT.with_suffix(".txt")
    lines = [cidr.removesuffix("/32") for cidr in cidrs]
    previous = allowlist.read_text(encoding="ascii").splitlines() if allowlist.exists() else []
    logger.info(
        "GitHub all-category IPv4 ranges: %d source ranges, %d merged.",
        len(ipv4),
        len(lines),
    )
    if previous == lines:
        logger.info("IPv4 allowlist unchanged.")
        return

    snapshot = {
        "source": GITHUB_META,
        "source_field": "actions",
        "checked_at": checked_at.isoformat(timespec="seconds"),
        "source_ipv4_count": len(ipv4),
        "merged_ipv4_count": len(cidrs),
        "observed_runner_ipv4": observed_runner_ipv4(session),
        "ipv4_cidrs": cidrs,
    }
    IP_SNAPSHOT.write_text(json.dumps(snapshot, indent=2) + "\n", encoding="utf-8", newline="\n")
    allowlist.write_text("\n".join(lines) + "\n", encoding="ascii", newline="\n")


if __name__ == "__main__":
    with requests.Session() as session:
        update_ipv4_snapshot(session, datetime.now(UTC))
