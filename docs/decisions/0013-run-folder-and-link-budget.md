# 0013: Run folder, link budget details and the Stage 6 example

- Status: accepted (project owner, 2026-11-15). The run folder and layout were accepted on a short review; 290 K was confirmed as the example value, and the keys stay required with no default.
- Date: 2026-11-15
- Stage: 6

## Context

Stage 6 builds the first complete run: free-space loss, the link budget,
the run folder and the CLI. Decisions 0010 and 0011 fixed the timeline and
aggregation rules. Several smaller points were left to the build, and the
owner was not available. Two were forced by the environment: pyarrow could
not be installed, and the ITU-R P.525 text could not be fetched (the
session had no network access).

## Decision (proposed)

### Noise temperatures have no default

Design doc 6.2's noise model needs T_a (antenna noise temperature), and
T_phys (feeder physical temperature) whenever the feeder has loss. The
design doc gives neither a default, and decision 0006 allows defaults only
where the design doc states one. So in SNR mode a receiver must declare
`antenna_temperature`, and `feeder_temperature` if `feeder_loss` > 0 dB.
`lyrebird validate` reports either one missing. The design doc example and
`examples/example-flight` gain `antenna_temperature: 290 K` and
`feeder_temperature: 290 K`, plus `gap_limit: 2 s`, which decision 0010
made required.

*Owner confirmed 290 K for the examples (2026-11-15).* 290 K is the IEEE
standard reference temperature T0, and suits an antenna that looks at the
ground. It is not right for an antenna that looks at the sky, where the
antenna noise temperature is lower, or at VHF, where galactic noise raises
it. For that reason the keys stay required and there is no loader default.

### Scenario keys

```yaml
scenario:
  gap_limit: 0.5 s          # required (decision 0010)
  fast_step: 0.1 s          # optional; default the slowest log's median interval
  analysis_step: 1 s        # optional; default the fast step (decision 0011)
  leap_seconds:             # optional
    file: data/leap-seconds.list       # newer IERS list, used if it expires later
    assume_none_after_expiry: false    # opt-in assumption (decision 0010)
```

- A requested `fast_step` finer than the slowest log is raised to the log's
  interval, and the manifest says so. An `analysis_step` finer than the fast
  step is an error.
- The median interval is taken from the logs' exact integer nanoseconds, so
  a 10 Hz log gives exactly 0.1 s.
- A supplied leap-second file must pass its own `#h` SHA-1 integrity check
  (the algorithm reproduces the hash of the IANA copy in `tests/data`) and
  agree with every entry of the built-in table. Results whose instant is on
  or after the expiry carry the flag `leap_second_assumed` when the
  assumption is in use, and the manifest records the table and whether the
  assumption was used.

### Results file layout

One row per link per analysis step, in scenario link order, then step order.

- Keys: `link_id`, `step` (k), `time_s` (T_k), `samples` (fast samples in
  the window).
- Statistics: `rx_power_{min,mean,max}_dbm`, `snr_{min,mean,max}_db`,
  `margin_{min,mean,max}_db`. The mean is formed in watts.
- Constants per link: `noise_power_dbm`, `system_noise_temperature_k`,
  `tx_power_dbm`, `tx_feeder_loss_db`, `rx_feeder_loss_db`.
- Terms of the worst and best samples: `time_at_min_s`, `range_at_min_m`,
  `tx_gain_at_min_dbi`, `rx_gain_at_min_dbi`,
  `polarisation_loss_at_min_db`, `free_space_loss_at_min_db`,
  `basic_loss_at_min_db`, look angles `tx_theta_at_min_rad` and so on, and
  the same with `_at_max_`. The `_at_` names say these are the terms at the
  worst sample, not each term's own minimum (decision 0011).
- `flags`: a sorted list of flag names per row. The manifest gives each
  flag's meaning. A null row says why: `missing_rx_position`,
  `empty_window`, and so on.
- Missing values are Parquet nulls. -inf is a value (an ideal dipole's null
  on its axis), not missing.

The first and last analysis windows reach half a step before the first
sample and after the last. Without extrapolation they hold missing samples,
so with an analysis step coarser than the fast step those two rows are null.
That follows decision 0010's rule as written.

### Run identity and folder

- `inputs_sha256` is a SHA-256 over the scenario file's hash, every input
  file's role and hash, and the software versions: link-lyrebird, Python, NumPy,
  SciPy, pyproj, PROJ, pydantic and pyarrow. The versions are read from
  module attributes, so the frozen executable reports the same values. The
  run identifier is its first 16 hex digits. Paths are not part of it, so a
  moved scenario folder gives the same identifier.
- The default folder is `runs/<run id>/` beside the scenario. An existing
  folder is refused, never overwritten (design doc 13.1, immutable). The
  manifest is written last, so a folder with a manifest is complete.
- The run identifier is also written into the Parquet file's metadata, and
  the CSV export puts it in the first column (design doc 13.2).
- The manifest holds the wall-clock run time (design doc 13.1). It is the
  only non-deterministic value, and it is not in the results file.

### Free space: P.525 version not confirmed (since resolved: P.525-5 eq. (5), decision 0014)

Free-space loss is the closed form 20 log10(4 pi d f / c), derived from first
principles in `propagation/p525.py`. ITU-R P.525 states this loss, but the
Recommendation's text could not be fetched, so its version and equation
number are not cited from memory. The manifest's `standard` field says
"version not confirmed". *Owner action:* supply the P.525 PDF, so the version
and equation number can be cited in code and manifest (CLAUDE.md,
"Implementing standards").

### The Stage 6 example scenario

The design doc example uses P.528, P.526, a DEM, buildings, an AHD geoid
grid and ITU-R F.1336, none of which can run before Stages 7 and 8.
`examples/free-space/scenario.yaml` is the same scenario reduced to free
space: no environment, an ellipsoidal ground height, half-wave dipoles, and
a synthetic 10 Hz coordinated-turn log. PLAN.md's e2e criterion "lyrebird run
on the example scenario" uses it. The golden run is recorded from it.

### pyarrow: declared, not installed

pyarrow (Apache-2.0, named in design doc section 15) is declared in
`pyproject.toml`. The package index was unreachable from the session, and
installing outside the sandbox was refused, so pyarrow is not in the
development environment. Consequences:

- `link_lyrebird.results.table` (and CSV export) need only NumPy. Parquet I/O is
  in `link_lyrebird.results.parquet`, which imports pyarrow when called.
- Tests that need pyarrow use the `core_dependency` fixture. It skips in the
  fast loop and fails under `--require-reference`, the stage gate, as
  missing reference data does. The licence guard fails while a declared
  dependency is missing, which is correct.
- The Parquet and run-folder code was exercised out of band, with pyarrow
  26.0.0 under the machine's system Python 3.14 (which has NumPy and
  pyarrow but not the rest of the core). Results: a byte-identical repeat
  write, an exact round trip of every column, Parquet nulls where values
  are missing, the run identifier in the metadata, CSV identical to the
  venv's, and refusal of an overwrite and of a tampered file.

**Resolved the same day.** The owner installed pyarrow 26.0.1 in the
development environment. The full gate then passed (715 tests, coverage
98 %, 91 of 91 requirements verified). The frozen run check first failed:
the importlib import hid pyarrow from PyInstaller's analysis. It passed once
`tools/build_exe.py` named `pyarrow.parquet` as a hidden import. Stage 6 was
then merged.

## Consequences

- Design doc sections 6.2, 9 and 13.1 each gain one appended bullet, and the
  section 9 example gains the keys above.
- PLAN.md's Stage 6 row records the gate.
