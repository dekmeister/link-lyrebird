"""The viewer in a browser (PLAN.md Stage 13; docs/ui/UI-PLAN.md U0 to U8; decision 0025).

Numbers on the page are compared with the run API, which tests/server compares with the run
folder. Layout sizes are the defaults of docs/ui/UI-SPEC.md section 3.
"""

from __future__ import annotations

import io
import json
import os
import re
import sys
import urllib.request
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import build_viewer
import numpy as np
import pytest
from PIL import Image
from playwright.sync_api import Browser
from server.test_api import measured_run
from viewer.browser import Session, serving, session
from viewer.conftest import DIP, FAILED, MARGINAL, OpenPage

from link_lyrebird.server import LocalServer, RunApi, RunsApi, Settings

pytestmark = pytest.mark.e2e
MINUS = "\u2212"


def api(shown: Session, path: str) -> Any:
    with urllib.request.urlopen(shown.url + "api/" + path, timeout=30) as reply:
        return json.load(reply)


def text_of(value: float | None) -> str:
    """One decimal, half away from zero, U+2212 and no negative zero: not the viewer's code."""
    if value is None:
        return "—"
    size = Decimal(repr(abs(value))).quantize(Decimal("0.1"), ROUND_HALF_UP)
    return f"{MINUS if value < 0 and size else ''}{size}"


def go(shown: Session, time_s: float) -> None:
    """Move the cursor and wait until the panels show that step."""
    shown.page.evaluate("t => lyrebird.store.go(t)", time_s)
    shown.wait(
        "Math.abs(lyrebird.store.state.display?.step_time_s - lyrebird.store.state.time_s) < 1e-6"
    )


def budget(shown: Session) -> dict[str, tuple[str, str, str]]:
    """Value, unit and level text of each row on the page."""
    return {
        key: (value, unit, level)
        for key, value, unit, level in shown.page.evaluate(
            """() => [...document.querySelectorAll('tr[data-key]')].map(r => [r.dataset.key,
                 r.querySelector('.figure').textContent, r.querySelector('.unit').textContent,
                 r.querySelector('.level').textContent])"""
        )
    }


def number(text: str) -> float:
    return float(text.replace(MINUS, "-"))


def box(shown: Session, region: str) -> dict[str, float]:
    found = shown.page.locator(f"[data-region={region}]").bounding_box()
    assert found is not None
    return dict(found)


@pytest.mark.req("CONV-12.4-03")
@pytest.mark.req("CONV-12.3-03")
def test_every_budget_number_is_the_api_value(open_page: OpenPage, terrain_run: Path) -> None:
    with open_page(terrain_run) as shown:
        rng = np.random.default_rng(13)
        for time_s in rng.uniform(1.0, 59.0, 10).tolist():
            go(shown, time_s)
            at = shown.page.evaluate("lyrebird.store.state.time_s")
            reply = api(shown, f"display?link=up&time={at}%20s&statistic=worst")
            page = budget(shown)
            assert list(page) == [r["key"] for r in reply["rows"]]
            for row in reply["rows"]:
                value, unit, level = page[row["key"]]
                assert (value, unit) == (text_of(row["value"]), row["unit"])
                if row["kind"] == "contribution":
                    assert level.endswith(text_of(row["level_dbm"]))
            # The shown contributions add up: each is rounded to 0.1 dB, so it is 0.05 dB out
            # at most, as is the total.
            terms = [r["key"] for r in reply["rows"] if r["kind"] == "contribution"]
            total = sum(number(page[k][0]) for k in terms)
            assert total == pytest.approx(number(page["rx_power"][0]), abs=0.05 * (len(terms) + 1))
            assert number(page["basic_loss"][0]) < -80 and number(page["tx_power"][0]) == 40
        assert shown.problems == []


@pytest.mark.req("CONV-12.3-03")
def test_scrubbing_back_shows_the_same_values(open_page: OpenPage, terrain_run: Path) -> None:
    with open_page(terrain_run) as shown:
        go(shown, 12.0)
        before = budget(shown)
        shown.page.keyboard.press("Space")
        shown.wait("lyrebird.store.state.time_s > 13")
        shown.page.keyboard.press("Space")
        go(shown, 50.0)
        assert budget(shown) != before
        go(shown, 12.0)
        assert budget(shown) == before
        # While paused the cursor is on a step, so a number always belongs to the time shown.
        state = shown.page.evaluate("[lyrebird.store.state.time_s, lyrebird.store.step_s]")
        assert state[0] / state[1] == pytest.approx(round(state[0] / state[1]), abs=1e-6)


