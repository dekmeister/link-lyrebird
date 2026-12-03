"""The tiles of Stage 12 as CesiumJS draws them, under the server's policy (PLAN.md Stage 13)."""

import io
import json
from collections.abc import Iterator
from pathlib import Path

import build_viewer
import numpy as np
import pytest
from PIL import Image
from playwright.sync_api import Browser
from tiles.test_build_tiles import build_inputs
from viewer.browser import Session, serving, session

from link_lyrebird.cli.main import EXIT_OK, main
from link_lyrebird.server import LocalServer, RunApi


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory, terrain_run: Path) -> Iterator[LocalServer]:
    folder = tmp_path_factory.mktemp("globe ünï")
    scenario = build_inputs(folder / "in")
    tiles = folder / "tiles"
    assert main(["tiles", str(scenario), "--out", str(tiles), "--max-zoom", "8"]) == EXIT_OK
    build_viewer.build(folder / "bundle", "default")
    with serving(LocalServer(RunApi(terrain_run, tiles), folder / "bundle", tiles)) as running:
        yield running


def pixels(shown: Session) -> np.ndarray:
    """The page as an array (rows, columns, RGB)."""
    return np.asarray(
        Image.open(io.BytesIO(shown.page.locator("#globe").screenshot())).convert("RGB"), dtype=int
    )


@pytest.mark.e2e
@pytest.mark.req("CONV-12.1-02")
@pytest.mark.req("CONV-12.1-03")
@pytest.mark.req("CONV-12.2-05")
def test_our_tiles_are_drawn_with_no_outside_request(server: LocalServer, browser: Browser) -> None:
    with session(browser) as shown:
        shown.page.goto(server.url)
        shown.wait("document.documentElement.dataset.globe === 'ready'")
        # Look straight down on the tiles alone: the run is elsewhere.
        info = json.loads((server.tiles / "tiles.json").read_text("utf-8"))  # type: ignore[operator]
        west, south, east, north = np.radians(info["terrain"]["bounds_deg"]).tolist()
        shown.page.evaluate(
            """r => { document.querySelector('.globe-overlay').remove();
                 lyrebird.globe.camera.cancelFlight();
                 lyrebird.globe.camera.setView({ destination: r }); }""",
            {"west": west, "south": south, "east": east, "north": north},
        )
        shown.page.wait_for_timeout(1500)
        shown.wait("document.documentElement.dataset.globe === 'ready'")
        image = pixels(shown)
        assert shown.outside(server.url) == []
        assert shown.problems == []  # nothing was blocked by the content security policy
        kinds = {r.removeprefix(server.url).split("/")[1] for r in shown.requests if "/tiles/" in r}
        assert {"terrain", "imagery", "coverage"} <= kinds
    # write_image: north-west red, north-east red with green, south-west blue. A flipped row
    # or column changes where they are found.
    r, g, b = image[..., 0], image[..., 1], image[..., 2]
    red = np.argwhere((r > 150) & (g < 40) & (b < 60))
    orange = np.argwhere((r > 150) & (g > 60) & (b < 60))
    blue = np.argwhere((b > 110) & (r < 20) & (g < 20))
    assert min(len(red), len(orange), len(blue)) > 5000
    assert red[:, 0].mean() < blue[:, 0].mean()
    assert red[:, 1].mean() < orange[:, 1].mean()
    # The DEM's hole (140.35 to 140.45 E, 30.35 to 30.25 S) is covered by the opaque mark. It is
    # at 25/60 to 35/60 of the width and 15/40 to 25/40 of the height, so at the image's centre.
    both = np.vstack([red, orange, blue])
    row, column = (both.min(axis=0) + both.max(axis=0)) // 2
    assert image[row, column].max() < 40
