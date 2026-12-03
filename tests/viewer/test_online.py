"""The opt-in online bundle, with the network mocked (design doc 12.6; PLAN.md Stage 13).

Nothing here reaches the internet: every https request is answered by the test. The mocked
ion endpoint has the fields that CesiumJS 26.7.0 (engine) reads in ``IonResource.js``.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import build_viewer
import pytest
from playwright.sync_api import Browser, Route
from tiles.test_build_tiles import build_inputs
from viewer.browser import Session, serving, session
from viewer.test_viewer import budget, go

from link_lyrebird.cli.main import EXIT_OK, main
from link_lyrebird.server import LocalServer, RunApi, Settings
from link_lyrebird.server.policy import online_hosts

pytestmark = pytest.mark.e2e
TOKEN = "a-token-made-up-for-this-test"


@pytest.fixture(scope="module")
def online_bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("online") / "viewer"
    build_viewer.build(out, "online")
    return out


@pytest.fixture(scope="module")
def terrain(tmp_path_factory: pytest.TempPathFactory) -> Path:
    folder = tmp_path_factory.mktemp("world")
    scenario = build_inputs(folder / "in")
    assert main(["tiles", str(scenario), "--out", str(folder / "t"), "--max-zoom", "6"]) == EXIT_OK
    return folder / "t" / "terrain"


class Mock:
    """Stands in for every https host. ``asset`` is where ion says its terrain is."""

    def __init__(self, page: Session, terrain: Path, asset: str) -> None:
        self.asked: list[str] = []
        self.terrain, self.asset = terrain, asset
        page.page.route("https://**/*", self.answer)

    def answer(self, route: Route) -> None:
        url = route.request.url
        self.asked.append(url)
        headers = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "*"}
        if "/endpoint" in url:
            reply = {"type": "TERRAIN", "url": self.asset, "accessToken": "t", "attributions": []}
            route.fulfill(json=reply, headers=headers)
            return
        file = self.terrain / url.split("?")[0].removeprefix(self.asset)
        if file.is_file():
            route.fulfill(body=file.read_bytes(), headers=headers)
        else:
            route.fulfill(status=404 if route.request.method != "OPTIONS" else 204, headers=headers)


@contextmanager
def opened(
    browser: Browser,
    bundle: Path,
    run: Path,
    settings: Path,
    terrain: Path,
    asset: str = "https://api.cesium.com/mock/",
) -> Iterator[tuple[Session, Mock]]:
    kept = Settings(settings, online=bool(online_hosts(bundle)))
    with (
        serving(LocalServer(RunApi(run), bundle, settings=kept)) as server,
        session(browser) as shown,
    ):
        mock = Mock(shown, terrain, asset)
        shown.url = server.url
        shown.page.goto(server.url)
        shown.wait("document.documentElement.dataset.globe === 'ready'")
        yield shown, mock


@pytest.mark.req("CONV-12.6-03")
@pytest.mark.req("CONV-12.6-05")
@pytest.mark.req("CONV-12.6-06")
def test_no_request_without_a_token_and_listed_hosts_only_with_one(
    browser: Browser, online_bundle: Path, terrain_run: Path, terrain: Path, tmp_path: Path
) -> None:
    file = tmp_path / "viewer.json"
    with opened(browser, online_bundle, terrain_run, file, terrain) as (shown, mock):
        page = shown.page
        page.wait_for_timeout(1000)
        assert mock.asked == [] and shown.outside(shown.url) == []
        assert not page.locator(".online-indicator").is_visible()
        page.get_by_role("button", name="Online map data").click()
        page.get_by_label("Cesium ion access token").fill(TOKEN)
        page.get_by_role("button", name="Save token").click()
        shown.wait("document.querySelector('.online-indicator:not([hidden])')")
        shown.wait("document.documentElement.dataset.globe === 'ready'")
        assert TOKEN in mock.asked[0]
        hosts = online_hosts(online_bundle)
        assert len(mock.asked) > 2
        assert all(url.startswith(tuple(h + "/" for h in hosts)) for url in mock.asked)
        assert set(shown.outside(shown.url)) <= set(mock.asked)
        # The indicator stays in every layout, and follows what is drawn.
        for key in ("2", "3", "1"):
            page.keyboard.press(key)
            assert page.locator(".online-indicator").is_visible()
        page.get_by_label("Online terrain").uncheck()
        assert not page.locator(".online-indicator").is_visible()
        # Removing the token stops the services.
        page.get_by_role("button", name="Online map data").click()
        page.get_by_role("button", name="Remove token").click()
        shown.wait("document.body.textContent.includes('no token: services off')")
        assert TOKEN not in file.read_text("utf-8")


@pytest.mark.req("CONV-12.6-06")
def test_an_unlisted_host_is_never_contacted(
    browser: Browser, online_bundle: Path, terrain_run: Path, terrain: Path, tmp_path: Path
) -> None:
    file = tmp_path / "viewer.json"
    Settings(file, online=True).write(f'{{"ion_token": "{TOKEN}"}}'.encode())
    asset = "https://unlisted.example/"
    with opened(browser, online_bundle, terrain_run, file, terrain, asset) as (shown, mock):
        shown.wait("document.body.textContent.includes('Online terrain did not load')")
        assert len(mock.asked) >= 1
        assert not any(url.startswith(asset) for url in mock.asked)
        assert not shown.page.locator(".online-indicator").is_visible()
        go(shown, 10.0)  # the rest still works


@pytest.mark.req("CONV-12.6-04")
def test_budget_is_the_same_in_both_bundles(
    browser: Browser,
    online_bundle: Path,
    bundle: Path,
    terrain_run: Path,
    terrain: Path,
    tmp_path: Path,
) -> None:
    seen = []
    for which in (bundle, online_bundle):
        file = tmp_path / which.parent.name / "viewer.json"
        if which == online_bundle:
            Settings(file, online=True).write(f'{{"ion_token": "{TOKEN}"}}'.encode())
        with opened(browser, which, terrain_run, file, terrain) as (shown, mock):
            assert bool(mock.asked) == (which == online_bundle)
            rows = []
            for time_s in (5.0, 10.0, 40.0):
                go(shown, time_s)
                rows.append(budget(shown))
            seen.append(rows)
    assert seen[0] == seen[1]
    assert seen[0][0] != seen[0][1]
