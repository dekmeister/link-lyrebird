import assert from "node:assert/strict";
import { test } from "node:test";
import type { Flag, Manifest } from "../src/api.ts";
import { ticks } from "../src/dom.ts";
import { Store } from "../src/store.ts";
import { pack } from "../src/timeline.ts";

const flag = (id: string, link_id: string, start_s: number, end_s: number) => ({ id, link_id, start_s, end_s }) as Flag;
// Steps of 0.5 s from 10 s to 20 s; flag intervals start half a step before their first step.
const store = () => new Store(
  { timeline: { first_step_s: 10, last_step_s: 20, analysis_step_s: 0.5 }, links: [{ id: "a" }, { id: "b" }] } as Manifest,
  [flag("F1", "a", 11.75, 13.25), flag("F2", "b", 13.75, 14.25), flag("F3", "a", 15.75, 16.25)]);

test("the cursor snaps to steps and stays in the run", () => {
  const s = store();
  s.go(12.3);
  assert.equal(s.state.time_s, 12.5);
  s.stepBy(-1);
  assert.equal(s.state.time_s, 12);
  s.go(99);
  assert.equal(s.state.time_s, 20);
  s.stepBy(-100);
  assert.equal(s.state.time_s, 10);
});

test("flag jumps go to first steps on the active link only", () => {
  const s = store();
  s.jumpFlag(1);
  assert.equal(s.state.time_s, 12);
  s.jumpFlag(1);
  assert.equal(s.state.time_s, 16);
  s.jumpFlag(1);
  assert.equal(s.state.time_s, 16);
  s.jumpFlag(-1);
  assert.equal(s.state.time_s, 12);
});

test("the zoom keeps its span at the ends of the run and never goes below four steps", () => {
  const s = store();
  s.zoom(18, 23);
  assert.deepEqual([s.state.from_s, s.state.to_s], [15, 20]);
  s.zoom(12, 12.1);
  assert.deepEqual([s.state.from_s, s.state.to_s], [12, 14]);
  s.zoom(0, 1000);
  assert.deepEqual([s.state.from_s, s.state.to_s], [10, 20]);
});

test("listeners hear only of real changes", () => {
  const s = store();
  let calls = 0;
  s.subscribe(() => { calls += 1; });
  s.set({ link: "a" });
  assert.equal(calls, 0);
  s.set({ link: "b" });
  assert.equal(calls, 1);
});

test("overlapping flags go to different rows, and rows are used again", () => {
  assert.deepEqual(pack([{ start_s: 0, end_s: 10 }, { start_s: 2, end_s: 4 }, { start_s: 4, end_s: 6 }, { start_s: 10, end_s: 11 }]), [0, 1, 1, 0]);
  assert.deepEqual(pack([{ start_s: 0, end_s: 1 }, { start_s: 1, end_s: 2 }], 1), [0, 1]); // room for the label
});

test("ticks are round, inside the range and not too many", () => {
  assert.deepEqual(ticks(-12, 23, 4), [-10, 0, 10, 20]);
  assert.deepEqual(ticks(5, 5, 4), [5]);
});