def test_worst_and_best_switch(open_page: OpenPage, terrain_run: Path) -> None:
    with open_page(terrain_run) as shown:
        go(shown, 5.0)
        shown.page.get_by_role("button", name="Best", exact=True).click()
        shown.wait("lyrebird.store.state.display.statistic === 'best'")
        at = shown.page.evaluate("lyrebird.store.state.time_s")
        reply = api(shown, f"display?link=up&time={at}%20s&statistic=best")
        page = budget(shown)
        assert all(page[r["key"]][0] == text_of(r["value"]) for r in reply["rows"])
        worst = api(shown, f"display?link=up&time={at}%20s&statistic=worst")
        assert worst["rows"] != reply["rows"]


@pytest.mark.parametrize("theme", ["dusk", "light"])
def test_default_layout_sizes(open_page: OpenPage, terrain_run: Path, theme: str) -> None:
    with open_page(terrain_run) as shown:
        shown.page.get_by_label("Theme").select_option(theme)
        # UI-SPEC section 3 at 1920 x 1080, within 2 px.
        for region, side, size in [
            ("top", "height", 44), ("rail", "width", 44), ("scenario", "width", 250),
            ("inspector", "width", 610), ("profile", "width", 560), ("profile", "height", 262),
            ("timeline", "height", 262), ("status", "height", 24),
        ]:  # fmt: skip
            assert box(shown, region)[side] == pytest.approx(size, abs=2), region
        assert shown.page.evaluate("document.fonts.check('13px \"IBM Plex Sans\"')")
        assert shown.page.evaluate(
            "[...document.fonts].some(f => f.family.includes('Plex Sans') && f.status === 'loaded')"
        )


def test_collapsing_splitters_presets_and_saved_layout(
    open_page: OpenPage, terrain_run: Path
) -> None:
    with open_page(terrain_run) as shown:
        page = shown.page
        bar = page.get_by_label("Resize scenario panel").bounding_box()
        assert bar is not None
        page.mouse.move(bar["x"] + 2, 400)
        page.mouse.down()
        page.mouse.move(60, 400)
        page.mouse.up()
        assert box(shown, "scenario")["width"] == 200  # its least
        page.mouse.move(246, 400)
        page.mouse.down()
        page.mouse.move(346, 400)
        page.mouse.up()
        wide = box(shown, "scenario")["width"]
        assert wide == pytest.approx(300, abs=3)
        for label in ("scenario and flags", "link inspector", "path profile"):
            page.get_by_role("button", name=f"Collapse {label}").click()
        page.get_by_role("button", name="Timeline", exact=True).click()
        for region in ("scenario", "inspector", "profile"):
            assert not page.locator(f"[data-region={region}]").is_visible()
        assert box(shown, "timeline")["height"] >= 44
        assert page.get_by_role("button", name="Play").is_visible()
        page.get_by_role("button", name="Analysis", exact=True).click()
        page.get_by_role("button", name="Review", exact=True).click()
        assert box(shown, "inspector")["width"] == pytest.approx(960, abs=3)
        page.wait_for_timeout(300)
        page.reload()
        shown.wait("document.querySelector('tr[data-key=margin]')")
        assert box(shown, "scenario")["width"] == wide
        assert box(shown, "inspector")["width"] == pytest.approx(960, abs=3)


