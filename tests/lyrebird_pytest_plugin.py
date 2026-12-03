"""Project pytest plugin: test classes, traceability, reference data and offline guard.

Loaded by ``tests/conftest.py``. It lives in its own module so that nested
pytester runs can load it with ``-p lyrebird_pytest_plugin`` and are held to the
same rules as the main suite.

Rules enforced here (see PLAN.md, "Test strategy"):

- Every test carries at least one test-class marker.
- ``req`` markers name identifiers that exist in ``docs/requirements.toml``.
- Tests marked ``needs_reference``, or that ask for an absent reference file,
  skip with a message; ``--require-reference`` turns those skips into failures.
- Sockets may only reach loopback. Any other connection attempt raises
  :class:`NetworkAccessBlockedError` and fails the test even if the exception is
  caught by the code under test.
- ``frozen`` tests run only when ``--frozen-exe`` names a built executable.
"""

from __future__ import annotations

import ipaddress
import json
import os
import re
import socket
import sys
import tomllib
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

TEST_CLASSES: dict[str, str] = {
    "unit": "one function or class; hand-derived expected values",
    "property": "invariants over generated inputs (Hypothesis)",
    "reference": "comparison against external data or implementations",
    "construct": "synthetic scenario with an answer known by construction",
    "golden": "stored run re-computed and compared",
    "e2e": "CLI or browser driven end to end",
    "bench": "timing and memory budgets",
    "frozen": "runs the built executable as a subprocess",
}

REQ_ID_PATTERN = re.compile(r"^[A-Z]+-\d+(?:\.\d+)*-\d{2}$")

_REFERENCE_DATA_ENV = "LYREBIRD_REFERENCE_DATA"


# --------------------------------------------------------------------------
# Offline guard
# --------------------------------------------------------------------------


class NetworkAccessBlockedError(RuntimeError):
    """Raised when a test tries to reach a host other than loopback."""


@dataclass
class _OfflineGuard:
    """Patches the socket module so only loopback can be reached."""

    violations: list[str] = field(default_factory=list)
    _saved: dict[str, Any] = field(default_factory=dict)

    def _block(self, what: str) -> None:
        message = f"network access blocked by the offline guard: {what}"
        self.violations.append(message)
        raise NetworkAccessBlockedError(message)

    @staticmethod
    def _is_loopback_host(host: object) -> bool:
        if host is None:
            return True
        if isinstance(host, bytes):
            host = host.decode("ascii", "replace")
        if not isinstance(host, str):
            return False
        if host.lower() in ("localhost", "localhost."):
            return True
        # Strip an IPv6 zone index such as "::1%lo".
        literal = host.split("%", 1)[0]
        try:
            address = ipaddress.ip_address(literal)
        except ValueError:
            return False
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
            address = address.ipv4_mapped
        return address.is_loopback

    def _check_address(self, sock: socket.socket, address: object, what: str) -> None:
        if getattr(socket, "AF_UNIX", None) is not None and sock.family == socket.AF_UNIX:
            return
        host = address[0] if isinstance(address, tuple) and address else address
        if not self._is_loopback_host(host):
            self._block(f"{what} to {address!r}")

    def install(self) -> None:
        guard = self
        cls = socket.socket
        self._saved = {
            "connect": cls.connect,
            "connect_ex": cls.connect_ex,
            "sendto": cls.sendto,
            "getaddrinfo": socket.getaddrinfo,
            "gethostbyname": socket.gethostbyname,
            "gethostbyname_ex": socket.gethostbyname_ex,
        }
        original_connect = self._saved["connect"]
        original_connect_ex = self._saved["connect_ex"]
        original_sendto = self._saved["sendto"]
        original_getaddrinfo = self._saved["getaddrinfo"]
        original_gethostbyname = self._saved["gethostbyname"]
        original_gethostbyname_ex = self._saved["gethostbyname_ex"]

        def connect(self: socket.socket, address: Any) -> None:
            guard._check_address(self, address, "connect")
            original_connect(self, address)

        def connect_ex(self: socket.socket, address: Any) -> int:
            guard._check_address(self, address, "connect_ex")
            result: int = original_connect_ex(self, address)
            return result

        def sendto(self: socket.socket, data: Any, *args: Any) -> int:
            guard._check_address(self, args[-1], "sendto")
            result: int = original_sendto(self, data, *args)
            return result

        def getaddrinfo(host: Any, *args: Any, **kwargs: Any) -> Any:
            if not guard._is_loopback_host(host):
                guard._block(f"name resolution of {host!r}")
            return original_getaddrinfo(host, *args, **kwargs)

        def _resolver(original: Callable[..., Any], name: str) -> Callable[..., Any]:
            def resolve(host: Any) -> Any:
                if not guard._is_loopback_host(host):
                    guard._block(f"{name} of {host!r}")
                return original(host)

            return resolve

        cls.connect = connect  # type: ignore[method-assign]
        cls.connect_ex = connect_ex  # type: ignore[method-assign]
        cls.sendto = sendto  # type: ignore[assignment]
        socket.getaddrinfo = getaddrinfo
        socket.gethostbyname = _resolver(original_gethostbyname, "gethostbyname")
        socket.gethostbyname_ex = _resolver(original_gethostbyname_ex, "gethostbyname_ex")

    def uninstall(self) -> None:
        if not self._saved:
            return
        cls = socket.socket
        cls.connect = self._saved["connect"]  # type: ignore[method-assign]
        cls.connect_ex = self._saved["connect_ex"]  # type: ignore[method-assign]
        cls.sendto = self._saved["sendto"]
        socket.getaddrinfo = self._saved["getaddrinfo"]
        socket.gethostbyname = self._saved["gethostbyname"]
        socket.gethostbyname_ex = self._saved["gethostbyname_ex"]
        self._saved = {}


