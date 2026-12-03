"""Helpers for the browser tests of the viewer (PLAN.md Stage 13; decision 0025).

Chromium draws WebGL in software (SwiftShader), so no GPU is needed. Every request
is recorded, so a test can assert that none left the machine.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

from playwright.sync_api import Browser, Error, Page, sync_playwright

from link_lyrebird.server import LocalServer

ARGS = [
    "--use-angle=swiftshader",
    "--enable-unsafe-swiftshader",
    "--ignore-gpu-blocklist",
    # Text is then drawn the same on every Linux machine, whatever its font settings, so
    # that the panel baselines made on one can be compared on another.
    "--font-render-hinting=none",
    "--disable-lcd-text",
]
SIZE = {"width": 1920, "height": 1080}


@dataclass
class Session:
    """A page and what it did."""

    page: Page
    url: str = ""
    requests: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    """Console errors (blocked by the content security policy, for example) and exceptions."""

    def outside(self, url: str) -> list[str]:
        """Requests to anything but the server at ``url`` (``data:`` and ``blob:`` are local)."""
        return [r for r in self.requests if not r.startswith((url, "data:", "blob:"))]

    def _holds(self, expression: str) -> bool:
        try:
            return bool(self.page.evaluate(f"!!({expression})"))
        except Error as exc:
            if "Execution context was destroyed" in str(exc):
                return False  # the page is being loaded again
            raise

    def wait(self, expression: str, seconds: float = 60.0) -> None:
        """Until a JavaScript expression is true. Playwright's own wait needs unsafe-eval."""
        end = time.monotonic() + seconds
        while not self._holds(expression):
            assert time.monotonic() < end, f"not true after {seconds} s: {expression}"
            self.page.wait_for_timeout(100)


@contextmanager
def serving(server: LocalServer) -> Iterator[LocalServer]:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@contextmanager
def chromium() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=ARGS)
        try:
            yield browser
        finally:
            browser.close()


@contextmanager
def session(browser: Browser, **context: object) -> Iterator[Session]:
    page = browser.new_page(viewport=SIZE, **context)  # type: ignore[arg-type]
    record = Session(page)
    page.on("request", lambda r: record.requests.append(r.url))
    page.on("pageerror", lambda e: record.problems.append(str(e)))
    page.on("console", lambda m: record.problems.append(m.text) if m.type == "error" else None)
    try:
        yield record
    finally:
        page.close()