def test_keyboard_works_and_is_ignored_in_the_search_field(
    open_page: OpenPage, long_run: Path
) -> None:
    with open_page(long_run) as shown:
        page = shown.page
        now = "lyrebird.store.state.time_s"
        go(shown, 1000.0)
        page.keyboard.press("ArrowRight")
        assert page.evaluate(now) == 1001.0  # exactly one step of 1 s
        page.keyboard.press("ArrowLeft")
        page.keyboard.press("Shift+ArrowLeft")
        assert page.evaluate(now) == 990.0
        page.keyboard.press("]")
        assert page.evaluate("lyrebird.store.state.speed") == 10
        page.keyboard.press("[")
        go(shown, 0.0)
        # Flags start at steps 100 (receive pattern) and 200 (transmit pattern).
        page.keyboard.press("k")
        assert page.evaluate(now) == 100.0
        page.keyboard.press("k")
        assert page.evaluate(now) == 200.0
        page.keyboard.press("j")
        assert page.evaluate(now) == 100.0
        page.keyboard.press("f")
        assert not page.locator("[data-region=inspector]").is_visible()
        page.keyboard.press("1")
        assert page.locator("[data-region=inspector]").is_visible()
        field = page.get_by_label("Find a platform, link, flag or value")
        field.click()
        for key in ("Space", "ArrowRight", "k", "f", "2", "t"):
            page.keyboard.press(key)
        assert page.evaluate(now) == 100.0
        assert not page.evaluate("lyrebird.store.state.playing")
        assert page.locator("[data-region=inspector]").is_visible()


def test_keys_work_after_the_popover_closes(open_page: OpenPage, terrain_run: Path) -> None:
    with open_page(terrain_run) as shown:
        go(shown, 10.0)
        for close in ("Escape", "Enter"):  # Enter presses Close, which has the focus
            shown.page.locator("tr[data-key=basic_loss]").click(button="right")
            assert shown.page.get_by_role("dialog").is_visible()
            # The rows are made again while the popover is open.
            shown.page.evaluate(
                "lyrebird.store.set({ display: {...lyrebird.store.state.display} })"
            )
            shown.page.keyboard.press(close)
            assert shown.page.get_by_role("dialog").count() == 0
            before = shown.page.evaluate("lyrebird.store.state.time_s")
            shown.page.keyboard.press("ArrowRight")
            assert shown.page.evaluate("lyrebird.store.state.time_s") > before, close


def test_outages_flags_and_a_one_step_dip_at_fit_flight(
    open_page: OpenPage, long_run: Path
) -> None:
    with open_page(long_run) as shown:
        shown.wait("document.querySelectorAll('.outage').length")
        got = shown.page.evaluate(
            """() => [...document.querySelectorAll('.outage')].map(o =>
                 [+o.dataset.start, +o.dataset.end, o.getBoundingClientRect().x,
                  o.getBoundingClientRect().width])"""
        )
        assert [(a, b) for a, b, _, _ in got] == [
            (DIP - 0.5, DIP + 0.5),
            (FAILED.start - 0.5, FAILED.stop - 0.5),
        ]
        plot = shown.page.locator(".timeline .plot").bounding_box()
        assert plot is not None
        # The plot runs from 52 px to 14 px before the right edge, over 0 to 10 799 s.
        width = plot["width"] - 52 - 14
        for start, _, x, w in got:
            assert x == pytest.approx(plot["x"] + 52 + start / 10_799 * width, abs=1)
            assert w >= 1.5  # visible, though 1 s is 0.1 px wide
        # The drawn margin line reaches the dip: -5 dB is below the 0 dB threshold line.
        shown.wait("document.querySelector('.series.predicted[data-lane=margin]')")
        drawn, threshold = shown.page.evaluate(
            """() => [document.querySelector('.series.predicted[data-lane=margin]'),
                 document.querySelector('.threshold')].map(e => {
                 const b = e.getBBox(); return b.y + b.height; })"""
        )
        assert drawn > threshold + 2
        # F2 is inside F1, so it is one row (13 px) lower.
        ys = shown.page.evaluate(
            """() => ['F1', 'F2'].map(f => document.querySelector(
                 `.flag-mark[data-flag=${f}] text`).getBoundingClientRect().y)"""
        )
        assert ys[1] - ys[0] == pytest.approx(13, abs=1)
        # A gap is a broken line: no drawn point lies inside the missing steps.
        shown.page.evaluate("lyrebird.store.zoom(1900, 2400)")
        # Until the reply for this range is drawn, the line is the whole run's, far to each side.
        drawn_path = "document.querySelector('.series.predicted[data-lane=margin]')"
        shown.wait(f"!/M-\\d{{4}}/.test({drawn_path}.getAttribute('d'))")
        path = shown.page.evaluate(f"{drawn_path}.getAttribute('d')")
        xs = np.array([float(x) for x in re.findall(r"[ML](-?[\d.]+) ", path)])
        left, right = (52 + (t - 1900) / 500 * width for t in (2000, 2299))
        assert not np.any((xs > left + 1) & (xs < right - 1))
        assert "M" in path[1:]