_GUARD_KEY = pytest.StashKey[_OfflineGuard]()
_REQS_KEY = pytest.StashKey[frozenset[str] | None]()
_REPORT_KEY = pytest.StashKey[dict[str, dict[str, Any]]]()


# --------------------------------------------------------------------------
# Options and configuration
# --------------------------------------------------------------------------


def pytest_addoption(parser: pytest.Parser) -> None:
    group = parser.getgroup("lyrebird")
    group.addoption(
        "--require-reference",
        action="store_true",
        default=False,
        help="Fail, instead of skip, any test whose reference data is missing (stage gate).",
    )
    group.addoption(
        "--frozen-exe",
        default=os.environ.get("LYREBIRD_FROZEN_EXE"),
        help="Path to the built link-lyrebird executable; enables 'frozen' tests "
        "(default: $LYREBIRD_FROZEN_EXE).",
    )
    group.addoption(
        "--bench",
        action="store_true",
        default=False,
        help="Run the 'bench' tests: 4-hour runs against this machine's budgets (minutes).",
    )
    group.addoption(
        "--p528-tables",
        action="store_true",
        default=False,
        help="Compare P.528 with a sample of the ITU data tables (about 3 min); run only "
        "when the P.528 code is edited.",
    )
    group.addoption(
        "--requirements",
        default=None,
        help="Requirement registry (default: <rootdir>/docs/requirements.toml).",
    )
    group.addoption(
        "--req-report",
        default=None,
        help="Write per-test outcomes and requirement markers to this JSON file "
        "for tools/verification_matrix.py.",
    )


def pytest_configure(config: pytest.Config) -> None:
    for name, meaning in TEST_CLASSES.items():
        config.addinivalue_line("markers", f"{name}: test class: {meaning}")
    config.addinivalue_line(
        "markers", "req(id): the design doc statement this test verifies, e.g. CONV-4.3-02"
    )
    config.addinivalue_line(
        "markers",
        "needs_reference(reason): reference data required and not yet supplied; "
        "skips normally, fails under --require-reference",
    )

    registry_option = config.getoption("--requirements")
    registry = (
        Path(registry_option) if registry_option else config.rootpath / "docs" / "requirements.toml"
    )
    config.stash[_REQS_KEY] = load_requirement_ids(registry) if registry.is_file() else None
    config.stash[_REPORT_KEY] = {}

    guard = _OfflineGuard()
    guard.install()
    config.stash[_GUARD_KEY] = guard


def pytest_unconfigure(config: pytest.Config) -> None:
    guard = config.stash.get(_GUARD_KEY, None)
    if guard is not None:
        guard.uninstall()


def load_requirement_ids(path: Path) -> frozenset[str]:
    """Return the requirement identifiers declared in a registry file."""
    with path.open("rb") as handle:
        data = tomllib.load(handle)
    return frozenset(entry["id"] for entry in data.get("requirement", []))


# --------------------------------------------------------------------------
# Collection rules
# --------------------------------------------------------------------------


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    known = config.stash[_REQS_KEY]
    errors: list[str] = []
    for item in items:
        if not any(item.get_closest_marker(name) for name in TEST_CLASSES):
            errors.append(f"{item.nodeid}: no test-class marker (one of {', '.join(TEST_CLASSES)})")
        for marker in item.iter_markers("req"):
            if len(marker.args) != 1 or not isinstance(marker.args[0], str):
                errors.append(f"{item.nodeid}: req marker takes exactly one identifier")
                continue
            req_id = marker.args[0]
            if not REQ_ID_PATTERN.match(req_id):
                errors.append(f"{item.nodeid}: malformed requirement identifier {req_id!r}")
            elif known is None:
                errors.append(
                    f"{item.nodeid}: uses req({req_id!r}) but no requirement registry was found"
                )
            elif req_id not in known:
                errors.append(
                    f"{item.nodeid}: requirement {req_id!r} is not in the requirement registry"
                )
    if errors:
        raise pytest.UsageError("test collection rules violated:\n  " + "\n  ".join(errors))


