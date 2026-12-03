// The run API (src/link_lyrebird/server/api.py). Types mirror its replies; nothing is computed.
import type { MarginState } from "./dom.ts";
import type { Value } from "./format.ts";

export type Statistic = "worst" | "best";
export interface Flag {
  id: string; name: string; link_id: string; kind: string; text: string; term: string | null;
  start_s: number; end_s: number;
}
export interface BudgetRow {
  key: string; label: string; value: Value; unit: string;
  kind: "contribution" | "component" | "result" | "reference";
  parent: string | null; level_dbm: Value; level_label: string | null;
  source: string; formula: string | null; flags: string[];
}
export interface Step { run_id: string; step: number; step_time_s: number; step_time_utc: string | null }
export interface Display extends Step {
  link_id: string; statistic: Statistic; sample_time_s: Value; window_s: number; samples: number;
  rows: BudgetRow[]; mean: { key: string; label: string; value: Value; unit: string; source: string }[];
  state: MarginState; marginal_margin_db: number; flags: Flag[];
  directions: Record<"tx" | "rx", { theta_rad: Value; phi_rad: Value; gain_dbi: Value }>;
}
export interface Pose {
  kind: string; lat_rad: Value; lon_rad: Value; height_m: Value;
  yaw_rad: Value; pitch_rad: Value; roll_rad: Value;
}
export interface Look { azimuth_rad: Value; elevation_rad: Value; range_m: Value }
export interface Platforms extends Step {
  platforms: Record<string, Pose>;
  looks: Record<string, { from_tx: Look; from_rx: Look }>;
}
type Column = Value[];
export interface Profile extends Step {
  link_id: string; columns: Record<string, Column> | null; why_missing: string | null;
  drawing: { terrain_m: Column; surface_m: Column; fresnel_low_m: Column; fresnel_high_m: Column } | null;
  bullington_distance_m: Value; bullington_nu: Value; clearance_m: Value; fresnel_radius_m: Value;
  additive_loss_db: Value;
}
export interface Term {
  key: string; unit: string; level: number | null; why_missing: string | null;
  columns: { time_first_s: number[]; time_last_s: number[]; low: Column; high: Column; missing_steps: number[] } | null;
}
export interface Series {
  level: number | null; columns: Record<string, Column>; measured: Record<string, Column> | null;
}
export interface Span { start_s: number; end_s: number }
export interface Summary {
  states: (Span & { state: MarginState })[]; outages: Span[]; outage_s: number; no_data_s: number;
  availability_percent: Value; lowest_margin_db: Value; highest_margin_db: Value; marginal_margin_db: number;
}
export interface Link {
  id: string; tx: string; rx: string; frequency_hz: number; margin_mode: string;
  marginal_margin_db?: number; measured: { path: string; quantity: string } | null;
  propagation: { primary: { model: string; standard: string }; additional: { model: string; standard: string }[] };
}
export interface Manifest {
  run_id: string; run_time_utc: string;
  scenario: { name: string; epoch_utc: string };
  timeline: { analysis_step_s: number; analysis_steps: number; first_step_s: number; last_step_s: number };
  terrain: { k_factor: number; dem: { path: string; kind: string; vertical_datum: string } } | null;
  platforms: { id: string; kind: string; antennas: { id: string }[] }[];
  links: Link[];
  inputs: { role: string; path: string; size_bytes: number }[];
}
export interface Tiles { tiles: boolean; terrain: boolean; run_has_dem: boolean; same_dem: boolean | null }
export interface RunEntry { name: string; run_id: string; scenario: string; run_time_utc: string; links: string[] }
export type Settings = Partial<{
  theme: "dusk" | "light" | "auto"; preset: string; scenario_width_px: number; inspector_width_px: number;
  profile_width_px: number; bottom_height_px: number; scenario_open: boolean; inspector_open: boolean;
  profile_open: boolean; timeline_open: boolean; trend_minutes: number; ion_token: string;
}>;

export class ApiError extends Error {}

export class Api {
  readonly run: string | null;
  constructor(run: string | null) { this.run = run; }

  url(path: string, query: Record<string, string | number> = {}): string {
    const all = new URLSearchParams(Object.entries(query).map(([k, v]) => [k, String(v)]));
    if (this.run !== null) all.set("run", this.run);
    const text = all.toString();
    return `api/${path}${text ? `?${text}` : ""}`;
  }

  async get<T>(path: string, query: Record<string, string | number> = {}): Promise<T> {
    const reply = await fetch(this.url(path, query));
    const body = (await reply.json()) as T & { error?: string };
    if (!reply.ok) throw new ApiError(body.error ?? `${path}: status ${reply.status}`);
    return body;
  }
}

export async function readSettings(): Promise<Settings> {
  const reply = await fetch("api/settings");
  return reply.ok ? ((await reply.json()) as Settings) : {};
}
/** null removes a setting. A failure to save is reported, never fatal. */
export async function saveSettings(changes: { [K in keyof Settings]?: Settings[K] | null }): Promise<void> {
  const reply = await fetch("api/settings", {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes),
  });
  if (!reply.ok) console.warn(`settings not saved: ${await reply.text()}`);
}
