import assert from "node:assert/strict";
import { test } from "node:test";
import * as f from "../src/format.ts";

test("minus sign, negative zero and rounding half away from zero", () => {
  assert.equal(f.db(-142), "−142.0");
  assert.equal(f.db(-0), "0.0");
  assert.equal(f.db(-0.04), "0.0");
  assert.equal(f.db(0.25), "0.3"); // toFixed and round-half-even would give 0.3 and 0.2
  assert.equal(f.db(-0.25), "−0.3");
  assert.equal(f.db(1.05), "1.1"); // 1.05 in binary is below 1.05
  assert.equal(f.fixed(1.005, 2), "1.01");
  assert.equal(f.db(1e-9), "0.0");
});

test("missing is a dash and a pattern null is minus infinity", () => {
  for (const show of [f.db, f.signedDb, f.km, f.metres, f.height, f.degrees, f.count, f.percent, f.clock])
    assert.equal(show(null), "—");
  assert.equal(f.coordinates(null, 1), "—");
  assert.equal(f.db("-inf"), "−∞");
  assert.equal(f.signedDb("-inf"), "−∞ dB");
});

test("the formats of UI-SPEC section 8", () => {
  assert.equal(f.signedDb(2.44), "+2.4 dB");
  assert.equal(f.signedDb(-1.46), "−1.5 dB");
  assert.equal(f.signedDb(0.01), "0.0 dB");
  assert.equal(f.km(38_400), "38.4 km");
  assert.equal(f.height(1180), "1180.0 m WGS 84 ellipsoid");
  assert.equal(f.degrees(Math.PI), "180.0°");
  assert.equal(f.coordinates((-33.6412 * Math.PI) / 180, (150.2785 * Math.PI) / 180), "33.6412°S 150.2785°E");
  assert.equal(f.megahertz(2.45e9), "2450.0 MHz");
  assert.equal(f.count(11560), "11 560");
  assert.equal(f.count(999), "999");
  assert.equal(f.percent(95.114), "95.11 %");
  assert.equal(f.elapsed(6157), "T+01:42:37");
  assert.equal(f.elapsed(-1.5, true), "T−00:00:01.5");
  assert.equal(f.utc("2026-10-21T03:14:37.500000000Z"), "2026-10-21 03:14:37 UTC");
});
