/**
 * UI data contract for Direction C (Traceable console).
 *
 * The Python core is the single source of truth for every number. The UI never
 * recomputes physics: it formats, plots and cross-highlights what the core sends.
 * Mirror these types on the Python side (dataclasses or pydantic) and validate
 * fixtures/c_sample_scenario.json against BOTH in CI.
 *
 * Units are fixed per field and named in the field suffix:
 *   _s seconds since scenario start, _db dB, _dbw dBW, _dbi dBi, _m metres,
 *   _km kilometres, _deg degrees, _mhz MHz, _hz Hz.
 * Missing values are null, never 0 or NaN.
 */

export type MarginState = 'good' | 'marginal' | 'failed';
export type Unit = 'dB' | 'dBW' | 'dBi';

/* ---------- scenario + tree ---------- */

export interface Scenario {
  id: string;
  name: string;
  start_utc: string;          // ISO 8601, Z
  duration_s: number;
  freq_mhz: number;           // per-link in future; scenario default for now
  bandwidth_mhz: number;
  models: string[];           // e.g. ["ITM 1.2.2", "ITU-R P.526-15"]; shown in status bar
  terrain: { dem: string; k_factor: number };
  thresholds: { required_margin_db: number; marginal_db: number };  // default 0.0 / 3.0
}

export interface Antenna { id: string; desc: string; visible: boolean }
export interface Platform { id: string; kind: 'aircraft' | 'ground_station' | 'vehicle' | 'ship'; visible: boolean; antennas: Antenna[] }
export interface LinkRef { id: string; name: string; tx: string; rx: string; visible: boolean; active: boolean }
export interface DataSource { id: string; name: string; samples?: number; rate_hz?: number; desc?: string }
export interface ScenarioTree { platforms: Platform[]; links: LinkRef[]; data_sources: DataSource[] }

/* ---------- link budget at a time ---------- */

export interface Provenance {
  summary: string;                         // one line, shown in tooltip and popover header
  inputs?: Record<string, unknown>;        // the actual inputs used, rendered as key/value list
  formula?: string;                        // optional, monospace in the popover
  source_ref?: string;                     // file#pointer or log sample index, rendered as a copyable id
}

export interface BudgetRow {
  key: string;                             // stable: tx, feed, gtx, btl, fs, dif, gas, pol, grx, pr, n, snr, req, m
  label: string;
  value: number | null;                    // signed contribution in dB for losses (e.g. -2.1)
  unit: Unit;
  kind: 'contribution' | 'result' | 'reference';
  parent: string | null;                   // 'btl' for its components
  expandable: boolean;
  provenance: Provenance;
  flags: string[];                         // flag ids affecting this row at this time
  flight_min: number | null;
  flight_max: number | null;
  running_level_dbw: number | null;        // cumulative level after this row (contributions only)
  running_level_label?: string | null;     // e.g. "EIRP"
}

export interface BudgetAtTime {
  link_id: string;
  t_s: number;
  distance_km: number;
  state: MarginState;
  budget: BudgetRow[];                     // display order as sent
}

/* ---------- time series ---------- */

/**
 * Plot data is requested for a time window and a pixel width. The core returns a
 * min/max envelope per pixel column computed from FULL-RATE data, so a one-sample
 * dip is never lost to decimation. Do not use LTTB or averaging for margin.
 */
export interface SeriesRequest { link_id: string; t0_s: number; t1_s: number; px: number; terms?: string[] }

export interface Envelope { t_s: number[]; min: (number | null)[]; max: (number | null)[]; mid: (number | null)[] }

export interface SeriesWindow {
  link_id: string;
  t0_s: number; t1_s: number;
  margin_db: Envelope;
  pr_pred_dbw: Envelope;
  pr_meas_dbw: { t_s: number[]; v: (number | null)[] };   // raw points, thinned to <= 2 per px
  terms?: Record<string, Envelope>;                       // for traced-term lane and sparklines
  outages: Interval[];                                    // computed on full-rate data, never from the envelope
}

export interface Interval { t0_s: number; t1_s: number }

export interface LinkStats { outage_s: number; availability_pct: number; min_margin_db: number; max_margin_db: number }

/* ---------- flags ---------- */

export interface Flag {
  id: string;                              // F1, F2... stable within a computed run
  kind: 'Model validity' | 'Input data' | 'Measured data' | string;
  t0_s: number; t1_s: number;
  text: string;                            // short, neutral wording
  detail: string | null;                   // what was done about it
  affects: { link: string; term: string | null };
}

/* ---------- path profile ---------- */

export interface PathProfile {
  link_id: string; t_s: number;
  distance_km: number;
  tx: { antenna: string; h_amsl_m: number; ground_m?: number };
  rx: { antenna: string; h_amsl_m: number };
  wavelength_m: number;
  k_factor: number;
  earth_bulge_included: boolean;           // terrain heights already include effective-earth bulge
  terrain: { d_km: number; h_m: number }[];
  buildings: { d0_km: number; d1_km: number; base_m: number; top_m: number }[];
  edges: { d_km: number; what: string; clearance_m: number; nu?: number; loss_db: number }[];
  fresnel_r1_m?: { d_km: number; r_m: number }[];  // if absent, UI may compute r1 = sqrt(lambda*d1*d2/d) FOR DRAWING ONLY
}

/* ---------- core API surface (transport is an open decision) ---------- */

export interface CoreApi {
  getScenario(): Promise<{ scenario: Scenario; tree: ScenarioTree }>;
  getBudget(link_id: string, t_s: number): Promise<BudgetAtTime>;           // target < 50 ms
  getSeries(req: SeriesRequest): Promise<SeriesWindow>;                      // target < 100 ms for 3 h at 50 Hz
  getStats(link_id: string): Promise<LinkStats>;
  getFlags(link_id?: string): Promise<Flag[]>;
  getProfile(link_id: string, t_s: number): Promise<PathProfile>;
  getTrack(platform_id: string): Promise<{ t_s: number[]; lat_deg: number[]; lon_deg: number[]; h_amsl_m: number[] }>;
}
