# 0010: Timeline, time bases and the generic CSV log adapter

- Status: accepted with amendments (project owner, 2026-11-15)
- Date: 2026-11-15
- Stage: 4

## Context

Design doc sections 3.2, 3.3 and 11 fix the internal timeline (continuous
seconds from a UTC epoch, no leap seconds), the declared time bases, linear
ECEF and SLERP interpolation, no extrapolation, a gap limit, and min /
linear-mean / max aggregation. Stage 4 had to fill in how times are held,
which formats a log may use, how a CSV log is laid out, and the exact rules
at the edges. Two items in PLAN.md's open questions block Stage 4: the
fast-timeline rate and the default gap limit.

## Decision

1. **Exact time.** Instants are integer nanoseconds on the GPS scale from
   1980-01-06. Log timestamps are parsed with exact decimal arithmetic.
   Internal seconds from the epoch are formed from the exact integer
   difference and are correctly rounded for spans under 104 days. As a
   result, the same log read as GPS and as UTC differs by exactly 18.0 s.
2. **Leap seconds.** The IERS table (TAI - UTC from 1972, expiring
   2027-06-28) is in code. A test compares it entry by entry with the IERS
   `leap-seconds.list`, which is committed in `tests/data` from the
   public-domain IANA tz database. A UTC instant before 1972 or on or after the
   expiry is refused rather than guessed. `23:59:60` is accepted only on a
   leap-second day.
3. **Time bases and formats.** UTC: ISO 8601 (zone `Z`, `+00:00` or none) or
   Unix seconds. GPS: ISO 8601 GPS labels (no zone; `Z` is an error because it
   means UTC), seconds since the GPS epoch, or GPS week and seconds of week.
   Boot: seconds since boot plus a declared `boot_epoch_utc`.
4. **Clock offset.** `clock_offset` is added to every log time: true time =
   log time + offset. It is recorded in the trajectory's provenance (design
   doc 3.2: cross-vehicle alignment is an explicit, recorded input).
5. **Generic CSV layout.** The file is UTF-8 (a BOM is allowed),
   comma-separated, with one header row, and unknown columns are ignored. An
   empty cell or `nan` is missing: a missing time is an error, and a missing
   position or attitude value is a gap. The `columns` block maps each
   quantity to a column with a unit, or a time column with a format. Without
   it, the canonical names carry their units and format: `gps_time_s`,
   `utc_time` or `boot_time_s`; `lat_deg`, `lon_deg`, `height_m`; and
   optionally `yaw_deg`, `pitch_deg`, `roll_deg`. Attitude may instead be
   given as quaternion columns `qx qy qz qw`. A declared
   `magnetic_declination` (east positive) makes the yaw column magnetic: true
   = magnetic + declination.
6. **Raw files.** The adapter opens the log read-only, reads it once and
   hashes the bytes it parses, so the SHA-256 describes exactly the data used.
7. **Resampling edges.** A time step that falls exactly on a sample takes
   that sample's value, even at the edge of a gap. A gap is the interval
   between two consecutive valid samples. A sample with a missing value opens
   a gap; it is never treated as zero.
8. **Aggregation window.** Analysis step k covers the fast samples with t in
   [T_k - step/2, T_k + step/2). The two edges come from the same
   `(k +/- 1/2) x step` product, so each fast sample falls in exactly one
   window. A window that is empty or holds a missing sample has no
   aggregate. Linear means of dB quantities are formed in the linear power
   domain.
9. **Timelines** are anchored to the epoch: t_k = k x step, so the timelines
   of all links line up. The fast step is the requested step, but never finer
   than the slowest log's median sample interval (design doc 11.2, "capped by
   the slowest useful log rate").
10. **Design doc** sections 3.2, 3.3 and 11.2 gain one appended bullet each
    (items 4, 7 and 8).
11. **`lyrebird log-summary SCENARIO PLATFORM`** reads one log as a run would
    and prints the hash, sample counts, time span, intervals and provenance.
    The Stage 4 frozen test uses it, because Stage 4 adds a file format.

## Open questions left open, deliberately

- **Fast-timeline rate and default gap limit** (PLAN.md open question,
  blocks Stage 4). Neither has a default. The library functions take both as
  required arguments, and no scenario key is added yet. Stage 6 cannot build
  `lyrebird run` until the owner either sets defaults or decides that every
  scenario must state them.
- **Default analysis step.** Design doc 11.2 says "default 1 s,
  configurable", but section 16 still lists the default analysis step as an
  open question, and the schema (Stage 1) requires `analysis_step`. The
  schema was left as it is (stricter, and the example states 1 s). The owner
  should settle which text holds.
- **Track as heading.** Deriving heading from track when a log has no
  attitude (design doc 4.4, "allowed only as an explicit, flagged
  approximation") is not implemented. A log without attitude columns gives a
  trajectory with no attitude.
- **Real log formats** (PLAN.md open question) remain to be added as further
  adapters.

## Owner review (2026-11-15)

Accepted, with these amendments:

1. **Leap seconds after the table expires.** A UTC instant on or after the
   built-in table's expiry is still refused by default. The scenario may
   name a newer IERS `leap-seconds.list`, which is used when it expires
   later than the built-in table. The scenario may instead opt in to
   assuming that no leap second was added after the table expires; the
   assumption is recorded in the provenance (and in the run manifest from
   Stage 6) and every result that depends on it is flagged. If a leap second
   was in fact added, the error is 1 s between logs on different time bases.
   Each release also updates the built-in table.
2. **Fast step.** By default the fast step equals the slowest log's median
   sample interval, which is the finest the cap in item 9 allows. A scenario
   may request a coarser step.
3. **Gap limit.** A required scenario value with no default, because the
   right value depends on the vehicle's dynamics. A per-platform override may
   be added later.
4. **Missing samples** stay null, as in items 5, 7 and 8. Interpolating
   across short dropouts inside an aggregation window is a future need. A
   long dropout (for example one minute) gives null steps for its duration;
   the run continues on the far side and replay passes through the null
   steps.
5. **Analysis step** and how fast terms are aggregated are settled in
   decision 0011.
