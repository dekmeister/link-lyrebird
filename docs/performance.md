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
