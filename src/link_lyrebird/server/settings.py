"""The viewer's settings file (decision 0025).

The server takes a free port, so a browser would lose its storage at each start.
The settings are one small JSON file per user instead. Only the keys below are
ever read, written or sent; any other key is refused on writing and ignored on
reading. The default build has no key for an access token, so a token in the file
does nothing there (design doc 12.6).
"""

from __future__ import annotations

import json
import os
import sys
import threading
from collections.abc import Callable, Mapping
from pathlib import Path

MAX_BYTES = 16 * 1024
Check = Callable[[object], bool]


class SettingsError(ValueError):
    """Settings that cannot be stored; the message names the key."""


def _one_of(*values: object) -> Check:
    return lambda v: isinstance(v, str) and v in values


def _between(low: int, high: int) -> Check:
    return lambda v: isinstance(v, int) and not isinstance(v, bool) and low <= v <= high


def _flag(value: object) -> bool:
    return isinstance(value, bool)


KEYS: dict[str, Check] = {
    "theme": _one_of("dusk", "light", "auto"),
    "preset": _one_of("analysis", "globe", "review"),
    "scenario_width_px": _between(200, 800),
    "inspector_width_px": _between(480, 2000),
    "profile_width_px": _between(360, 2000),
    "bottom_height_px": _between(150, 1000),
    "scenario_open": _flag,
    "inspector_open": _flag,
    "profile_open": _flag,
    "timeline_open": _flag,
    "trend_minutes": lambda v: _between(5, 60)(v) and v in (5, 15, 60),
}
ONLINE_KEYS: dict[str, Check] = {
    "ion_token": lambda v: isinstance(v, str) and len(v) <= 4096 and v.isascii() and v.isprintable()
}


def settings_path(environ: Mapping[str, str] = os.environ) -> Path:
    """``%APPDATA%`` on Windows, ``$XDG_CONFIG_HOME`` or ``~/.config`` elsewhere."""
    name = "APPDATA" if sys.platform == "win32" else "XDG_CONFIG_HOME"
    base = environ.get(name)
    return (Path(base) if base else Path.home() / ".config") / "link-lyrebird" / "viewer.json"


class Settings:
    """Reads and writes the file at ``path``."""

    def __init__(self, path: Path, *, online: bool = False) -> None:
        self.path = path
        self._keys = {**KEYS, **(ONLINE_KEYS if online else {})}
        self._lock = threading.Lock()

    def read(self) -> dict[str, object]:
        """The valid settings in the file; empty if it is missing or damaged."""
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(stored, dict):
            return {}
        return {k: v for k, v in stored.items() if k in self._keys and self._keys[k](v)}

    def write(self, body: bytes) -> dict[str, object]:
        """Merge a JSON object into the file; null removes a key. Returns the settings."""
        try:
            changes = json.loads(body)
        except (ValueError, RecursionError) as exc:
            raise SettingsError(f"not JSON: {exc}") from None
        if not isinstance(changes, dict):
            raise SettingsError("settings must be a JSON object")
        for key, value in changes.items():
            if key not in self._keys:
                raise SettingsError(f"no setting {key!r}")
            if value is not None and not self._keys[key](value):
                raise SettingsError(f"setting {key!r} has an invalid value")
        with self._lock:
            merged = {k: v for k, v in {**self.read(), **changes}.items() if v is not None}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            part = self.path.with_name(f"{self.path.name}.{os.getpid()}.part")
            # The file can hold a token, so only its owner may read it.
            descriptor = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(merged, indent=2, sort_keys=True) + "\n")
            part.replace(self.path)
        return merged
