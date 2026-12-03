# 0022: Parallel runs, caches, envelopes and benchmarks (Stage 10)

- Status: accepted for Stage 10. Items marked "owner" were ruled on by the
  owner on 2026-12-03; items marked **review** are choices made during the
  work that the owner has not ruled on.
- Date: 2026-12-03
- Stage: 10, branch `stage-10`
- Related: decisions 0010, 0011, 0013 and 0019; design doc 11.3, 11.4, 13.1

## Context

Stage 10 must make hours of high-rate logs run in acceptable time "with
identical answers" (PLAN.md). Design doc 11.3 said that profiles are cached
"by quantised endpoint position". Rounding end points changes profiles, and
reusing a nearby one makes a result depend on which step ran first, so the
two statements conflicted. Design doc 13.1 also listed only two files in a run
folder, with no place for the plotting envelopes of 11.4.

## Decision

1. **Profile cache: exact end points (owner).** A profile is reused only when
   both ground points and the spacing rule are the same float64 values. It
   helps fixed or parked ends and several links between the same antennas in
   the same direction. It does not help a moving aircraft. Design doc 11.3 is
   amended.
2. **Envelopes: a third file in the run folder (owner).** `envelopes.parquet`
   is written with every run and hashed in the manifest. Run folders written
   earlier still read. Design doc 13.1 gains a bullet.
3. **Envelope layout (review).** Bins of 16 consecutive steps, then 4 times as
   many at each level until one bin holds the link. Each bin stores the
   smallest and largest present value of the nine power, SNR and margin
   series, its count of missing steps and the union of its flags.
4. **Fixed chunks (review).** The unit of work is one link over at most 50 000
   fast samples, and at most 128 analysis steps if any link has a slow model.
   Chunks depend on the timelines and the models, never on the number of
   processes, so serial and parallel runs do the same array operations. That
   is what makes them byte-identical, rather than a tolerance.
5. **Spawned processes everywhere (review).** Linux uses the same start method
   as Windows; forking after GDAL, PROJ and Arrow are loaded is not safe. The
   executable calls `multiprocessing.freeze_support()`.
6. **Number of processes (review).** `lyrebird run --jobs N`. Without it, one
   per logical processor, or 1 for a run with no slow model and fewer than 32
   chunks, where starting workers costs about what it saves. The choice
   follows the amount of work and not a particular machine (owner's remark,
   2026-12-03: the tool often runs on more powerful machines than the
   development laptop). `compute_run` defaults to 1, because a script needs a
   `__main__` guard to use more.
7. **DEM reads (review).** Tiles of 256 x 256 pixels, at most 64 MiB of them
   per process. The file is opened for each batch of missing tiles and closed
   again. A damaged part of a DEM is now an error only if a profile needs it.
8. **Benchmarks (review).** `pytest -m bench --bench`. Budgets are stored per
   machine in `tests/bench/budgets.toml`. A machine that is not listed is held
   to the reference machine's limits, which are loose for a faster one, and
   the test prints what it measured so the machine can be added.

## Consequences

- The terrain step limit (decision 0019) runs one task per link. Its probes
  are not split further, so it uses at most as many processes as links.
- Reading logs is not split, and is most of a free-space run's time.
- Each worker process takes memory of its own; `--jobs` limits it.
- Measurements are in `docs/performance.md`.

## Amendment (owner, 2026-12-03)

The benchmarks are optional. They are not run in CI and are not part of the
stage gate. `pytest` skips them unless `--bench` is given; the budgets and the
tests stay for use by hand. A slowdown or a rise in memory is therefore not
caught automatically.
