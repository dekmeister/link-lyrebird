"""Runs and pages for the browser tests of the viewer (decision 0025)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import replace
from pathlib import Path

import build_viewer
import numpy as np
import pytest
from pipeline.test_pipeline_terrain import _ridge_flight
from playwright.sync_api import Browser
from viewer.browser import Session, chromium, serving, session

from link_lyrebird.cli.main import main
from link_lyrebird.pipeline import compute_run
from link_lyrebird.results import Column, ResultsTable, write_run
from link_lyrebird.scenario import load_scenario
from link_lyrebird.server import LocalServer, RunApi, Settings

EXAMPLE = Path(__file__).resolve().parents[2] / "examples" / "free-space" / "scenario.yaml"
STEPS = 10_800  # 3 h of 1 s steps
DIP = 5_400
MARGINAL = slice(7_000, 7_600)
FAILED = slice(9_000, 9_300)
MISSING = slice(2_000, 2_300)

OpenPage = Callable[..., AbstractContextManager[Session]]


@pytest.fixture(scope="package")
def browser() -> Iterator[Browser]:
    with chromium() as running:
        yield running


@pytest.fixture(scope="package")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("bundle ü") / "viewer"
    build_viewer.build(out, "default")
    return out


@pytest.fixture(scope="package")
def terrain_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A real run: an aircraft climbs out from behind a ridge (P.528 and P.526)."""
    folder = tmp_path_factory.mktemp("terrain")
    scenario = _ridge_flight(folder, "  gap_limit: 0.5 s\n")
    assert main(["run", str(scenario), "--out", str(folder / "run")]) == 0
    return folder / "run"


@pytest.fixture(scope="package")
def long_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The free-space example repeated to 3 h, with margins set by hand.

    One step dips to -5 dB; others are marginal (1.5 dB), failed (-2 dB) or missing.
    """
    out = compute_run(load_scenario(EXAMPLE))

    def repeat(table: ResultsTable, first: int) -> ResultsTable:
        rows = np.arange(STEPS) % (table.rows - 2) + 1  # without the null first and last steps
        columns: list[Column] = []
        for c in table.columns:
            if isinstance(c.values, tuple):
                flags = [()] * STEPS if first else [c.values[i] for i in rows.tolist()]
                if c.name == "flags":
                    flags[100:400] = [("rx_pattern_coarse_grid",)] * 300
                    flags[200:300] = [("rx_pattern_coarse_grid", "tx_pattern_coarse_grid")] * 100
                values: object = tuple(flags)
            else:
                values = c.values[rows].copy()
                if c.name == "step":
                    values = np.arange(STEPS, dtype=np.int64)
                if c.name == "time_s":
                    values = np.arange(STEPS, dtype=np.float64)
                if c.name.startswith("margin_"):
                    assert isinstance(values, np.ndarray)
                    values[:] = 10.0
                    values[MARGINAL], values[FAILED], values[MISSING] = 1.5, -2.0, np.nan
                    values[DIP] = -5.0
            columns.append(replace(c, values=values))  # type: ignore[arg-type]
        return ResultsTable(tuple(columns))

    manifest = json.loads(json.dumps(out.manifest))
    manifest["timeline"].update(analysis_steps=STEPS, first_step_s=0.0, last_step_s=STEPS - 1.0)
    folder = tmp_path_factory.mktemp("long") / "run"
    write_run(
        folder, repeat(out.table, 0), manifest, tracks=repeat(out.tracks, 0), patterns=out.patterns
    )
    return folder


@pytest.fixture
def open_page(browser: Browser, bundle: Path, tmp_path: Path) -> OpenPage:
    """``open_page(run)`` serves a run and opens it once its first numbers are shown."""

    @contextmanager
    def opened(run: Path, *, globe: bool = False, **context: object) -> Iterator[Session]:
        settings = Settings(tmp_path / "settings" / "viewer.json")
        with (
            serving(LocalServer(RunApi(run), bundle, settings=settings)) as server,
            session(browser, **context) as shown,
        ):
            shown.url = server.url
            shown.page.goto(server.url)
            shown.wait("document.querySelector('tr[data-key=margin]')")
            if globe:
                shown.wait("['ready','failed'].includes(document.documentElement.dataset.globe)")
            yield shown
            assert shown.outside(server.url) == []

    return opened
