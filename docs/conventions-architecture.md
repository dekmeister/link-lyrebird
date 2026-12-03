# RF Link Modelling Tool: Conventions and Architecture

Nov 15, 2026 · @Dek

## 1. Purpose, scope and decisions

The tool computes time-varying RF link performance between antennas on moving and fixed platforms, driven by recorded vehicle logs, and replays the result on a 3D globe. It is an open-source alternative to the communications analysis part of STK, not to STK as a whole.

This document fixes the conventions and the architecture before any code is written. Status: accepted (project owner, 2026-11-15); changes go through a decision record.

### Decisions so far

| Topic | Decision |
| --- | --- |
| Licence | Apache-2.0 (decision 0005) |
| Deployment | Single user, one machine, offline by default |
| Target platform | Windows, delivered as a self-contained executable; Linux supported for development and CI |
| Core | Python library and CLI, usable without any GUI |
| Viewer | Local CesiumJS front end, display only |
| Online map services | Excluded from the default build; available only in a separate opt-in build |
| Scenario definition | Config files; editing in the 3D view is a stretch goal |
| Frequency range, v1 | VHF to S band (30 MHz to 4 GHz) |
| HF | Architected for, implementation deferred |
| Buildings | Obstruction and diffraction only; no reflections in v1 |
| Compute strategy | Precompute a run, then replay; nothing is computed while scrubbing |

### v1 scope

- Ingest vehicle logs (position and attitude) for several platforms onto one timeline
- Antenna position and orientation from a lever arm and mounting rotation per antenna
- Antenna gain from imported or parametric patterns, with polarisation mismatch
- Propagation from standard models, with terrain from a DEM and buildings as obstacles
- Full link budget per time step: received power, SNR and margin, with every term retained
- 3D replay with a scrubbing timeline over local terrain and GeoTIFF imagery
- Export of results and comparison against measured signal levels in the logs

### Non-goals for v1

- HF skywave and groundwave prediction
- Reflections, urban multipath and ray tracing
- Orbit propagation and satellite nodes
- Waveform, modem or network-level simulation
- Multi-user or networked operation

## 2. Design principles

Seven rules protect the rigour of the results. Every later section applies them.

1. **The core computes; the viewer displays.** No exported or reported number originates in the browser.
2. **Every quantity has a unit and a frame.** Both are visible in the name or the type, never implied.
3. **Models declare their validity.** A result outside a model's envelope is flagged, never silently returned.
4. **Standards first.** Models are implemented from the published Recommendation or wrap a reference implementation, and the version is recorded.
5. **Runs are reproducible.** The scenario file, the input data hashes and the software version fully determine the results, and each run records all three.
6. **Raw data is never altered.** Resampling, decimation and interpolation are explicit, recorded steps.
7. **Offline by default.** The core never makes a network call. The default build of the viewer cannot make one beyond the local machine; online map services exist only in a separate opt-in build.

## 3. Conventions: units, quantities and time

All internal values are SI in float64, and all logarithmic values name their reference. The one exception is power level, which is held in dBm to match common radio practice (decision 0004); linear power is in watts. Conversion happens only at the boundaries: config files, the viewer and exports.

### Units

| Quantity | Internal unit | Name suffix | At the boundaries |
| --- | --- | --- | --- |
| Length, height, range | metre | `_m` | m, km, ft, NM |
| Time | second | `_s` | ISO 8601 UTC |
| Frequency, bandwidth | hertz | `_hz` | kHz, MHz, GHz |
| Angle | radian | `_rad` | degree |
| Power level | dBm | `_dbm` | dBm or dBW |
| Power, linear (for summation) | watt | `_w` | W, mW |
| Gain | dBi | `_dbi` | dBi |
| Loss, ratio | dB | `_db` | dB |
| Temperature | kelvin | `_k` | K |
| Ground conductivity | siemens per metre | `_s_per_m` | S/m, mS/m |

- Config values carry an explicit unit string (`1.35 GHz`, `25 W`). A bare number is a load error.
- Losses are positive dB numbers. Gains are signed.
- Powers are summed in linear watts. dB values are never averaged directly; any aggregation states whether it is linear-mean, minimum or maximum.
- Dimensionless values (such as the k-factor) and values whose key names their unit (such as `time_percent`) are written as bare numbers. Unit symbols are case-sensitive (decision 0006).
- One exception to not averaging dB values: the bias, RMS error and standard deviation of a comparison with measured levels are formed over the per-step residuals (measured minus predicted) in dB. The step values being compared are still averaged in linear units, and the output says how each figure was formed (decision 0023).

### Time

- The internal timeline is continuous seconds from a scenario epoch, with no leap seconds. The epoch is stored as a UTC timestamp.
- Every log adapter declares its time base: UTC, GPS time, or boot-relative with a stated offset. GPS time leads UTC by a whole number of leap seconds (18 s at the time of writing), so confusing the two moves an aircraft by kilometres.
- Each log source may carry a declared clock offset. Cross-vehicle alignment is an explicit, recorded input.
- Signal propagation delay is ignored for geometry in v1. At 300 km range the delay is 1 ms, which is 0.1 m of travel at 100 m/s.
- A declared clock offset is added to the log's times: true time = log time + offset (decision 0010).
- Leap seconds come from a built-in IERS table that is valid until its expiry date. A UTC instant on or after the expiry is refused unless the scenario names a newer IERS `leap-seconds.list` or opts in to assuming that no leap second was added after the expiry; that assumption is recorded and every result that depends on it is flagged (decision 0010).

### Interpolation

- Position is interpolated linearly in ECEF between samples.
- Attitude is interpolated by quaternion SLERP. Euler angles are never interpolated.
- No extrapolation. A gap longer than a configurable limit marks every affected time step invalid, and invalid steps propagate to the results as missing, not as zeros.
- A time step that falls exactly on a sample takes that sample's value; a gap is the interval between two consecutive valid samples (decision 0010).
- The gap limit is a required scenario value with no default. A dropout longer than it gives null time steps for its duration; the run continues on the far side and replay passes through the null steps. Interpolating across short dropouts is a future option (decision 0010).

## 4. Conventions: frames, datums and attitude

