"""Point-level cleaning and local geometric scalar fields.

Step 1 of the method: drop Gaussian-splatting training residue (low opacity,
floating gaussians, spray), then compute normals / slope / curvature / roughness
by local PCA in a fixed metric radius.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from . import raster as R
from .plyio import PointCloud

PCA_FIELDS = ("nx", "ny", "nz", "rough", "curv", "plan", "lin", "knn", "zrng")


@dataclass
class PointSet:
    """Cleaned cloud with per-point scalar fields."""

    xyz: np.ndarray
    rgb: np.ndarray
    opacity: np.ndarray
    slope: np.ndarray
    nx: np.ndarray
    ny: np.ndarray
    nz: np.ndarray
    rough: np.ndarray
    curv: np.ndarray
    plan: np.ndarray
    lin: np.ndarray
    knn: np.ndarray
    zrng: np.ndarray

    def __len__(self) -> int:
        return int(self.xyz.shape[0])

    def save(self, path: str) -> None:
        np.savez_compressed(path, **{k: getattr(self, k) for k in self.__dataclass_fields__})

    @classmethod
    def load(cls, path: str) -> PointSet:
        a = np.load(path)
        return cls(**{k: a[k] for k in cls.__dataclass_fields__ if k in a.files})


def _surface_height(xyz: np.ndarray, cs: float = 0.20, min_count: int = 3):
    g = R.make_grid(xyz, cs)
    cnt = R.rasterize(g, xyz, how="count", fill=0.0)
    zmean = R.rasterize(g, xyz, xyz[:, 2], how="mean")
    zmean[cnt < min_count] = np.nan
    return g, R.fill_holes_nan(zmean, 120)


def clean(cloud: PointCloud, *, min_opacity: float = 0.55, shell_half: float = 0.50,
          shell_passes: int = 2, spray_cell: float = 0.22, spray_min: int = 3,
          log=None) -> tuple[PointCloud, dict]:
    """Drop 3DGS residue, keep the dominant contiguous footprint."""
    stats: dict[str, float] = {"n_input": len(cloud)}
    keep = np.ones(len(cloud), bool)

    if cloud.opacity is not None:
        keep &= cloud.opacity >= min_opacity
        stats["n_after_opacity"] = int(keep.sum())
        if log:
            log(f"opacity >= {min_opacity}: {keep.mean() * 100:.1f}% of gaussians kept")

    for _ in range(shell_passes):
        sub = cloud.xyz[keep]
        if len(sub) < 100:
            break
        g, surf = _surface_height(sub)
        res = sub[:, 2] - R.sample_grid(g, sub, surf, fill=0.0)
        inner = (res > -shell_half) & (res < shell_half)
        idx = np.flatnonzero(keep)
        keep[idx[~inner]] = False

    if log:
        log(f"surface-shell filter keeps {keep.sum()} points")

    sub = cloud.xyz[keep]
    g = R.make_grid(sub, spray_cell)
    cnt = R.rasterize(g, sub, how="count", fill=0.0)
    dense = R.dilate_mask(cnt >= spray_min, 1)
    r, c = g.rc(sub)
    inside = dense[np.clip(r, 0, g.H - 1), np.clip(c, 0, g.W - 1)]
    idx = np.flatnonzero(keep)
    keep[idx[~inside]] = False

    sub = cloud.xyz[keep]
    g = R.make_grid(sub, spray_cell)
    cnt = R.rasterize(g, sub, how="count", fill=0.0)
    foot = R.dilate_mask(cnt >= 2, 1)
    lab, n = R.label_runs(foot)
    sizes = np.bincount(lab.ravel())
    sizes[0] = 0
    foot = lab == int(np.argmax(sizes))
    foot = R.erode_mask(R.dilate_mask(foot, 1), 1)
    r, c = g.rc(sub)
    inside = foot[np.clip(r, 0, g.H - 1), np.clip(c, 0, g.W - 1)]
    idx = np.flatnonzero(keep)
    keep[idx[~inside]] = False

    out = cloud.subset(keep)
    stats["n_after_clean"] = len(out)
    stats["footprint_m2"] = float(foot.sum() * spray_cell ** 2)
    stats["density_pts_m2"] = len(out) / max(stats["footprint_m2"], 1e-6)
    if log:
        log(f"clean cloud: {len(out)} points, {stats['footprint_m2']:.0f} m2, "
            f"{stats['density_pts_m2']:.0f} pts/m2")
    return out, stats


def knn_geometry(xyz: np.ndarray, radius: float, chunk: int = 45_000) -> dict[str, np.ndarray]:
    """Neighbourhood PCA in a metric radius, on a hashed 3-D grid (no SciPy)."""
    n = len(xyz)
    cell = radius
    mn = xyz.min(0)
    dims = np.ceil((xyz.max(0) - mn) / cell).astype(np.int64) + 2
    k = ((xyz - mn) / cell).astype(np.int64)
    lin = (k[:, 0] * dims[1] + k[:, 1]) * dims[2] + k[:, 2]
    order = np.argsort(lin, kind="stable")
    uid, ustart, ucnt = np.unique(lin[order], return_index=True, return_counts=True)
    uend = ustart + ucnt
    out = {kk: np.full(n, np.nan, np.float32) for kk in PCA_FIELDS}
    offs = [(a, b, c_) for a in (-1, 0, 1) for b in (-1, 0, 1) for c_ in (-1, 0, 1)]
    d2max = radius * radius

    for s in range(0, n, chunk):
        e = min(n, s + chunk)
        q = np.arange(s, e)
        qk = k[q]
        idxs, qrep = [], []
        for dr, dy, dz in offs:
            tgt = ((np.clip(qk[:, 0] + dr, 0, dims[0] - 1) * dims[1]
                    + np.clip(qk[:, 1] + dy, 0, dims[1] - 1)) * dims[2]
                   + np.clip(qk[:, 2] + dz, 0, dims[2] - 1))
            pos = np.clip(np.searchsorted(uid, tgt), 0, len(uid) - 1)
            hit = uid[pos] == tgt
            if not hit.any():
                continue
            st, en = ustart[pos[hit]], uend[pos[hit]]
            idxs.append(np.concatenate([np.arange(a, b) for a, b in zip(st, en)]))
            qrep.append(np.repeat(q[hit], en - st))
        if not idxs:
            continue
        nb = np.concatenate(idxs)
        qi = np.concatenate(qrep)
        delta = xyz[order[nb]] - xyz[qi]
        d2 = np.einsum("ij,ij->i", delta, delta)
        sel = d2 <= d2max
        qi, delta = qi[sel], delta[sel]
        cnt_ = np.bincount(qi - s, minlength=e - s)
        inv = 1.0 / np.maximum(cnt_, 1)
        cov = np.zeros((e - s, 3, 3))
        for a in range(3):
            for b in range(a, 3):
                sxy = np.bincount(qi - s, weights=delta[:, a] * delta[:, b], minlength=e - s)
                mean_a = np.bincount(qi - s, weights=delta[:, a], minlength=e - s) * inv
                mean_b = np.bincount(qi - s, weights=delta[:, b], minlength=e - s) * inv
                cov[:, a, b] = sxy * inv - mean_a * mean_b
                cov[:, b, a] = cov[:, a, b]
        ev, evec = np.linalg.eigh(cov)
        ev = np.maximum(ev, 0)
        nrm = evec[:, :, 0]
        nrm = nrm * np.where(nrm[:, 2] < 0, -1.0, 1.0)[:, None]
        tot = ev.sum(1)
        out["nx"][q] = nrm[:, 0]
        out["ny"][q] = nrm[:, 1]
        out["nz"][q] = nrm[:, 2]
        out["rough"][q] = np.sqrt(ev[:, 0])
        out["curv"][q] = ev[:, 0] / np.maximum(tot, 1e-12)
        out["plan"][q] = (ev[:, 1] - ev[:, 0]) / np.maximum(ev[:, 2], 1e-12)
        out["lin"][q] = (ev[:, 2] - ev[:, 1]) / np.maximum(ev[:, 2], 1e-12)
        out["knn"][q] = cnt_
        zs = xyz[qi, 2]
        zmin = np.full(e - s, np.inf)
        zmax = np.full(e - s, -np.inf)
        np.minimum.at(zmin, qi - s, zs)
        np.maximum.at(zmax, qi - s, zs)
        out["zrng"][q] = np.where(cnt_ > 0, zmax - zmin, np.nan)
    return out


def build(cloud: PointCloud, *, radius: float = 0.22, min_neighbours: int = 5,
          log=None) -> tuple[PointSet, dict]:
    """Clean the cloud and attach the PCA scalar fields."""
    clean_cloud, stats = clean(cloud, min_opacity=0.55, log=log)
    xyz = clean_cloud.xyz.astype(np.float64)
    stats["n_input"] = len(cloud)
    stats["n_clean"] = len(clean_cloud)

    f = knn_geometry(xyz, radius)
    slope = np.degrees(np.arccos(np.clip(np.abs(f["nz"]), 0, 1)))

    bad = ~np.isfinite(f["rough"]) | (f["knn"] < min_neighbours)
    keep = ~bad
    if log:
        log(f"local PCA r={radius} m: dropped {int(bad.sum())} isolated points")
    rgb = clean_cloud.rgb
    if rgb is None:
        rgb = np.full((len(xyz), 3), 0.6, np.float32)
    opacity = clean_cloud.opacity
    if opacity is None:
        opacity = np.ones(len(xyz), np.float32)

    pts = PointSet(
        xyz=xyz[keep].astype(np.float32), rgb=rgb[keep].astype(np.float32),
        opacity=opacity[keep].astype(np.float32), slope=slope[keep].astype(np.float32),
        **{k: f[k][keep].astype(np.float32) for k in
           ("nx", "ny", "nz", "rough", "curv", "plan", "lin", "knn", "zrng")},
    )
    stats["n_points"] = len(pts)
    stats["bbox"] = [np.round(pts.xyz.min(0), 2).tolist(), np.round(pts.xyz.max(0), 2).tolist()]
    if log:
        log(f"final point set: {len(pts)} points")
    return pts, stats