# --------------------------------------------------------------------------
# Per-test behaviour
# --------------------------------------------------------------------------


def _missing_reference(config: pytest.Config, message: str) -> None:
    if config.getoption("--require-reference"):
        pytest.fail(f"reference data missing (--require-reference): {message}", pytrace=False)
    pytest.skip(f"reference data missing: {message}")


def pytest_runtest_setup(item: pytest.Item) -> None:
    marker = item.get_closest_marker("needs_reference")
    if marker is not None:
        reason = marker.args[0] if marker.args else "no reason given"
        _missing_reference(item.config, str(reason))
    if item.get_closest_marker("frozen") and not item.config.getoption("--frozen-exe"):
        pytest.skip("frozen test: no executable given (use --frozen-exe or $LYREBIRD_FROZEN_EXE)")
    if item.get_closest_marker("bench") and not item.config.getoption("--bench"):
        pytest.skip("benchmark: run with --bench")


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Generator[None, None, None]:
    """Fail the test if it attempted network access, even if the error was swallowed."""
    guard = item.config.stash[_GUARD_KEY]
    before = len(guard.violations)
    yield
    attempts = guard.violations[before:]
    if attempts:
        pytest.fail("\n".join(attempts), pytrace=False)


@pytest.fixture
def offline_guard(request: pytest.FixtureRequest) -> _OfflineGuard:
    """The active offline guard, for tests of the guard itself."""
    return request.config.stash[_GUARD_KEY]


@dataclass(frozen=True)
class ReferenceData:
    """Access to user-supplied reference files in ``reference_data/``."""

    root: Path
    config: pytest.Config

    def path(self, relative: str, source: str) -> Path:
        """Return the path of a reference file, or skip (fail when required) if absent.

        ``source`` says where the user obtains the file; it is shown in the message.
        """
        candidate = self.root / relative
        if not candidate.is_file():
            _missing_reference(self.config, f"{candidate} (obtain from: {source})")
        return candidate


@pytest.fixture
def reference_data(request: pytest.FixtureRequest) -> ReferenceData:
    """Reference data root: ``$LYREBIRD_REFERENCE_DATA`` or ``<rootdir>/reference_data``."""
    override = os.environ.get(_REFERENCE_DATA_ENV)
    root = Path(override) if override else request.config.rootpath / "reference_data"
    return ReferenceData(root=root, config=request.config)


@pytest.fixture
def core_dependency(request: pytest.FixtureRequest) -> Callable[[str], Any]:
    """Import a core dependency, or skip (fail under --require-reference) if absent.

    For a declared core dependency that the development environment lacks
    (Stage 6: pyarrow when the package index was unreachable). Like missing
    reference data, it blocks the stage gate without breaking the fast loop.
    """

    def need(name: str) -> Any:
        import importlib

        try:
            return importlib.import_module(name)
        except ImportError:
            _missing_reference(
                request.config,
                f'core dependency {name!r} is not installed (python -m pip install -e ".[dev]")',
            )

    return need


@pytest.fixture
def frozen_exe(request: pytest.FixtureRequest) -> Path:
    """Path to the built executable given by ``--frozen-exe``."""
    value = request.config.getoption("--frozen-exe")
    assert value, "frozen_exe used outside a 'frozen' test"
    exe = Path(value).resolve()
    if not exe.is_file():
        pytest.fail(f"--frozen-exe does not exist: {exe}", pytrace=False)
    return exe


# --------------------------------------------------------------------------
# Requirement report
# --------------------------------------------------------------------------


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    entries = item.config.stash[_REPORT_KEY]
    entry = entries.setdefault(
        item.nodeid,
        {
            "nodeid": item.nodeid,
            "classes": sorted(name for name in TEST_CLASSES if item.get_closest_marker(name)),
            "requirements": sorted({m.args[0] for m in item.iter_markers("req")}),
            "outcome": "passed",
        },
    )
    if report.failed:
        entry["outcome"] = "failed"
    elif report.skipped and entry["outcome"] != "failed":
        entry["outcome"] = "skipped"
    elif report.when == "call" and hasattr(report, "wasxfail"):
        entry["outcome"] = "xfailed"
    return report


def pytest_sessionfinish(session: pytest.Session) -> None:
    target = session.config.getoption("--req-report")
    if not target:
        return
    entries = session.config.stash[_REPORT_KEY]
    payload = {
        "platform": sys.platform,
        "python": ".".join(str(part) for part in sys.version_info[:3]),
        "tests": [entries[key] for key in sorted(entries)],
    }
    path = Path(target)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