@pytest.mark.parametrize("theme", ["dusk", "light"])
def test_states_differ_without_colour(open_page: OpenPage, long_run: Path, theme: str) -> None:
    with open_page(long_run) as shown:
        shown.page.get_by_label("Theme").select_option(theme)
        seen: dict[str, np.ndarray] = {}
        for state, step in {"good": 50, "marginal": MARGINAL.start, "failed": FAILED.start}.items():
            go(shown, float(step))
            mark = shown.page.locator("tr[data-key=margin] .glyph")
            assert mark.get_attribute("data-state") == state
            # By place, not by element: rows are made again when a trend arrives.
            place = shown.page.evaluate(
                """() => { const b = document.querySelector('tr[data-key=margin] .glyph')
                     .getBoundingClientRect();
                     return { x: b.x, y: b.y, width: b.width, height: b.height }; }"""
            )
            picture = shown.page.screenshot(clip=place)
            image = Image.open(io.BytesIO(picture)).convert("L")
            grey = np.asarray(image.resize((28, 28)), dtype=float)
            background = grey[0, 0]
            seen[state] = np.abs(grey - background) > 25  # the shape only
            assert seen[state].any()
        for a, b in [("good", "marginal"), ("marginal", "failed"), ("good", "failed")]:
            assert np.mean(seen[a] != seen[b]) > 0.05, (a, b)
        ribbon = "document.querySelector('.ribbon .{}')"
        fills = [
            shown.page.evaluate(f"getComputedStyle({ribbon.format(s)}).fill")
            for s in ("good", "marginal", "failed")
        ]
        assert len(set(fills)) == 3 and "marginal-dots" in fills[1] and "outage-hatch" in fills[2]


TRACES = [
    # row, globe marks, profile marks, extra lane, tree rows (UI-SPEC section 6)
    ("tx_power", ["tx"], 1, True, ["gcs/mast"]),
    ("tx_gain", ["tx"], 0, True, ["gcs/mast"]),
    ("basic_loss", ["link"], 1, True, ["link:up"]),
    ("additive_loss", ["edge"], 1, True, []),
    ("polarisation_loss", ["tx", "rx"], 0, True, ["gcs/mast", "uav1/ant"]),
    ("rx_gain", ["rx"], 1, True, ["uav1/ant"]),
    ("rx_power", ["link"], 0, False, ["link:up"]),
    ("sensitivity", [], 0, False, []),
]


def settled(shown: Session, wanted: dict[str, Any]) -> Any:
    """What is highlighted, once it is as wanted or after 10 s (software frames are slow)."""
    for _ in range(100):
        got = shown.page.evaluate(
            """() => ({
              globe: [...document.querySelectorAll('[data-trace]:not([hidden])')]
                .map(e => e.dataset.trace),
              profile: document.querySelectorAll('.profile .trace-mark').length,
              lane: [...document.querySelectorAll('.timeline text')]
                .some(t => t.textContent.startsWith('Traced:')),
              tree: [...document.querySelectorAll('.tree li.traced')].map(e => e.dataset.id),
            })"""
        )
        if got == wanted:
            break
        shown.page.wait_for_timeout(100)
    return got


@pytest.mark.req("CONV-12.3-02")
def test_play_speed_pause_and_scrubbing_both_ways_drive_the_globe(
    open_page: OpenPage, long_run: Path
) -> None:
    # Seconds between the globe's clock and the epoch of the example (2026-01-01 00:00 UTC),
    # through Cesium's own Julian day and seconds of day. Day 0 is read at time 0.
    clock = "(c => c.dayNumber * 86400 + c.secondsOfDay)(lyrebird.globe.clock.currentTime)"
    with open_page(long_run, globe=True) as shown:
        page = shown.page
        go(shown, 0.0)
        start = page.evaluate(clock)

        def both() -> tuple[float, float]:
            at, time_s = page.evaluate(f"[{clock}, lyrebird.store.state.time_s]")
            # 1 ms: seconds of the Julian epoch in float64 are good to 0.03 ms.
            assert at - start == pytest.approx(time_s, abs=1e-3)
            return at, time_s

        page.get_by_role("button", name="300\u00d7").click()
        page.get_by_role("button", name="Play").click()
        shown.wait("lyrebird.store.state.time_s > 600")  # 2 s; 10 min at real speed
        page.get_by_role("button", name="Pause").click()
        _, paused = both()
        page.wait_for_timeout(300)
        assert both()[1] == paused
        plot = page.locator(".timeline .plot").bounding_box()
        assert plot is not None
        width = plot["width"] - 52 - 14
        y = plot["y"] + 120
        page.mouse.move(plot["x"] + 52 + 0.25 * width, y)
        page.mouse.down()
        for part in (0.75, 0.5):  # forward, then back
            page.mouse.move(plot["x"] + 52 + part * width, y)
            # One pixel is 10 799 s / width; a step is 1 s.
            assert both()[1] == pytest.approx(part * 10_799, abs=10_799 / width + 1)
        page.mouse.up()


