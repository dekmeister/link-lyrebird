"""Offline guard: tests may reach loopback only (CLAUDE.md hard rule 9)."""

import socket
import threading

import pytest
from lyrebird_pytest_plugin import NetworkAccessBlockedError, _OfflineGuard

# 192.0.2.0/24 is TEST-NET-1 (RFC 5737): reserved for documentation and never
# routed, so a connection attempt that escapes the guard cannot reach anyone.
TEST_NET_ADDRESS = "192.0.2.1"


@pytest.mark.unit
@pytest.mark.req("CONV-2-07")
def test_non_loopback_socket_fails_the_test(plugin_pytester: pytest.Pytester) -> None:
    plugin_pytester.makepyfile(
        f"""
        import socket, pytest

        @pytest.mark.unit
        def test_connect():
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.settimeout(1)
                s.connect(("{TEST_NET_ADDRESS}", 80))
        """
    )
    result = plugin_pytester.runpytest_subprocess()
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*network access blocked*192.0.2.1*"])


@pytest.mark.unit
@pytest.mark.req("CONV-2-07")
def test_swallowed_block_still_fails_the_test(plugin_pytester: pytest.Pytester) -> None:
    plugin_pytester.makepyfile(
        f"""
        import socket, pytest

        @pytest.mark.unit
        def test_connect_and_hide_it():
            try:
                socket.create_connection(("{TEST_NET_ADDRESS}", 80), timeout=1)
            except Exception:
                pass
        """
    )
    result = plugin_pytester.runpytest_subprocess()
    result.assert_outcomes(failed=1)
    result.stdout.fnmatch_lines(["*network access blocked*"])


@pytest.mark.unit
@pytest.mark.req("CONV-2-07")
def test_name_resolution_is_blocked(offline_guard: _OfflineGuard) -> None:
    # example.invalid is reserved (RFC 2606) and can never resolve; the guard
    # must refuse before any resolver is asked.
    with pytest.raises(NetworkAccessBlockedError):
        socket.getaddrinfo("example.invalid", 80)
    assert offline_guard.violations[-1].endswith("name resolution of 'example.invalid'")
    # This test triggers the guard on purpose; clear the record so the
    # post-call check does not fail it.
    offline_guard.violations.clear()


@pytest.mark.unit
@pytest.mark.req("CONV-2-07")
@pytest.mark.parametrize("host", ["127.0.0.1", "localhost"])
def test_loopback_connection_is_allowed(host: str) -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        accepted: list[bytes] = []

        def accept() -> None:
            conn, _ = server.accept()
            with conn:
                accepted.append(conn.recv(4))

        thread = threading.Thread(target=accept)
        thread.start()
        with socket.create_connection((host, port), timeout=5) as client:
            client.sendall(b"ping")
        thread.join(timeout=5)
    assert accepted == [b"ping"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("host", "expected"),
    [
        ("127.0.0.1", True),
        ("127.200.1.1", True),
        ("::1", True),
        ("::ffff:127.0.0.1", True),
        ("localhost", True),
        (b"127.0.0.1", True),
        (None, True),
        ("0.0.0.0", False),
        ("10.0.0.1", False),
        (TEST_NET_ADDRESS, False),
        ("::ffff:192.0.2.1", False),
        ("2001:db8::1", False),
        ("example.com", False),
        ("localhost.example.com", False),
        (12345, False),
    ],
)
def test_loopback_classification(host: object, expected: bool) -> None:
    assert _OfflineGuard._is_loopback_host(host) is expected
