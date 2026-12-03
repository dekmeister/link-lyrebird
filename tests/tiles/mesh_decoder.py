"""A quantized-mesh-1.0 decoder for tests, written from the published format description
(CesiumGS/quantized-mesh README.md, read 2026-12-03) and sharing nothing with the encoder."""

from __future__ import annotations

import struct
from dataclasses import dataclass


@dataclass
class Mesh:
    centre: tuple[float, ...]
    low_m: float
    high_m: float
    sphere: tuple[float, ...]
    occlusion: tuple[float, ...]
    u: list[int]
    v: list[int]
    h: list[int]
    triangles: list[tuple[int, int, int]]
    west: list[int]
    south: list[int]
    east: list[int]
    north: list[int]

    def height_m(self, i: int) -> float:
        return self.low_m + self.h[i] / 32767 * (self.high_m - self.low_m)


def decode(data: bytes) -> Mesh:
    at = 0

    def take(fmt: str) -> tuple:  # type: ignore[type-arg]
        nonlocal at
        values = struct.unpack_from("<" + fmt, data, at)
        at += struct.calcsize("<" + fmt)
        return values

    centre = take("3d")
    low, high = take("2f")
    sphere = take("4d")
    occlusion = take("3d")
    (count,) = take("I")

    def deltas() -> list[int]:
        out, value = [], 0
        for code in take(f"{count}H"):
            value += (code >> 1) ^ -(code & 1)
            out.append(value)
        return out

    u, v, h = deltas(), deltas(), deltas()
    assert at % 2 == 0
    assert count <= 65536
    (triangles,) = take("I")
    highest, indices = 0, []
    for code in take(f"{3 * triangles}H"):
        indices.append(highest - code)
        if code == 0:
            highest += 1
    edges = []
    for _ in range(4):
        (n,) = take("I")
        edges.append(list(take(f"{n}H")))
    assert at == len(data), "bytes left over"
    triples = list(zip(indices[0::3], indices[1::3], indices[2::3], strict=True))
    return Mesh(centre, low, high, sphere, occlusion, u, v, h, triples, *edges)