@pytest.mark.req("CONV-12.4-02")
def test_measured_values_are_drawn_over_the_prediction(open_page: OpenPage, tmp_path: Path) -> None:
    run = measured_run(tmp_path / "measured")
    with open_page(run) as shown:
        assert shown.page.locator(".series.measured[data-lane]").count() == 0  # the first link
        shown.page.locator("[data-id='link:second']").click()
        shown.wait("document.querySelector('.series.measured[data-lane]')")
        reply = api(shown, "series?link=second&max_points=2000")
        present = [v for v in reply["measured"]["measured_rx_power_min_dbm"] if v is not None]
        assert len(present) > 30
        path = shown.page.locator(".series.measured[data-lane]").get_attribute("d") or ""
        # One dot at the least and one at the greatest value of each step that has any.
        assert path.count("M") == 2 * len(present)
        assert shown.page.locator(".series.predicted[data-lane=rx_power]").count() == 1


@pytest.mark.req("CONV-12.2-02")
@pytest.mark.req("CONV-12.2-03")
def test_globe_heights_are_the_stored_ellipsoidal_heights(
    open_page: OpenPage, terrain_run: Path
) -> None:
    with open_page(terrain_run, globe=True) as shown:
        go(shown, 10.0)
        at = shown.page.evaluate("lyrebird.store.state.time_s")
        pose = api(shown, f"platforms?time={at}%20s")["platforms"]["uav1"]
        # WGS 84 geodetic to ECEF: N = a / sqrt(1 - e2 sin2(lat)); x = (N + h) cos(lat) cos(lon),
        # y = (N + h) cos(lat) sin(lon), z = (N (1 - e2) + h) sin(lat).
        a, f = 6378137.0, 1 / 298.257223563
        e2 = f * (2 - f)
        lat, lon, h = pose["lat_rad"], pose["lon_rad"], pose["height_m"]
        n = a / np.sqrt(1 - e2 * np.sin(lat) ** 2)
        want = [
            (n + h) * np.cos(lat) * np.cos(lon),
            (n + h) * np.cos(lat) * np.sin(lon),
            (n * (1 - e2) + h) * np.sin(lat),
        ]
        got = shown.page.evaluate(
            """() => { const g = lyrebird.globe;
                 const p = g.dataSources.get(0).entities.getById('platform/uav1').position
                   .getValue(g.clock.currentTime); return [p.x, p.y, p.z]; }"""
        )
        # 0.1 m: the aircraft is drawn between the fast samples of the CZML. A geoid shift
        # would be 20 m (N_M in tests/pipeline/test_pipeline_terrain.py).
        assert got == pytest.approx(want, abs=0.1)
        callout = shown.page.locator("[data-overlay=callout]").text_content() or ""
        assert f"{text_of(h)} m WGS 84 ellipsoid" in callout
        # The drawn surface is never offered as a measurement.
        assert shown.page.get_by_role("button", name=re.compile("measure", re.I)).count() == 0
        assert "Display terrain" in (shown.page.locator(".cursor-card").text_content() or "")


def test_trace_lights_up_the_right_things(open_page: OpenPage, terrain_run: Path) -> None:
    with open_page(terrain_run, globe=True) as shown:
        go(shown, 10.0)
        for row, globe, profile, lane, tree in TRACES:
            shown.page.locator(f"tr[data-key={row}]").click()
            shown.page.keyboard.press("t")
            wanted = {"globe": globe, "profile": profile, "lane": lane, "tree": tree}
            assert settled(shown, wanted) == wanted, row
            shown.page.keyboard.press("Escape")
            nothing = {"globe": [], "profile": 0, "lane": False, "tree": []}
            assert settled(shown, nothing) == nothing, row


