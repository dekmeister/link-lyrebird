"""The content security policy of each viewer build (design doc 12.6; decision 0024).

The default policy is the server's own origin, which is loopback, and nothing
else. The online bundle carries ``online-hosts.json``; its hosts are added for
data and images only, never for scripts. The default bundle has no such file,
and a missing or malformed one means loopback only.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

HOSTS_FILE = "online-hosts.json"
_HOST = re.compile(r"https://[a-z0-9-]+(\.[a-z0-9-]+)+")


def online_hosts(bundle: Path) -> tuple[str, ...]:
    """The bundle's listed hosts; empty for the default build or an invalid list."""
    try:
        hosts = json.loads((bundle / HOSTS_FILE).read_text(encoding="utf-8"))["hosts"]
    except (OSError, ValueError, KeyError, TypeError):
        return ()
    if not isinstance(hosts, list) or not all(
        isinstance(h, str) and _HOST.fullmatch(h) for h in hosts
    ):
        return ()
    return tuple(hosts)


def content_security_policy(hosts: tuple[str, ...]) -> str:
    extra = "".join(f" {host}" for host in hosts)
    return "; ".join(
        (
            "default-src 'self'",
            f"connect-src 'self'{extra}",
            f"img-src 'self'{extra}",
            "object-src 'none'",
            "base-uri 'none'",
            "form-action 'none'",
            "frame-ancestors 'none'",
        )
    )