All positions are computed in WGS 84 ECEF, all heights are ellipsoidal, and all attitudes are quaternions from body to local NED. Everything else is converted at ingestion.

### Frames

| Frame | Definition | Used for |
| --- | --- | --- |
| ECEF | WGS 84 Earth-centred, Earth-fixed Cartesian | All vector geometry: ranges and line-of-sight vectors |
| Geodetic | WGS 84 latitude, longitude, ellipsoidal height | Storage, config and export |
| Local NED | North, East, Down at the platform's current position | Attitude reference; azimuth and elevation |
| Body | x forward, y right, z down; origin at the log reference point | Lever arms and mounting rotations |
| Antenna | Origin at the phase centre; x reference direction, z antenna axis | Pattern lookup (section 5) |

- The body origin is whatever point the vehicle log reports (IMU, GNSS antenna or a datum point). Each platform declares which.
- Azimuth is clockwise from true north. Elevation is positive above the local horizontal.
- Range between antennas is the straight-line ECEF distance. Ground distance and path profiles follow the WGS 84 geodesic (Karney's algorithm through PROJ). Projected coordinates are never used to compute distances.

### Horizontal datum

- Any input CRS with an EPSG code is accepted and transformed through PROJ.
- WGS 84, ITRF2014 and GDA2020 are treated as equivalent. They differ by well under a metre, which is negligible for link geometry. This is a stated approximation.
- GDA94 and other older datums differ by more than a metre and must be transformed.
- A position or log that names no CRS is in WGS 84 (EPSG:4326) (decision 0007).
- A PROJ transformation is used only if PROJ states its accuracy as better than 1 m and it is neither a null operation nor time-dependent; a CRS with no such transformation to WGS 84, ITRF2014 or GDA2020 is rejected (decision 0007).
- GDA2020 is treated as WGS 84 because the two differ only by plate motion since GDA2020's 2020.0 reference epoch, about 0.4 m by 2026: inside the "well under a metre" above and small against link geometry. ETRS89, NAD83 and other datums whose transformation needs a coordinate epoch are rejected in v1; supporting them is a known gap (decision 0007, ISSUE-010).

### Vertical datum

- Internal heights are ellipsoidal (WGS 84). This also matches the viewer's native height reference.
- Every height input declares its vertical datum. There is no default.
- Orthometric heights are converted at ingestion using a named geoid grid:

```latex
h = H + N
```

- Here h is ellipsoidal height, H is orthometric height and N is the geoid undulation. Typical sources: SRTM uses EGM96, Copernicus DEM uses EGM2008, Australian survey data uses AHD with AUSGeoid2020.
- Propagation models that need height above mean sea level receive H, recovered with the same grid.
- `WGS84_ellipsoid` declares a height above the WGS 84 ellipsoid, and `ellipsoidal` a height above the ellipsoid of the declared CRS. Any other name is an orthometric datum, and the scenario names its geoid grid in `environment.geoid_grids` (decision 0007).

### Attitude

- Storage is a unit quaternion in Hamilton convention, component order (x, y, z, w) to match SciPy. It rotates a vector from body axes into local NED axes.
- Euler angles appear only at the boundaries: yaw, pitch, roll in the aerospace 3-2-1 intrinsic sequence. Heading is positive clockwise from true north, pitch positive nose up, roll positive right wing down.
- Heading is true, not magnetic. Adapters convert magnetic heading with a declared declination.
- Track is not heading. If a log has no attitude, deriving heading from track is allowed only as an explicit, flagged approximation.
- Local NED is rebuilt at each time step from the platform's current position.

### Antenna position and look direction

The antenna phase centre in ECEF, from the log reference point and the lever arm:

```latex
\mathbf{r}_{ant}^{ecef} = \mathbf{r}_{ref}^{ecef} + R_{ned \to ecef}\, R_{body \to ned}\, \mathbf{l}^{body}
```

The unit vector toward the other antenna, expressed in this antenna's frame for the pattern lookup:

```latex
\hat{\mathbf{u}}^{ant} = R_{body \to ant}\, R_{ned \to body}\, R_{ecef \to ned}\, \frac{\mathbf{r}_{other}^{ecef} - \mathbf{r}_{ant}^{ecef}}{\lVert \mathbf{r}_{other}^{ecef} - \mathbf{r}_{ant}^{ecef} \rVert}
```

Fixed sites and ground vehicles use the same chain with a static or logged attitude.

## 5. Conventions: antennas, patterns and polarisation

Every antenna is a phase-centre position, a mounting rotation, a gain pattern on a sphere and a nominal polarisation. All pattern formats are converted to one internal grid at import.

### Antenna frame and angles

- The antenna frame is right-handed. The x axis is the reference direction (boresight for a directional antenna). The z axis is the antenna's own axis (the axis of symmetry for a monopole or dipole).
- Pattern angles are standard spherical coordinates: theta is the polar angle from +z (0 to 180 degrees), phi is measured from +x toward +y (0 to 360 degrees).
- The mounting rotation (body to antenna) handles installation. A belly-mounted blade is the same pattern rotated 180 degrees in roll, not a different pattern.
- Import adapters map each file format's native angle definitions onto theta and phi. Each adapter has a test with a known asymmetric pattern.
- At zero mounting the antenna frame has x forward, y left and z up (body -z). The mounting rotation is given as yaw, pitch and roll in body axes, in the same 3-2-1 sense as an attitude, followed by a 180 degree turn about the rotated x axis, so a belly-mounted antenna has mounting roll 180 degrees (decision 0009).
- These match established practice: theta and phi are the spherical coordinates of IEEE Std 149, the body frame is the aerospace body axes, and attitude is referred to local NED (decision 0009).

### Gain

- Patterns store absolute gain in dBi on a regular theta-phi grid.
- Each pattern declares whether it is directivity, gain or realised gain, so efficiency and mismatch losses are counted once.
- Lookup is bilinear interpolation of dB values over theta and phi. A grid coarser than a set limit raises a warning.
- Patterns are tagged with frequency. Using a pattern outside a declared band around its frequency raises a warning.
- Each pattern records its provenance: datasheet, measured in isolation, or measured or simulated as installed. Free-space patterns on an airframe can be wrong by many dB, so results show which kind was used.
- A grid step over 5 degrees is coarse; a pattern's values at each pole may differ across phi by at most 0.01 dB; grid values are finite, and a parametric pattern carries the provenance `parametric` (decision 0012).

### Pattern sources

| Source | Notes |
| --- | --- |
| Full 3D grid (CSV, NSMA, simulation exports) | Preferred; used as supplied |
| Two principal cuts (MSI/Planet and similar) | Reconstructed to 3D by a named method; flagged as an approximation, least accurate away from the principal planes |
| Parametric | Isotropic, ideal dipole, ITU-R F.1336 (omni and sector), ITU-R F.699 (dish) |

- Pattern files are read in link-lyrebird's own CSV layouts, `grid-3d` and `two-cut`, which state every angle convention; adapters for vendor formats follow when their specifications and sample files are available. Two cuts are reconstructed by the method `lyrebird-two-cut-blend-1`, pending the owner's choice of method (decision 0012). An HFSS `.ffd` reader exists (decision 0020); it is not yet a pattern source.

### Polarisation

- v1 models nominal polarisation only: linear with a reference direction in the antenna frame, or right- or left-hand circular (IEEE handedness, defined looking along the direction of propagation).
- At each time step both polarisation vectors are rotated through the attitude chain and projected onto the plane perpendicular to the line of sight. The mismatch loss is:

```latex
L_{pol} = -10 \log_{10} \left| \hat{\mathbf{e}}_{tx} \cdot \hat{\mathbf{e}}_{rx}^{*} \right|^{2}
```

- The loss is capped at a configurable cross-polar discrimination per antenna (default 20 dB), because real antennas are never perfectly polarised and an uncapped model predicts unrealistic nulls.
- Full complex patterns (separate theta and phi field components with phase) are a later extension. The pattern data structure reserves space for them.
- Each polarisation vector is the antenna's transmit field toward the other antenna, so e\_rx\* above is the receiver's transmit-mode vector; a linear reference axis along the line of sight leaves the loss undefined (null). A link's cap is the smaller of its two antennas' cross-polar limits (decision 0012).

## 6. Conventions: link budget

A link is one direction, from one transmit antenna to one receive antenna. Every term below is stored for every time step, so any result can be audited back to its inputs. A two-way link is two links.

### Received power

```latex
P_r = P_t - L_{tx} + G_t(\theta_t, \phi_t) - L_b - L_{pol} + G_r(\theta_r, \phi_r) - L_{rx}
```

| Term | Meaning | Unit |
| --- | --- | --- |
| P\_t | Transmitter output power | dBm |
| L\_tx, L\_rx | Feeder and connector losses on each side | dB |
| G\_t, G\_r | Antenna gains toward the other antenna, from the pattern lookup | dBi |
| L\_b | Basic transmission loss between isotropic antennas, as defined in ITU-R P.341 | dB |
| L\_pol | Polarisation mismatch loss | dB |
| P\_r | Power at the receiver input | dBm |

- L\_b is the sum of the terms the selected propagation models return: free-space loss plus diffraction, atmospheric and any other components. The components are stored separately.
- EIRP toward the receiver is P\_t - L\_tx + G\_t.
- P\_r at the receiver input is the value compared against measured RSSI from logs.

### Noise, SNR and margin

Noise is referred to the receive antenna terminals, so the feeder loss is not counted twice:

```latex
T_{sys} = T_a + T_{phys}\,(l_{rx} - 1) + l_{rx}\, T_0\,(f - 1)
```

```latex
N = 10 \log_{10}\!\left(\frac{k\, T_{sys}\, B}{1\ \text{mW}}\right), \qquad SNR = (P_r + L_{rx}) - N, \qquad M = SNR - SNR_{req}
```

- Lower-case l\_rx and f are the linear feeder loss and receiver noise factor. T\_0 is 290 K, T\_phys is the feeder's physical temperature, B is the receiver noise bandwidth. N is in dBm, so the reference power is 1 mW.
- T\_a is the antenna noise temperature. External noise from ITU-R P.372 is the intended source, because man-made and galactic noise often dominate receiver noise at VHF and below.
- A simpler mode is also supported: margin as P\_r minus a declared receiver sensitivity.
- T\_a, and T\_phys when the feeder has loss, have no default: a receiver in SNR mode declares them (decision 0013).

### Statistical results

- Several models return loss for a time percentage. The percentage and its meaning, as the model defines it, are recorded with the result.
- A run uses one stated percentage per link (median by default). Sweeping percentages to build availability figures is a later feature.

### Interference and Doppler

- Unwanted signals at a receiver are each computed as a link, then summed in linear watts before forming C/I or C/(N+I). This is deferred beyond v1, but the data model allows it.
- Doppler shift is defined as positive when the antennas are closing:

```latex
f_d = -\frac{\dot{r}}{c}\, f
```

## 7. Conventions: terrain, buildings and imagery

Terrain and buildings feed the computation through path profiles. Imagery is for display only and never feeds a calculation.

### Elevation data

- DEMs are read through GDAL, with GeoTIFF as the reference format.
- Each DEM declares its horizontal CRS, its vertical datum and whether it is a surface model (DSM, including canopy and roofs) or a bare-earth terrain model (DTM). SRTM and Copernicus DEM are surface models.
- Heights are sampled by bilinear interpolation.
- A path that crosses nodata or leaves DEM coverage is an error for that time step. Missing terrain is never treated as zero height.

### Path profiles

- A profile is sampled along the WGS 84 geodesic between the two antennas' ground points, at a spacing no coarser than the DEM's native resolution.
- Each profile point stores distance, ellipsoidal height and geoid undulation, so a model can be given either height reference.
- Models that handle Earth curvature and refraction internally (P.528, ITM, P.452) receive the raw profile. Curvature is never applied twice.

### Line of sight and Fresnel clearance

- The tool's own line-of-sight test uses an effective Earth radius of k times the true radius. The default k is 4/3 and is configurable per scenario.
- The true radius is the WGS 84 mean radius R1 = (2a + b) / 3 = 6 371 008.8 m, so the default effective radius is 8 494.7 km. Line of sight, Fresnel clearance and diffraction all use k R1 (decision 0019).
- Clearance is reported as a fraction of the first Fresnel zone radius at the worst obstacle:

```latex
F_1 = \sqrt{\frac{\lambda\, d_1 d_2}{d_1 + d_2}}
```

- d\_1 and d\_2 are the distances from the obstacle to each antenna. Clearance below 0.6 F\_1 is reported as obstructed for diffraction purposes.

### Buildings

- Buildings are extruded footprints: a polygon plus a height above ground, or an absolute top height with a declared datum. Sources are GeoPackage or GeoJSON.
- Buildings are added to the path profile as opaque obstacles. Loss is computed by the diffraction methods of ITU-R P.526.
- v1 models no reflection from buildings and no penetration through them.
- If the DEM is a surface model, buildings may already be in it. The scenario states whether building heights replace or add to the DEM inside each footprint.
- The scenario names the attribute holding each building's height (metres). `add` puts the building on the DEM. `replace` with heights above ground takes the ground from the profile points just outside the footprint, so a building already in a surface model is not counted twice; absolute tops replace the DEM, and `add` with absolute tops is a load error. The profile's two end points, the ground under the antennas, are never raised (decision 0019).

### Imagery

- Ground imagery is supplied as GeoTIFF and pre-tiled for the viewer (section 12).
- Clutter and land-cover losses (ITU-R P.2108) are deferred.

## 8. Architecture overview

The system is a headless Python core that turns inputs into a stored run, plus a local viewer that only reads stored runs. The results store is the single interface between the two.

![Architecture: a headless core writes a run; the viewer only reads it. Inputs (scenario file, vehicle logs, antenna patterns, DEM and buildings) enter the Python core (ingest, timeline, geometry, antenna, propagation, link budget), which writes the run folder. Exports and the local server read the run folder; the CesiumJS viewer reads from the local server, and terrain and image tiles come from a one-off offline tile conversion.](architecture.png)

Inputs enter the core at the top and are processed in the order shown. Everything downstream, including the viewer, reads the run folder.

| Component | Responsibility | Depends on |
| --- | --- | --- |
| `ingest` | Log adapters, pattern importers, DEM and building readers; converts everything to the internal conventions | GDAL, PROJ |
| `timeline` | Common time base, resampling, gap handling, decimation | `ingest` |
| `geometry` | Frames, rotations, antenna positions, look angles, path profiles, line of sight | `timeline` |
| `antenna` | Pattern storage and lookup, polarisation mismatch | `geometry` |
| `propagation` | Model plugin interface, validity checks, wrapped reference implementations | `geometry` |
| `linkbudget` | Combines all terms into received power, SNR and margin | `antenna`, `propagation` |
| `results` | Run storage, manifest, export formats | `linkbudget` |
| `cli` | Runs a scenario end to end; validation and export commands | all core packages |
| `server` | Serves a stored run, tiles and the viewer on localhost only | `results` |
| `viewer` | 3D replay, timeline, plots and tables in the browser | `server` |
| `tiles` | One-off conversion of DEM and imagery into viewer tiles | GDAL |

- Dependencies point one way. The core packages never import the server or the viewer.
- The CLI and the server are thin. Anything they can do, the library can do from a script or a notebook.

## 9. Core data model and scenario files

A scenario is one human-readable, version-controlled file that references data files by path. It is the complete definition of an analysis.

| Entity | Holds | Notes |
| --- | --- | --- |
| Scenario | Name, epoch, analysis time step, references to everything below | One YAML file with a schema version |
| Environment | DEM, buildings, geoid grid, k-factor, imagery | Imagery is display only |
| Platform | Identifier, trajectory source or fixed position, body reference point | Aircraft, ground vehicle or fixed site |
| Trajectory | Time, position and attitude samples in internal conventions | Produced by a log adapter; raw log untouched |
| Antenna | Lever arm, mounting rotation, pattern, polarisation, cross-polar limit | Belongs to one platform |
| Radio | Transmit power, feeder losses, noise figure, bandwidth, required SNR or sensitivity | Attached to an antenna |
| Link | Transmit antenna, receive antenna, frequency, propagation model selection | One direction |
| Run | Results per link per time step, plus the manifest | Immutable once written |

### Example scenario

```yaml
schema_version: 1
scenario:
  name: example-flight
  epoch_utc: 2026-01-01T00:00:00Z
  gap_limit: 2 s
  analysis_step: 1 s

environment:
  dem: {path: data/dem.tif, vertical_datum: EGM2008, kind: DSM}
  buildings: {path: data/buildings.gpkg, height_attribute: height_m, height: above_ground, dem_rule: replace}
  geoid_grids: {AHD: geoid/AUSGeoid2020_20180201.gtx, EGM2008: geoid/us_nga_egm08_25.tif}
  k_factor: 1.3333

platforms:
  - id: uav1
    trajectory:
      adapter: csv_generic
      path: logs/uav1.csv
      time_base: GPS
      height_datum: WGS84_ellipsoid
      reference_point: imu
    antennas:
      - id: c2_belly
        lever_arm_body: [0.42 m, 0.00 m, 0.18 m]
        mounting_ypr: [0 deg, 0 deg, 180 deg]
        pattern: patterns/blade.csv
        polarisation: linear_z
        radio: {noise_figure: 4 dB, feeder_loss: 1.5 dB, bandwidth: 500 kHz, required_snr: 9 dB,
                antenna_temperature: 290 K, feeder_temperature: 290 K}

  - id: gcs
    position: {lat: -30.0 deg, lon: 140.0 deg, height: 215 m, height_datum: AHD}
    attitude_ypr: [0 deg, 0 deg, 0 deg]
    antennas:
      - id: mast
        lever_arm_body: [0 m, 0 m, -12 m]
        mounting_ypr: [0 deg, 0 deg, 0 deg]
        pattern: {parametric: itu_f1336_omni, peak_gain: 6 dBi}
        polarisation: linear_z
        radio: {tx_power: 10 W, feeder_loss: 2 dB}

links:
  - id: c2_uplink
    tx: gcs/mast
    rx: uav1/c2_belly
    frequency: 1.35 GHz
    propagation:
      primary: {model: itu_p528, time_percent: 50, polarisation: vertical, msl_datum: EGM2008}
      additional:
        - {model: itu_p526_obstacles, polarisation: vertical, msl_datum: EGM2008,
           ground_permittivity: 15, ground_conductivity: 5 mS/m}
```

- The file is validated against a schema before any computation. Unknown keys are errors.
- Paths are relative to the scenario file, so a scenario folder can be moved or archived whole.
- Paths use `/` as the separator on every platform; a backslash is a load error (decision 0006).
- Scenario files use a strict subset of YAML: duplicate keys are errors, and only null, true and false, decimal numbers and strings are recognised, so timestamps, yes and no, and octal values stay text for the schema to check (decision 0006).
- Timestamps are ISO 8601 in UTC and end in `Z` or `+00:00` (decision 0006).
- A default applies only where this document states one, such as the k-factor (section 7) and the cross-polar limit (section 5) (decision 0006).
- The scenario block gives the gap limit (required), and may give the fast step, the analysis step and the leap-second options; their defaults are in decisions 0010, 0011 and 0013.
- A link may have a `measured` block naming a log of recorded signal levels: its path, time base, optional clock offset, time column, and one value column that is received power (dBm or dBW) or SNR (dB). An uncalibrated column is refused (decision 0023).

## 10. Propagation model interface

Every propagation model is a plugin that declares what it needs, where it is valid and which standard and version it implements. The core checks each call against that declaration.

### Interface

```python
class PropagationModel(Protocol):
    id: str  # "itu_p528"
    standard: str  # "ITU-R P.528-5"
    implementation: str  # "NTIA reference, v5.1.0, wrapped"
    envelope: Envelope  # valid ranges: frequency, heights, distance, time %
    needs_profile: bool  # terrain profile required
    handles_curvature: bool  # model applies Earth curvature itself
    kind: Literal["primary", "additive"]

    def evaluate(self, path: PathInputs) -> ModelResult: ...


@dataclass
class ModelResult:
    loss_db: float
    components_db: dict[str, float]  # free space, diffraction, absorption ...
    mode: str | None  # line of sight, diffraction, troposcatter
    flags: set[Flag]  # OUT_OF_ENVELOPE and model warnings
```

### Envelope policy

- Inside the envelope: the result is used as returned.
- Outside the envelope: the result is computed if the model allows it, and flagged with the parameter that was out of range. The flag travels to the results, the exports and the viewer.
- Strict mode turns any out-of-envelope call into an error. Strict mode is the default for automated test runs.

### Model selection and composition

- Each link names its models in the scenario. v1 has no automatic model selection.
- A link has one primary model, which gives the basic transmission loss, and optional additive models.
- Each additive model lists the primary models it may be combined with. This prevents double counting, such as adding terrain diffraction to a model that already includes it.

### Initial models

| Model | Role | Frequency range | Terrain | Source |
| --- | --- | --- | --- | --- |
| ITU-R P.525 free space | Primary, baseline | All | No | Implemented from the Recommendation |
| ITU-R P.528-5 | Primary, air-ground and air-air | 100 MHz to 30 GHz | No (smooth Earth) | [NTIA reference implementation](https://github.com/NTIA/p528), wrapped |
| ITM (Longley-Rice) | Primary, terrain paths near the surface | 20 MHz to 20 GHz | Yes | [NTIA reference implementation](https://github.com/NTIA/itm), release v1.4, wrapped (decision 0021) |
| ITU-R P.526-16 | Additive, terrain and building diffraction (section 4.5, general path) | 30 MHz upward (section 4); the text states no upper limit (decision 0019) | Yes | Implemented from the Recommendation |
| Two-ray ground reflection | Additive to P.525 only, flat terrain or water; evaluated at the fast rate | All | No (a flat reflecting surface at a stated height) | Implemented from first principles; reflection coefficient from ITU-R P.528-5 Annex 2 section 9 (decision 0021) |
| ITU-R P.676 gases | Additive, small below S band | To be confirmed | No | Implemented from the Recommendation |

- Frequency ranges for P.528 and ITM are as stated by NTIA. Height, distance and time-percentage limits for every model are to be taken from the in-force text of each Recommendation when the plugin is written.
- Deferred: ITU-R P.452, P.2108 clutter, P.533 HF skywave and P.368 groundwave. ITU-R P.1812 is excluded for airborne terminals because its scope does not cover air-ground paths.
- Known gap: no standard model covers an airborne terminal over specific terrain. v1 addresses it with a composite method, flagged on every result that uses it (decisions 0017, 0019): P.528 as the primary model, given the antennas' heights above the smooth surface that P.526-16 eqs 58 to 64 fit to the profile, plus P.526 section 4.5 as an additive model that contributes only the terrain's excess over that surface, `A_terrain = max(L_526(actual profile) − L_526(fitted surface), 0)`, so the Earth's curvature that P.528 already contains is not counted twice. No excess is added while P.528 is in troposcatter mode; an obstructed step is then flagged. The additive model is allowed with P.528 only, and a clear path adds 0 dB. The choice of heights was measured against alternatives and stays open to review (docs/composite-height-study.md, ISSUE-012).
- ITM runs the NTIA v1.4 reference code, unmodified, through ctypes, in point-to-point mode with time, location and situation variability. It is given each antenna's height above the profile at its end, and the raw profile, equally spaced at the DEM's native spacing, in heights above mean sea level of the selection's `msl_datum`. Every other ITM selection key has a default taken from a cited NTIA or ITU-R source, and the manifest records each default used and its source (decision 0021).
- Two-ray adds the ground-reflected ray to free space: A = −20 log10 |1 + ρ R_g e^{j(φ_g + 2π Δr/λ)}|, with R_g and φ_g from P.528-5 eqs 67 to 77, Δr the path difference and ρ = (r_0/r_12)(g_r/g_d) the ray length factor times the ratio of the antennas' field gains along the two rays; a signed loss that is negative where the rays add. The geometry is flat Earth over a reflecting surface at a stated height above mean sea level; each antenna's gain toward the reflection point comes from its pattern, and a sample where the Earth's curvature changes the path difference by more than the stated phase bound is flagged (decision 0021).
- P.528 runs the NTIA v5.1 reference code, vendored with one correction, through ctypes. Its selection names `polarisation` and an `msl_datum` with a geoid grid, the time percentage defaults to the median, and its envelope is that of the P.528-5 text (decision 0014).
- With the P.526 additive model, P.528's heights are above the profile's fitted surface rather than above mean sea level (decision 0019, amending decision 0014). The P.526 selection names `polarisation`, `msl_datum`, `ground_permittivity` and `ground_conductivity` (the ground constants of P.526-16 eqs 11a and 12a), with no defaults.

## 11. Computation pipeline, decimation and performance

A run is computed once, in full, before replay. The pipeline works at two rates so that hours of high-rate logs stay tractable without hiding fast attitude effects.

### Why two rates

- A 4-hour log has 14,400 steps at 1 Hz and 1,440,000 steps at 100 Hz, per link.
- Geometry and pattern lookup are vectorised array operations and are cheap even at 100 Hz.
- Terrain-profile models are expensive. If one call takes 5 ms (an assumption to be measured), a link costs about 72 s at 1 Hz and about 2 hours at 100 Hz.
- Antenna gain can change quickly as a vehicle rolls or pitches. Path loss changes slowly, because it depends on position.

### Pipeline

1. **Ingest.** Adapters convert each log to a trajectory in internal conventions. The raw file is hashed and left untouched.
2. **Fast timeline.** Trajectories are resampled to a common fast rate, set by the scenario and capped by the slowest useful log rate. By default the fast step equals the slowest log's median sample interval (decision 0010).
3. **Fast geometry.** Antenna positions, look angles, antenna gains and polarisation loss are computed at the fast rate. So is free-space loss, which is cheap and changes quickly at short range (decision 0011).
4. **Analysis timeline.** A coarser analysis step is defined. The scenario may set it; otherwise it is the largest step that keeps the error in the slow terms within 0.5 dB, and never finer than the fast step (decision 0011).
5. **Slow terms.** Path profiles and propagation models run once per analysis step, at the step's centre. A model's result enters every fast sample of the step as its excess over the free-space loss at the step's centre (decision 0011).
6. **Aggregation.** Fast terms are reduced onto the analysis step as minimum, linear mean and maximum. The link budget is summed at each fast sample first, so the worst and best are received powers that actually occurred and the mean is taken in linear watts; this gives a worst, mean and best margin per step, whose stored terms are those of the sample where each occurred (decision 0011).
7. **Store.** Results, flags and the manifest are written as one immutable run.

- Decimation by simply dropping samples is not used, because it aliases roll and pitch oscillations into the gain.
- The fast-rate series can optionally be stored for selected links and time windows when detail is needed.
- Analysis step k aggregates the fast samples in the half-open window [T_k - step/2, T_k + step/2); a step whose window is empty or holds a missing sample has no aggregate (decision 0010).
- Default analysis step: Δt ≤ 2ε / |dL/dt| over every slow term, with ε = 0.5 dB. With free space only there is no slow term, and the default equals the fast step. With terrain, the limit comes from the ray moving past an obstacle by a fraction of the first Fresnel radius; Stage 8 implements it with a convergence test. The step used and its inputs are recorded in the manifest (decision 0011).
- The terrain limit is Δt ≤ 2ε F\_1 / (√2 k ḣ), with k = k\_ν (1 + (10 + 0.02 d) / 6), k\_ν = 20 / ln 10 dB per unit ν from P.526-16 eq. 30 and the factor from eq. 57 (d in km), evaluated at probe instants where the worst obstacle is within 0.6 F\_1, and rounded down to whole fast steps; with no such instant the default is the fast step. A slow model without terrain still needs `analysis_step` (decision 0019).

### Performance measures

- DEM access uses windowed reads with an in-memory tile cache.
- Links and time chunks are independent, so they run in parallel across processes. The chunks do not depend on the number of processes, so serial and parallel runs give byte-identical results (decision 0022).
- Profiles are cached by their exact end points, never by rounded ones, so a cached profile is the one that would have been computed (decision 0022).
- Later option: adaptive refinement of the analysis step where margin is near threshold or changing quickly.

### Replay data

- The viewer never triggers computation. Scrubbing reads stored values only.
- Timeline plots over hours use pre-computed minimum and maximum envelopes at several zoom levels, so the browser never loads millions of points.

## 12. Offline viewer

The viewer is a CesiumJS page served from the local machine. It reads a stored run and draws it; it holds no analysis logic.

### Serving

- A small Python server binds to 127.0.0.1 only and serves the viewer bundle, the run data and the map tiles.
- CesiumJS and all other front-end assets are vendored in the repository build. Nothing is loaded from a CDN.
- In the default build, Cesium's online services (Cesium ion terrain, default imagery, geocoder) are compiled out, not just switched off. A test asserts that the page makes no request to any other host.
- The server refuses a request whose `Host` header does not name it, answers only GET and HEAD apart from its settings route, and serves files only from the viewer bundle and the tile folder (decision 0024).
- The one route that writes is `PUT /api/settings`. It accepts a JSON object from the server's own pages only, with a fixed list of keys, and stores it in a file of the user's. The default build has no key for a token (decision 0025).
- The API returns stored values in stored units, found by column name, and never interpolates. A missing value is null and an infinity is text. A response to a time names the step it used and that step's time (decision 0024).

### Terrain and imagery

- A one-off `tiles` command converts the scenario's DEM into Cesium terrain tiles and its GeoTIFF imagery into image tiles on disk.
- The viewer's terrain mesh is simplified for drawing and will differ slightly from the analysis DEM. The viewer shows results; it does not measure them.
- Cesium heights are WGS 84 ellipsoidal, which matches the internal convention, so no datum shift happens in the browser.
- Terrain tiles are quantized-mesh-1.0 in EPSG:4326, written by the tool itself with no added dependency; image tiles are PNG on the same grid (decision 0024).
- Where the DEM has no height, a display tile is drawn on the bare WGS 84 ellipsoid, and coverage tiles mark those places, which the viewer must show as having no terrain. This exception to section 2's rule on missing data is for display tiles only (decision 0024).

### Time-dynamic display

- The core writes CZML for platform paths, orientations and link lines. Link lines are coloured by margin and marked where flagged.
- The margin state of a link is failed below 0 dB, marginal from 0 dB to the link's `marginal_margin` key (default 3 dB) and good at or above it. It is for display and changes no result (decision 0025).
- The link budget panel shows losses as negative contributions, so that the column adds up to the received power. The core makes these signed values; everything stored or exported keeps positive losses (decision 0025).
- Cesium's clock and timeline provide play, pause, speed control and scrubbing in both directions.
- Cesium interpolates positions between samples for smooth motion. That interpolation is cosmetic. Displayed numbers come from the stored run at the nearest analysis step and are never interpolated by the viewer.

### Panels

| Panel | Shows |
| --- | --- |
| Globe | Platforms, antenna boresights, link lines, buildings, terrain and imagery |
| Timeline plot | Margin or received power per link against time, synced to the clock, with measured values overlaid when available |
| Link budget | Every term of the selected link at the current time, with model flags |
| Path profile | Terrain and buildings along the path, the ray and the first Fresnel zone |
| Antenna view | The pattern on the platform and the current look direction |

### Risks

- WebGL is required. Locked-down machines with restricted GPU drivers or old browsers may not run it; test on a target machine early.
- Stretch goal: editing buildings and antennas in the 3D view. The viewer would write changes back to the scenario file through the server, then request a new run.

### Online map services (opt-in build)

- A build option produces a second viewer bundle that can use Cesium's online terrain and imagery. The option is off unless set explicitly, and release artefacts are named so the two builds cannot be confused.
- The default bundle contains no online endpoints and no access token. It cannot be switched online by a setting, a config file or a URL parameter.
- In the online build the services stay off until the user supplies their own Cesium ion token in local settings. No token is ever shipped.
- Online services affect display only. The core, the analysis DEM and every computed number are identical in both builds.
- When online terrain or imagery is active, the viewer shows a persistent indicator, because the displayed terrain is then not the terrain the analysis used.
- The online build's content security policy allows only the listed Cesium hosts. A test asserts that no other host is contacted.
- The first version of the online build offers online terrain only, not imagery (decision 0025).
- The build option is `LYREBIRD_ONLINE_SERVICES`, and only the value `on` selects the online bundle; unset, empty or any other value gives the default (decision 0024).

### Windows executable

- The release artefact for Windows is a self-contained folder with `lyrebird.exe`: the Python runtime, the core, native libraries (GDAL, PROJ, propagation libraries), the server and the viewer bundle. Nothing needs installing and no administrator rights are needed.
- A one-folder bundle is preferred to a single-file executable, which unpacks to a temporary directory on every start and is more often blocked by security tooling.
- The executable provides the same CLI as the Python package. With no arguments it starts the local server and opens the viewer.
- The viewer opens in an embedded window using the system WebView2 runtime, with an option to use the default browser instead. Target machines without WebView2 need the browser option or a bundled fixed-version runtime.
- The freezing tool is a build-time tool, not a core dependency. Its licence must still permit distributing the bundle under Apache-2.0, and is checked in the licence inventory. The chosen tool is PyInstaller in one-folder mode, whose bootloader exception permits this (decision 0001).
- GDAL and PROJ data files and native DLLs are the main packaging risk, so an executable is built and smoke-tested in CI from the first stage onward.

## 13. Results storage and export

A run is a folder holding columnar result files and a manifest. Every export is generated from that folder, so exports and the viewer always agree.

### Run folder

- Results are stored as Parquet: one row per link per analysis step, one column per link budget term, plus flags.
- Column names carry units (`rx_power_dbm`, `range_m`, `margin_min_db`).
- Missing values are nulls, never zeros or sentinel numbers.
- The manifest is a JSON file holding the scenario file as run, a SHA-256 hash of every input file, the software version, each model's standard and implementation version, and the run time.
- A run is immutable. Changing anything produces a new run.
- The run folder holds `results.parquet` and `manifest.json`. The worst and best rows store the terms of the sample where each occurred, in columns named `_at_min` and `_at_max`. A row's flags are a list of names that the manifest explains, and the run identifier is derived from the hashes of the inputs and the software versions (decision 0013).
- The run folder also holds `envelopes.parquet`: for each link, bins of 16, 64, 256 and so on consecutive steps with the smallest and largest value of each plotted series, the number of missing steps and the flags. Its hash is in the manifest (decision 0022).
- The run folder also holds `tracks.parquet`: each moving platform's WGS 84 position (ellipsoidal height) and body-to-NED quaternion at every step centre, with nulls where the log has a gap. The quaternion components and the diffraction parameter `bullington_nu` are the only float columns with no unit suffix. Fixed platforms, lever arms, mountings and the leap-second entries used are in the manifest (decision 0023).
- If a link declares measured data, the run folder also holds `measured.parquet`: the number of measured samples in each step's window and their smallest, linear-mean and largest value. A step with none is null; measured values are never interpolated (decision 0023).
- If a link's model uses terrain, the run folder also holds `profiles.parquet`: the full profile the model was given at each step, with the Earth's bulge, the direct ray and the first Fresnel radius at every point, and nulls where the DEM has no height (decision 0024).
- For display only, the run folder also holds `patterns.parquet`, the gain of each antenna on a link at every 2 degrees of theta and phi, and, if the terrain has buildings, `buildings.parquet`, their footprints with a base and a top height (decision 0025). The envelopes also cover the budget terms and the measured values.
- With P.526, the results hold the distance and the diffraction parameter of the Bullington point (decision 0025).

### Exports

| Export | Format | Purpose |
| --- | --- | --- |
| Time series | CSV, Parquet | Analysis in Python, MATLAB or a spreadsheet |
| Track with link attributes | GeoPackage | Mapping in QGIS |
| 3D replay | CZML, KML | Viewing in other tools |
| Link budget at a selected time | CSV, PDF | Reports and review |
| Outage intervals | CSV | Start, end and duration of every period below threshold |
| Plots | PNG, SVG | Documents |
| Measured comparison | CSV, JSON | Per-step residuals and their statistics |

- Every export embeds or accompanies the run identifier, so a figure in a report can be traced to its manifest.
- An export reads only the run folder, never overwrites a file and gives the same bytes when repeated (decision 0023).
- The GeoPackage has one point per link per step per moving platform, at the platform's reference point, in EPSG:4979 with every results column as an attribute (decision 0023).
- CZML holds positions, orientations, antenna positions, boresights and link lines coloured by margin state, and no margin numbers, because clients interpolate sampled numbers. Its orientation turns Cesium's model axes (x forward, z up) to Earth-fixed axes (decision 0023).
- KML altitudes are heights above the EGM96 geoid (OGC KML 2.3 section 6.2), so the KML export requires an EGM96 grid and applies H = h - N (decision 0023).
- The link budget at a time is that of the nearest stored step, and the output states the step and its time (decision 0023).
- An outage is a run of steps whose margin is strictly below the threshold, from the start of the first step's window to the end of the last one's. Crossings are not interpolated, and missing steps form `no_data` intervals that are never counted as outage (decision 0023).
- A comparison's residual is measured minus predicted, from step means over the same window; steps left out are counted by reason (decision 0023).

## 14. Verification approach

Each layer is verified against an independent reference with a stated tolerance, and the references are kept in the repository as automated tests.

| Layer | Method | Reference |
| --- | --- | --- |
| Geodesy and frames | Round-trip conversions; geodesic distances and azimuths against published test sets | PROJ and GeographicLib test data |
| Rotations and attitude | Known aerospace cases; property tests (orthonormality, inverse, composition) | Hand-worked cases, SciPy |
| Lever arm and look angles | Synthetic scenarios with answers known by construction | Hand calculation |
| Pattern import and lookup | Analytic dipole sampled to a grid, then compared with the formula; asymmetric test pattern per file format | Closed-form patterns |
| Polarisation | Canonical cases: co-polar, cross-polar, 45 degrees, circular to linear (3 dB) | Closed-form results |
| Propagation plugins | Each plugin against the validation examples for its standard | [ITU-R P.528 data files](https://www.itu.int/rec/R-REC-P.528/en), NTIA test vectors, worked examples in the Recommendations |
| Link budget | Complete hand-worked budgets | Independent spreadsheet |
| End to end, tool against tool | One reference scenario compared with STK, if a licence is available | STK reports |
| End to end, tool against reality | Predicted received power against RSSI recorded in flight logs | Measured data |
| Regression | Stored runs re-computed on every change and compared | Golden files |

- Each test states its tolerance. A wrapped reference implementation should match its own test vectors to within rounding (0.1 dB as a starting figure).
- Comparison with measurement validates the whole chain but cannot isolate a single error, so it supplements the layer tests and does not replace them.
- The verification status of each model (verified against which data, on which date) is published with the tool.

## 15. Licensing and dependencies

The project is licensed Apache-2.0 (decision 0005), with only permissively licensed dependencies in the core. The licences below are from memory unless a source is linked, and must be confirmed in a dependency audit when versions are pinned.

| Dependency | Role | Licence (to confirm) | Position |
| --- | --- | --- | --- |
| NumPy, SciPy | Arrays, rotations, interpolation | BSD-3-Clause | Core |
| PROJ, pyproj | Datum transformations, geodesics | MIT | Core |
| GDAL (through rasterio and pyogrio wheels) | DEM and imagery (rasterio); GeoPackage and GeoJSON buildings (pyogrio) | MIT, BSD-3-Clause (rasterio), MIT (pyogrio); decision 0017 | Core |
| Apache Arrow (pyarrow) | Parquet results | Apache-2.0 | Core |
| matplotlib (with Pillow and others) | Plots and the link budget PDF | matplotlib licence (PSF-style); Pillow MIT-CMU by reviewed override; decision 0023 | Core |
| CesiumJS | 3D viewer | Apache-2.0 | Viewer |
| pandas, jsonschema | Independent readers in the export tests | BSD-3-Clause, MIT; decision 0023 | Development only |
| NTIA P.528 and ITM | Propagation reference implementations | NTIA terms, US government work | Core, wrapped |
| pycraf | ITU-R P.452 implementation | GPL-3 ([source](https://ars.copernicus.org/articles/16/177/2018/ars-16-177-2018.pdf)) | Not in core; cross-check in tests or optional plugin |
| ITU-Rpy | Slant-path atmospheric models | MIT | Optional, later |

### Rules

- No GPL or AGPL code is imported by the core, because that would force the whole distribution under the same licence.
- The repository ships no third-party data: no DEMs, imagery, geoid grids or ITU digital maps. ITU software and data carry their own redistribution terms, so users obtain them directly. The documentation lists sources.
- Wrapped native libraries are pinned to a release and built from source in the project's own build.
- Models implemented from a Recommendation cite its number and version in code and in results.
- A licence inventory file is generated in the build and checked in continuous integration.
- Weak-copyleft licences (LGPL, MPL, EPL, CDDL) fail the licence guard in the core unless a reviewed override allows them and records the notice obligations. certifi, which pyproj needs only for network downloads, is left out of the offline bundle (decision 0002).

## 16. Open questions

These need a decision before or during the first vertical slice.

- [ ] Which log formats come first, and what do they report (position reference point, attitude, time base, RSSI)?
- [ ] What is the highest log rate, and what fast-timeline rate is actually needed for attitude effects? (Default fixed: the slowest log's sample interval, decision 0010.)
- [x] Default analysis step and maximum interpolation gap: the step from an error budget, the gap limit a required scenario value (decisions 0010, 0011).
- [x] Internal power reference: dBm (decision 0004).
- [ ] Which method reconstructs a 3D pattern from two principal cuts?
- [x] Are installed or measured patterns available, or only datasheet cuts? Full 3D simulated patterns from HFSS (FFD files) are the main source; datasheet cuts remain a fallback (decision 0012, ISSUE-011).
- [x] Terrain tile format and conversion tool for the viewer: quantized-mesh-1.0, written by the tool itself (decision 0024).
- [x] Composite method for airborne terminals over terrain: P.528 plus the terrain excess from P.526 section 4.5 (decision 0017). Open within it: whether P.528 should be given heights above local terrain instead of above sea level (measured in Stage 8).
- [ ] Is the WebView2 runtime present on the target Windows machines, or must the viewer use the default browser or a bundled runtime?
- [ ] Windows versions to support, GPU constraints, and whether code signing or application allowlisting is required on target machines.
- [ ] Is an STK licence available for cross-checking a reference scenario?
- [x] Project name and repository home: link-lyrebird, `github.com/dekmeister/link-lyrebird` (decision 0015). The Python package is `link_lyrebird` and the command is `lyrebird`.
