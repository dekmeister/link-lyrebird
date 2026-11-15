# 0009: The antenna frame at zero mounting points up

- Status: accepted (project owner, 2026-11-15)
- Date: 2026-11-15
- Stage: 3

## Context

Design doc section 4.1 defines the body frame (x forward, y right, z down)
and section 5.1 says "the mounting rotation (body to antenna) handles
installation. A belly-mounted blade is the same pattern rotated 180 degrees
in roll". Neither says which way the antenna frame points when the mounting
is zero.

The natural reading, antenna frame equals body frame at zero mounting, puts
the antenna's z axis (theta = 0) pointing down. Then a belly antenna needs
zero mounting and a top antenna needs roll 180. But:

- PLAN.md Stage 3 requires that "a belly antenna (mounting roll 180) on a
  level aircraft sees a ground station directly below along its +z axis
  (theta 0)";
- the design doc example gives the belly antenna `mounting_ypr: [0, 0, 180]`
  and the ground mast `mounting_ypr: [0, 0, 0]`, and a mast antenna points up.

Both only work if the antenna z axis points up at zero mounting. Patterns are
also normally published with theta = 0 along the antenna's axis away from its
ground plane, which is up for a mast or a top-mounted blade.

## Decision

- At zero mounting the antenna frame is x forward, y left, z up: the body
  frame turned 180 degrees about its x axis.
- The mounting is given as yaw, pitch and roll in body axes, in the same
  3-2-1 intrinsic sense as an attitude, and the 180-degree turn about the
  rotated x axis is applied after it: R_ant->body = R(yaw, pitch, roll) Rx(180),
  so R_body->ant = Rx(180) R(yaw, pitch, roll)^T.
- Consequences that the tests check: zero mounting has z up; roll 180 is
  belly-mounted (z down, and the antenna frame then equals the body frame);
  yaw 90 points the boresight (antenna x) at the right wing; pitch +20 tilts
  the boresight up. A level belly antenna sees the ground below at theta 0,
  and banking 30 degrees right moves it to theta 30, phi 90 (toward +y, the
  right wing); banking left gives phi 270.
- Design doc section 5.1 gains one appended bullet stating this.
- For theta = 0 or 180 degrees phi has no meaning and is returned as 0; a
  pattern's value at its poles must not depend on phi (Stage 5 importers
  should check this).

## Alternatives

- **Antenna frame = body frame at zero mounting.** Simpler to state, but
  contradicts the PLAN.md exit criterion and the design doc example, and makes
  every top-mounted and mast antenna carry a 180-degree roll.
- **Mounting angles about a z-up reference frame.** Then a positive yaw would
  turn the boresight to the left (counter-clockwise seen from above), the
  opposite of an aircraft's yaw. Applying the angles in body axes first keeps
  every angle in the same sense as aircraft attitude.

## Also in Stage 3

SciPy (BSD-3-Clause, named in design doc section 15) joins the core
dependencies for rotations; scipy-stubs (BSD-3-Clause) is a dev dependency
for type checking. `lyrebird position` gains `--attitude-ypr` and
`--lever-arm`, which print the antenna phase centre; the Stage 3 frozen test
uses them to prove SciPy works in the executable (PLAN.md has no Stage 3
frozen check, but CLAUDE.md asks for one when a native library is added).

## Owner review (2026-11-15)

Accepted as proposed. The code names the conventions it matches: pattern
angles in the spherical coordinates of IEEE Std 149 (theta from +z, phi from
+x toward +y), aerospace body axes (x forward, y right, z down) and local NED.
