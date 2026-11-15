# 0005: Core dependencies added in Stage 1

- Status: accepted (project owner, 2026-11-15)
- Date: 2026-11-15
- Stage: 1

## Context

Stage 1 needs a YAML parser (the design doc fixes YAML as the scenario
format), schema validation with good error messages, and array maths for the
dB helpers. The core had no dependencies.

## Decision

| Package | Licence (from installed metadata) | Why |
| --- | --- | --- |
| NumPy >= 2.0 | BSD-3-Clause (bundled parts: 0BSD, MIT, Zlib, CC0-1.0) | Arrays for every numeric module; already named in design doc section 15 |
| PyYAML >= 6.0 | MIT | Parses YAML into a node tree. No PyYAML constructor is used: `link_lyrebird.scenario.yaml_strict` builds values from the nodes itself (decision 0006) |
| pydantic >= 2.7, < 3 | MIT | Typed, immutable scenario models; unknown-key rejection; error locations that map back to YAML lines |

Transitive: pydantic-core (MIT), annotated-types (MIT), typing-extensions
(PSF-2.0), typing-inspection (MIT). Dev only: types-PyYAML (Apache-2.0).
`python tools/licence_guard.py` passes on the full core set with no warnings.

## Alternatives considered

- **ruamel.yaml** (MIT): YAML 1.2 by default and keeps line numbers, but it is
  larger and its API changes often. Building values from PyYAML nodes gives
  the same strictness with less surface.
- **jsonschema** (MIT): validates but does not convert quantity strings, and
  the resulting plain dicts would cross module boundaries, which CLAUDE.md
  forbids.
- **Hand-written validation over dataclasses**: no dependency, but would
  re-implement nested error reporting, unions and immutability. pydantic is
  widely used and its errors carry the key path needed for line numbers.

## Consequences

- pydantic-core is a compiled extension. PyInstaller's contributed hooks bundle
  it; the Stage 1 frozen test runs `lyrebird validate` from the executable and
  passes on Linux. Windows is untested until CI runs (ISSUE-002).
- Versions are lower bounds only. The lock file (ISSUE-006) is still open.

## Owner review (2026-11-15)

Accepted as proposed. The project licence stays Apache-2.0 (ISSUE-007): it
lets anyone use the code commercially, and its explicit patent grant protects
those users. certifi (MPL-2.0, pulled in by pyproj and used only for network
downloads, which link-lyrebird switches off) is excluded from the offline frozen
bundle; see decision 0002's amendment.
