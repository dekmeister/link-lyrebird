# Performance (Stage 10)

Measured 2026-12-03 on the development laptop: Intel Core i5-7300U (2 cores, 4
threads), 8 GB, Linux, Python 3.12. It is a modest machine; the tool often runs
on faster ones. Figures are single measurements, so treat differences of about
10 % as noise. Choices are in decision 0022, limits in
`tests/bench/budgets.toml`.

## The 4-hour benchmarks

One 100 Hz log of 1 440 001 samples (about 170 MB of CSV), an uplink and a
downlink. Times include writing the run folder.

| Case | Processes | Time | Peak memory, main process |
| --- | --- | --- | --- |
| Free space, default analysis step (2 880 002 rows) | 1 | 42.2 s | 3082 MiB |
| P.528 with P.526 over a 30 m DEM, 1 s analysis step (28 802 rows) | 4 | 180.7 s | 1552 MiB |

Stage 11 also writes `tracks.parquet` (decision 0023). One run on the same day,
with temporary files on disk instead of tmpfs: free space 52.3 s and 3460 MiB,
terrain 187.5 s and 1533 MiB.

Stage 12 also writes `profiles.parquet` for terrain links (decision 0024). One
run on the same day, temporary files on disk: terrain 197.8 s and 1575 MiB. The
file holds 26 205 580 profile points (about 920 per step) in 1.41 GB, against
4.8 MB for `results.parquet` (ISSUE-013).

In the terrain case each of the 4 workers also held about 190 MiB (sampled
every 5 s). On a machine with many processors, allow for that per worker or
set `--jobs`.

## Before and after, shorter runs

`compute_run` alone, in one process, two links in the same direction. The old
code was not run on the 4-hour log.

| Case | Before | After |
| --- | --- | --- |
| Free space, 30 min at 100 Hz, 1 s step | 6.8 s | 3.3 s |
| Free space, 30 min at 100 Hz, default step | 15.9 s | 4.1 s |
| P.528 with P.526, 2 min, 1 s step | 7.2 s | 3.4 s |

The third row gains from the profile cache, because both links run the same
way. An uplink and downlink pair does not.

## Where the time goes

- **Free space, 4 hours, 1 s step (one process, under the profiler):** reading
  the log took about 19 s, resampling 3 s and the link terms 10.5 s. Only the
  last part is split between processes, so 4 processes took 25.4 s against
  27.9 s for one. More cores cannot remove the reading time.
- **Terrain:** before the changes, a step cost about 29 ms: P.528 16 ms and the
  profile 10 ms, most of it finding grid crossings one interval at a time. That
  loop is now vectorised and P.528's reference code is most of the cost. It
  splits well between processes.

## Known limits

- The default analysis step stores one row per fast sample, which sets the
  3 GB peak above. A coarser `analysis_step` avoids it.
- The log reader holds the whole CSV as text while parsing (about 1.5 GB here).
- Finding the default analysis step over terrain uses one process per link.

## Serving a run (Stage 12)

In-process calls of the run API, same laptop, single measurements on 2026-12-03.

| Request | Run | Time |
| --- | --- | --- |
| Open, checking every hash | free space, 1 440 001 steps per link | 1.4 s |
| Time series through the envelopes, first / later | same | 0.56 s / 0.02 s |
| Link budget at a time | same | 0.16 s |
| Open, checking every hash | terrain, 1.41 GB of profiles | 5.2 s |
| Path profile at a time, first / later | same | 0.32 s / 0.02 to 0.04 s |

The CZML request was not measured. It loads the whole run and holds the document
in memory, so it is the costly one for a run with millions of steps.
