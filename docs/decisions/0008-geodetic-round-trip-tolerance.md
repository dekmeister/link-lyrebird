# 0008: Geodetic-ECEF round-trip tolerance is 1e-8 m, not 1e-9 m

- Status: accepted (project owner, 2026-11-15)
- Date: 2026-11-15
- Stage: 2

## Context

PLAN.md Stage 2 asked for geodetic to ECEF to geodetic to round-trip within
1e-9 m for heights from -1 km to 100 km. CLAUDE.md says not to loosen a
tolerance to make a test pass but to find out why it fails. This is why.

At the Earth's radius, one unit in the last place (ulp) of a float64 ECEF
coordinate is 9.3e-10 m, and one ulp of a latitude near 90 degrees held in
radians is 1.4e-9 m on the ground. So 1e-9 m is about one ulp, and any
computation in float64 has to be exact to the last bit to meet it.

Measured over 2 million random points (uniform directions, heights from
-1 km to 100 km, with the poles and the antimeridian), against the same
formulas in 80-bit extended precision:

| Step | Largest error | 99.99th percentile |
| --- | --- | --- |
| Forward conversion alone (float64 vs exact) | 2.7e-9 m | 2.2e-9 m |
| Inverse of correctly rounded ECEF | 3.0e-9 m | 2.3e-9 m |
| Full round trip | 4.2e-9 m | 3.3e-9 m |

The inverse (Bowring's formula, iterated) converges after two iterations;
further iterations change nothing. The residual is float64 rounding in the
forward step as much as the inverse, so no inverse algorithm reaches 1e-9 m.
Extended precision is not portable: on Windows with MSVC, `long double` is
float64.

## Decision

The round-trip tolerance is 1e-8 m (about ten ulps). The dense round-trip
test prints the largest error it sees (4.2e-9 m on Linux). PLAN.md's Stage 2
exit criterion is updated to say 1e-8 m and to cite this decision.

1e-8 m is ten nanometres, about seven orders of magnitude below the shortest
wavelength in scope (7.5 cm at 4 GHz).

## Related finding

The same limit appears in the GeographicLib geodesic test: endpoints held in
float64 radians are uncertain by about 1.4e-9 m, so for lines a few metres
long the inverse azimuth cannot be checked to 1e-9 degree. The geodesic test
checks distances on all 10,000 lines and azimuths on the blocks where the
comparison is meaningful, and states the subset and the reasons in its
docstring.

## Owner review (2026-11-15)

Accepted: 1e-8 m. If a CI platform exceeds it, report the measurement to the
owner rather than loosening the tolerance.
