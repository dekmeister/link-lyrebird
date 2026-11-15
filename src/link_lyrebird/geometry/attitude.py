"""Attitude: unit quaternions from body to local NED (design doc section 4.4).

Conventions:

- Storage is a unit quaternion, Hamilton convention, components (x, y, z, w)
  as in SciPy. The rotation maps a vector's body-axis components to its
  local NED components: ``v_ned = attitude.body_to_ned(v_body)``.
- Body axes: x forward, y right, z down (design doc 4.1). These are the
  standard aerospace body axes (ISO 1151-1, flight dynamics), and the
  attitude is referred to local north-east-down, as in aircraft navigation
  practice (decision 0009 names the conventions matched; the standards'
  text is not in the repository).
- Euler angles appear only at the boundaries: yaw, pitch, roll in the
  aerospace 3-2-1 intrinsic sequence, R = Rz(yaw) Ry(pitch) Rx(roll). Yaw
  (heading) is positive clockwise from true north seen from above, pitch
  positive nose up, roll positive right wing down.
- Euler angles are never interpolated; :mod:`link_lyrebird.timeline` uses SLERP.

An :class:`Attitude` holds one rotation or a sequence of N rotations
(one per time step); operations broadcast in the usual SciPy way.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final, Literal

import numpy as np
import numpy.typing as npt
from scipy.spatial.transform import Rotation

FloatArray = npt.NDArray[np.float64]

# SciPy sequence for intrinsic z-y'-x'' rotations (upper case = intrinsic).
_YPR_SEQUENCE: Final[Literal["ZYX"]] = "ZYX"


@dataclass(frozen=True)
class Attitude:
    """Rotation from body axes to local NED axes."""

    rotation: Rotation

    @classmethod
    def from_euler_ypr(
        cls, yaw_rad: npt.ArrayLike, pitch_rad: npt.ArrayLike, roll_rad: npt.ArrayLike
    ) -> Attitude:
        """Attitude from aerospace yaw, pitch and roll (3-2-1 intrinsic), radians."""
        yaw, pitch, roll = np.broadcast_arrays(
            *(np.asarray(v, dtype=np.float64) for v in (yaw_rad, pitch_rad, roll_rad))
        )
        angles = np.stack([yaw, pitch, roll], axis=-1)
        return cls(Rotation.from_euler(_YPR_SEQUENCE, angles))

    @classmethod
    def from_quaternion_xyzw(cls, quaternion: npt.ArrayLike) -> Attitude:
        """Attitude from Hamilton quaternions (x, y, z, w), shape (4,) or (N, 4).

        The quaternions are normalised; a zero quaternion is an error.
        """
        q = np.asarray(quaternion, dtype=np.float64)
        norm = np.linalg.norm(q, axis=-1)
        if np.any(norm == 0.0) or not np.all(np.isfinite(q)):
            raise ValueError("an attitude quaternion must be finite and non-zero")
        return cls(Rotation.from_quat(q))

    @classmethod
    def identity(cls) -> Attitude:
        """Body axes aligned with NED: level, heading north."""
        return cls(Rotation.identity())

    def quaternion_xyzw(self) -> FloatArray:
        """Unit quaternions (x, y, z, w), with w >= 0 so each rotation has one form."""
        result: FloatArray = self.rotation.as_quat(canonical=True)
        return result

    def euler_ypr(self) -> tuple[FloatArray, FloatArray, FloatArray]:
        """(yaw, pitch, roll) in radians, for boundaries only.

        Pitch is in [-pi/2, pi/2]; yaw and roll in [-pi, pi]. At pitch of
        exactly +/-90 degrees yaw and roll are not separable (gimbal lock).
        """
        angles = np.asarray(self.rotation.as_euler(_YPR_SEQUENCE), dtype=np.float64)
        return angles[..., 0], angles[..., 1], angles[..., 2]

    def matrix(self) -> FloatArray:
        """Rotation matrix R_body->ned, shape (3, 3) or (N, 3, 3)."""
        result: FloatArray = self.rotation.as_matrix()
        return result

    def body_to_ned(self, vector_body: npt.ArrayLike) -> FloatArray:
        """Express body-axis vectors in local NED."""
        result: FloatArray = self.rotation.apply(np.asarray(vector_body, dtype=np.float64))
        return result

    def ned_to_body(self, vector_ned: npt.ArrayLike) -> FloatArray:
        """Express local NED vectors in body axes."""
        result: FloatArray = self.rotation.apply(
            np.asarray(vector_ned, dtype=np.float64), inverse=True
        )
        return result

    def inverse(self) -> Attitude:
        """The inverse rotation (NED to body), as an Attitude object."""
        return Attitude(self.rotation.inv())

    def then(self, other: Attitude) -> Attitude:
        """Composition: apply ``self`` first, then ``other``."""
        return Attitude(other.rotation * self.rotation)

    def __len__(self) -> int:
        return 1 if self.rotation.single else len(self.rotation)


@dataclass(frozen=True)
class Mounting:
    """Rotation from body axes to an antenna's frame (design doc section 5.1; decision 0009).

    The mounting is given as yaw, pitch and roll in body axes, in the same
    3-2-1 sense as an attitude. At zero mounting the antenna frame has x
    forward, y left and z up (body -z): the antenna's axis points up out of a
    top-mounted ground plane, as a ground mast antenna does. The antenna frame
    is the body frame rotated by the mounting angles and then turned 180
    degrees about its own x axis, so:

    - zero mounting: antenna z up (top-mounted, or a mast on a level site);
    - roll 180 degrees: antenna z down, the same as body z (belly-mounted);
    - yaw 90 degrees: boresight (antenna x) toward the right wing.

    In matrix form, R_body->ant = Rx(180) R(yaw, pitch, roll)^T.

    Conventions matched (decision 0009): the body frame is the aerospace body
    axes (ISO 1151-1), and the antenna frame is the one antenna patterns are
    normally published in, with the antenna's own axis (theta = 0 in the
    spherical coordinates of IEEE Std 149) pointing away from its ground
    plane. The mounting angles act in body axes so that every angle keeps the
    same sense as aircraft attitude.
    """

    body_to_antenna: Rotation

    @classmethod
    def from_ypr(cls, yaw_rad: float, pitch_rad: float, roll_rad: float) -> Mounting:
        rotated = Rotation.from_euler(_YPR_SEQUENCE, [yaw_rad, pitch_rad, roll_rad])
        flip = Rotation.from_euler("X", np.pi)
        # Antenna axes expressed in body = rotated axes with y and z reversed:
        # R_ant->body = R(ypr) Rx(180); its inverse maps body to antenna.
        return cls((rotated * flip).inv())

    def to_antenna(self, vector_body: npt.ArrayLike) -> FloatArray:
        """Express body-axis vectors in the antenna frame."""
        result: FloatArray = self.body_to_antenna.apply(np.asarray(vector_body, dtype=np.float64))
        return result

    def to_body(self, vector_antenna: npt.ArrayLike) -> FloatArray:
        """Express antenna-frame vectors in body axes."""
        result: FloatArray = self.body_to_antenna.apply(
            np.asarray(vector_antenna, dtype=np.float64), inverse=True
        )
        return result