@pytest.mark.req("CONV-12.4-04")
def test_profile_is_drawn_and_labelled(open_page: OpenPage, terrain_run: Path) -> None:
    with open_page(terrain_run) as shown:
        go(shown, 1.2)
        shown.wait("document.querySelector('.profile .ray')")
        labels = shown.page.locator(".profile .edge-label").all_text_contents()
        at = shown.page.evaluate("lyrebird.store.state.time_s")
        reply = api(shown, f"profile?link=up&time={at}%20s")
        assert labels[0] == (
            f"Bullington point {text_of(reply['bullington_distance_m'] / 1000)} km · "
            f"{text_of(reply['additive_loss_db'])} dB"
        )
        assert labels[1].startswith(f"clearance {text_of(reply['clearance_m'])} m")
        for preset in ("default", "least"):
            if preset == "least":
                shown.page.evaluate(
                    """() => { const a = document.getElementById('app');
                       a.style.setProperty('--w-profile', '360px');
                       a.style.setProperty('--h-bottom', '180px'); }"""
                )
                shown.page.wait_for_timeout(300)
            boxes = shown.page.evaluate(
                """() => [...document.querySelectorAll('.profile .plot text')]
                   .map(t => { const b = t.getBoundingClientRect();
                               return [t.textContent, b.left, b.top, b.right, b.bottom]; })"""
            )
            for i, (a, l1, t1, r1, b1) in enumerate(boxes):
                for b, l2, t2, r2, b2 in boxes[i + 1 :]:
                    apart = r1 <= l2 + 1 or r2 <= l1 + 1 or b1 <= t2 + 3 or b2 <= t1 + 3
                    assert apart, (preset, a, b)


@pytest.mark.req("CONV-12.4-01")
def test_tree_hides_on_the_globe_only(open_page: OpenPage, terrain_run: Path) -> None:
    with open_page(terrain_run, globe=True) as shown:
        go(shown, 10.0)
        before = budget(shown)
        show = """id => { const all = lyrebird.globe.dataSources;
                  return all.get(0).entities.getById(id).show; }"""
        assert shown.page.evaluate(show, "link/up") is True
        node = shown.page.locator("[role=treeitem][data-id=uav1]")
        node.focus()
        shown.page.keyboard.press("Space")
        for entity in ("platform/uav1", "boresight/uav1/ant", "link/up"):
            assert shown.page.evaluate(show, entity) is False, entity
        assert shown.page.evaluate(show, "platform/gcs") is True
        assert budget(shown) == before
        shown.page.keyboard.press("ArrowDown")
        assert shown.page.evaluate("document.activeElement.dataset.id") == "uav1/ant"
        assert not shown.page.evaluate("lyrebird.store.state.playing")


def test_a_flag_in_the_inbox_moves_the_cursor_and_traces(
    open_page: OpenPage, long_run: Path
) -> None:
    with open_page(long_run, globe=True) as shown:
        shown.page.locator(".flag-item[data-flag=F2]").click()
        shown.wait("lyrebird.store.state.display.step_time_s === 200")
        shown.wait("document.querySelector('tr[data-key=tx_gain].traced')")
        # The same identifier in the table, on the timeline and in the inbox.
        assert shown.page.locator("tr[data-key=tx_gain] .flag-badge").text_content() == "F2"
        assert shown.page.locator("tr[data-key=rx_gain] .flag-badge").text_content() == "F1"
        assert shown.page.locator("tr .flag-badge").count() == 2
        assert shown.page.locator(".flag-mark[data-flag=F2]").count() == 1
        on_globe = shown.page.locator("[data-overlay] .flag-badge").all_text_contents()
        assert sorted(on_globe) == ["F1", "F2"]
        assert shown.page.locator(".flag-item.active[data-flag=F1]").count() == 1
        colour = shown.page.evaluate(
            "getComputedStyle(document.querySelector('tr .flag-badge')).backgroundColor"
        )
        assert colour == "rgba(0, 0, 0, 0)"  # never a fill


