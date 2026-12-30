"""The tracked list of store hostnames that publish a product feed."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# Tracked in the repo, so it is read from the checkout rather than SOTD_DATA_DIR. It is .txt, not
# .yaml, because data/*.yaml feeds the supervisor's catalog hash (a change re-runs every month).
HOSTS_FILE = REPO_ROOT / "data" / "store_feed_hosts.txt"


def load_hosts(path: Path = HOSTS_FILE) -> list[str]:
    return [line.strip() for line in path.read_text().splitlines() if line.strip()]


def add_hosts(hosts: Iterable[str], path: Path = HOSTS_FILE) -> list[str]:
    """Add hosts to the list, keeping it sorted and unique. Returns the ones that were new."""
    known = set(load_hosts(path))
    added = sorted(set(hosts) - known)
    if added:
        path.write_text("".join(f"{host}\n" for host in sorted(known | set(added))))
    return added
