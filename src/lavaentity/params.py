"""Entity-level geomorphometric parameters (volume, width/depth, profile form, PSD)."""
from __future__ import annotations

import numpy as np

from . import raster as R
from .surface import Surface

NEGATIVE = {"E01", "E02", "E06"}


def _mask(ent: np.ndarray, eid: int) -> np.ndarray:
    return ent == eid


def enrich(entities: list[dict], ent: np.ndarray, surf: Surface, min_px: int = 20) -> list[dict]:
    """Attach volume, width/depth ratio and profile form to every entity (in place)."""
    z, cs = surf.z2, surf.cs
    for e in entities:
        m = _mask(ent, e["id"])
        if m.sum() < min_px:
            e.setdefault("volume_m3", None)
            continue
        ring = R.dilate_mask(m, 3) & ~R.erode_mask(m, 3)
        zr = float(np.nanmedian(z[ring])) if ring.any() else float(np.nanmedian(z[m]))
        zz = z[m]
        dz = (zr - zz) if e["cls"] in NEGATIVE else (zz - zr)
        dz = np.clip(np.nan_to_num(dz), 0, None)
        depth = float(np.nanmax(np.abs(zz - zr)))
        flat = float((np.nan_to_num(surf.slope[m]) < 12).mean())
        e["volume_m3"] = round(float(dz.sum() * cs * cs), 3)
        e["width_depth_ratio"] = round(float(e["width_m"] / max(depth, 1e-3)), 3)
        e["flat_fraction"] = round(flat, 3)
        e["form"] = "U" if flat > 0.45 else ("V" if flat < 0.20 else "U/V过渡")
    return entities


def profile(surf: Surface, e: dict, half: float = 3.2, step: float = 0.05) -> dict:
    """Cross-section perpendicular to the long axis, sampled on the DSM."""
    g, z = surf.grid, surf.z2
    a = np.radians(e["orientation_deg"] + 90.0)
    ux, uy = np.cos(a), np.sin(a)
    s = np.arange(-half, half, step)
    xs = e["cx"] + s * ux
    ys = e["cy"] + s * uy
    c0 = np.floor((xs - g.xmin) / surf.cs).astype(int)
    r0 = np.floor((ys - g.ymin) / surf.cs).astype(int)
    ok = (c0 >= 0) & (c0 < g.W - 1) & (r0 >= 0) & (r0 < g.H - 1)
    zz = np.full(len(s), np.nan)
    zz[ok] = z[r0[ok], c0[ok]]
    return {"s": np.round(s, 3).tolist(), "z": np.round(zz, 4).tolist()}


def psd_beta(surf: Surface, e: dict) -> float | None:
    """Power-law exponent of the longitudinal profile (0.4-6 m wavelengths)."""
    g, z, cs = surf.grid, surf.z2, surf.cs
    a = np.radians(e["orientation_deg"])
    ux, uy = np.cos(a), np.sin(a)
    L = max(e["length_m"], 1.0)
    s = np.arange(-L / 2, L / 2, cs)
    xs = e["cx"] + s * ux
    ys = e["cy"] + s * uy
    cc = np.floor((xs - g.xmin) / cs).astype(int)
    rr = np.floor((ys - g.ymin) / cs).astype(int)
    ok = (cc >= 0) & (cc < g.W) & (rr >= 0) & (rr < g.H)
    if ok.sum() < 32:
        return None
    zz = z[rr[ok], cc[ok]]
    good = np.isfinite(zz)
    if good.sum() < 32:
        return None
    zz = zz[good] - np.polyval(np.polyfit(s[ok][good], zz[good], 1), s[ok][good])
    zz = zz * np.hanning(len(zz))
    n = len(zz)
    spec = np.abs(np.fft.rfft(zz)) ** 2 * 2 * cs / n
    freqs = np.fft.rfftfreq(n, d=cs)
    lam = 1.0 / np.maximum(freqs[1:], 1e-9)
    p = spec[1:]
    msk = (lam > 0.4) & (lam < 6.0) & (p > 0)
    if msk.sum() < 6:
        return None
    return float(-np.polyfit(np.log10(lam[msk]), np.log10(p[msk]), 1)[0])