@pytest.mark.req("CONV-12.4-05")
def test_antenna_view_shows_the_stored_direction(open_page: OpenPage, long_run: Path) -> None:
    with open_page(long_run) as shown:
        go(shown, 30.0)
        shown.page.get_by_role("tab", name="Antenna view").click()
        reply = api(shown, "display?time=30%20s")["directions"]["tx"]
        facts = shown.page.locator(".facts").text_content() or ""
        assert f"gain {text_of(reply['gain_dbi'])} dBi" in facts
        theta = text_of(float(np.degrees(reply["theta_rad"])))
        assert f"theta {theta}°" in facts
        shown.wait(
            """(() => { const c = document.querySelector('canvas.pattern');
               const d = c.getContext('2d').getImageData(c.width / 2, c.height / 2, 1, 1).data;
               return d[3] > 0; })()"""
        )


@pytest.mark.parametrize("theme", ["dusk", "light"])
def test_axe_finds_nothing_serious(open_page: OpenPage, terrain_run: Path, theme: str) -> None:
    source = (build_viewer.VIEWER / "node_modules" / "axe-core" / "axe.min.js").read_text("utf-8")
    with open_page(terrain_run, globe=True) as shown:
        shown.page.get_by_label("Theme").select_option(theme)
        go(shown, 10.0)
        shown.page.evaluate(source)
        for popover in (False, True):
            if popover:
                shown.page.locator("tr[data-key=basic_loss]").click(button="right")
                assert shown.page.get_by_role("dialog").is_visible()
            found = shown.page.evaluate("axe.run().then(r => r.violations)")
            bad = [
                (v["id"], [n["html"][:120] for n in v["nodes"]][:3])
                for v in found
                if v["impact"] in ("serious", "critical")
            ]
            assert bad == []


def test_without_webgl_the_other_panels_work(
    browser: Browser, bundle: Path, terrain_run: Path
) -> None:
    with (
        serving(LocalServer(RunApi(terrain_run), bundle)) as server,
        session(browser) as shown,
    ):
        shown.page.add_init_script(
            "const get = HTMLCanvasElement.prototype.getContext;"
            "HTMLCanvasElement.prototype.getContext = function (kind, ...rest) {"
            " return kind.startsWith('webgl') ? null : get.call(this, kind, ...rest); };"
        )
        shown.page.goto(server.url)
        shown.wait("document.documentElement.dataset.globe === 'failed'")
        shown.wait("document.querySelector('tr[data-key=margin]')")
        message = shown.page.locator("#globe").text_content() or ""
        assert "The globe cannot be drawn" in message


def test_start_page_opens_a_run(browser: Browser, bundle: Path, terrain_run: Path) -> None:
    with (
        serving(LocalServer(RunsApi(terrain_run.parent), bundle)) as server,
        session(browser) as shown,
    ):
        shown.page.goto(server.url)
        shown.page.get_by_role("link", name="pipeline-test").click()
        shown.wait("document.querySelector('tr[data-key=margin]')")
        assert "run=run" in shown.page.url
        assert shown.outside(server.url) == [] and shown.problems == []


@pytest.mark.req("CONV-12.6-02")
def test_the_default_build_ignores_a_token_anywhere(
    browser: Browser, bundle: Path, terrain_run: Path, tmp_path: Path
) -> None:
    file = tmp_path / "viewer.json"
    file.write_text('{"ion_token": "secret-value"}', encoding="utf-8")
    with (
        serving(LocalServer(RunApi(terrain_run), bundle, settings=Settings(file))) as server,
        session(browser) as shown,
    ):
        shown.page.add_init_script("localStorage.setItem('ion_token', 'secret-value')")
        shown.page.goto(server.url + "?ion_token=secret-value&online=on#ion_token=secret-value")
        shown.wait("document.documentElement.dataset.globe === 'ready'")
        shown.page.wait_for_timeout(1000)
        assert shown.outside(server.url) == []
        assert "secret-value" not in shown.page.evaluate(
            "fetch('api/settings').then(r => r.text())"
        )
        assert not shown.page.get_by_text("ion", exact=True).count()


