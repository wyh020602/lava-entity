"""Colour ramps for the figures."""
from __future__ import annotations

import numpy as np

TERRAIN = [
    (0.00, (0.05, 0.25, 0.55)),
    (0.25, (0.10, 0.60, 0.75)),
    (0.50, (0.55, 0.85, 0.55)),
    (0.75, (0.98, 0.85, 0.35)),
    (1.00, (0.70, 0.16, 0.10)),
]


def lerp_cmap(t: np.ndarray, stops) -> np.ndarray:
    """Map ``t`` in [0, 1] through a list of ``(position, (r, g, b))`` stops."""
    t = np.clip(np.asarray(t, dtype=float), 0, 1)
    pos = np.array([s[0] for s in stops], float)
    col = np.array([s[1] for s in stops], float)
    out = np.empty(t.shape + (3,), float)
    for c in range(3):
        out[..., c] = np.interp(t, pos, col[:, c])
    return out


def hex_to_rgb(value: str) -> tuple[float, float, float]:
    value = value.lstrip("#")
    return tuple(int(value[i: i + 2], 16) / 255.0 for i in (0, 2, 4))  # type: ignore[return-value]