@pytest.mark.unit
def test_colours_and_number_formats_are_in_one_place() -> None:
    """UI rules: raw colours only in tokens.css, toFixed only in the formatting module."""
    source = build_viewer.VIEWER / "src"
    files = [p for p in source.rglob("*") if p.suffix in (".ts", ".css", ".html")]
    assert len(files) > 10
    for path in files:
        text = path.read_text(encoding="utf-8")
        if path.name != "tokens.css":
            assert not re.findall(r"#[0-9a-fA-F]{3,8}\b(?![\w-])", text), path.name
        if path.name != "format.ts":
            assert "toFixed" not in text, path.name


def luminance(colour: str) -> float:
    """Relative luminance of #rrggbb (WCAG 2.2, its definition of relative luminance)."""
    parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


@pytest.mark.unit
def test_state_colours_have_contrast_in_the_design_tokens() -> None:
    """WCAG 2.2, success criterion 1.4.11: 3:1 for graphics that carry meaning."""
    text = (build_viewer.VIEWER / "src" / "tokens.css").read_text(encoding="utf-8")
    themes = re.split(r"(?=\[data-theme=)", text)[1:]
    assert len(themes) >= 2
    checked = 0
    for block in themes:
        tokens = dict(re.findall(r"--([\w-]+):\s*(#[0-9a-fA-F]{6})\b", block.split("}")[0]))
        pairs = [(f"state-{s}", "surface-panel") for s in ("good", "marginal", "failed")]
        pairs += [("semantic-flag", "surface-panel")]
        for front, back in pairs:
            if front in tokens:
                a, b = sorted((luminance(tokens[front]), luminance(tokens[back])), reverse=True)
                assert (a + 0.05) / (b + 0.05) >= 3, (front, back, tokens[front], tokens[back])
                checked += 1
    everywhere = dict(re.findall(r"--(globe-[\w-]+):\s*(#[0-9a-fA-F]{6})\b", text))
    for state in ("good", "marginal", "failed", "flag"):
        a, b = luminance(everywhere[f"globe-{state}"]), luminance(everywhere["globe-casing"])
        assert (a + 0.05) / (b + 0.05) >= 3, state
        checked += 1
    assert checked == 12


BASELINES = Path(__file__).parent / "baselines"
DIFFERENT = build_viewer.REPO_ROOT / "build" / "different-from-baseline"


@pytest.mark.skipif(sys.platform != "linux", reason="baselines are for Linux font rendering")
@pytest.mark.parametrize("theme", ["dusk", "light"])
def test_panels_look_like_the_baselines(open_page: OpenPage, terrain_run: Path, theme: str) -> None:
    """Set LYREBIRD_UPDATE_BASELINES=1 to rewrite them; a person then reviews the pictures.

    Up to 0.1 % of a panel's pixels may differ by more than 40 of 255, for glyph edges that move
    between Chromium builds. This finds a lost row or curve, not one wrong digit: the numbers
    are checked as text above.
    """
    with open_page(terrain_run) as shown:
        shown.page.get_by_label("Theme").select_option(theme)
        shown.page.evaluate("lyrebird.store.set({ selected: 'basic_loss' })")
        go(shown, 10.0)
        shown.wait("document.querySelectorAll('.spark .line, .spark .flat').length > 8")
        shown.wait("document.querySelector('.series.predicted[data-lane=margin]')")
        shown.wait("document.querySelector('.profile .ray')")
        shown.page.wait_for_timeout(500)
        wrong = {}
        for panel in ("scenario", "inspector", "profile", "timeline"):
            data = shown.page.locator(f"[data-region={panel}]").screenshot()
            file = BASELINES / f"{panel}-{theme}.png"
            if os.environ.get("LYREBIRD_UPDATE_BASELINES") == "1":
                file.parent.mkdir(exist_ok=True)
                file.write_bytes(data)
            got, want = (
                np.asarray(Image.open(source).convert("RGB"), dtype=int)
                for source in (io.BytesIO(data), file)
            )
            same_size = got.shape == want.shape
            differs = np.mean(np.abs(got - want).max(axis=2) > 40) if same_size else 1.0
            if differs >= 0.001:
                wrong[panel] = float(differs)
                DIFFERENT.mkdir(parents=True, exist_ok=True)
                (DIFFERENT / file.name).write_bytes(data)  # CI keeps these for a person to see
        assert wrong == {}, f"the pictures are in {DIFFERENT}"
