"""Raster component metrics and polygonisation (numpy only, no SciPy)."""
from __future__ import annotations

import numpy as np

from .raster import Grid


def comp_table(g: Grid, labels: np.ndarray, n: int, fields: dict | None = None,
               min_area: float = 0.0) -> list[dict | None]:
    """Per-label geometry: area, centroid, PCA length/width, elongation, circularity.

    Each label is processed inside its bounding box, which is exact (all cells
    outside a tight bbox belong to other labels or to the background) and keeps
    the cost proportional to the label's own size.
    """
    cs = g.cs
    cs2 = cs * cs
    out: list[dict | None] = [None] * (n + 1)
    flat = labels.ravel()
    perm = np.argsort(flat, kind="stable")
    order = flat[perm]
    r_all, c_all = np.unravel_index(perm, labels.shape)
    starts = np.searchsorted(order, np.arange(n + 2))

    for k in range(1, n + 1):
        s, e = int(starts[k]), int(starts[k + 1])
        if e <= s:
            continue
        npx = e - s
        area = npx * cs2
        if area < min_area:
            continue
        r = r_all[s:e]
        c = c_all[s:e]
        rmin, rmax = int(r.min()), int(r.max())
        cmin, cmax = int(c.min()), int(c.max())
        x = g.xmin + (c + 0.5) * cs
        y = g.ymin + (r + 0.5) * cs
        mx, my = float(x.mean()), float(y.mean())
        dx, dy = x - mx, y - my
        cxx = float((dx * dx).mean())
        cyy = float((dy * dy).mean())
        cxy = float((dx * dy).mean())
        tr = cxx + cyy
        det = cxx * cyy - cxy * cxy
        disc = np.sqrt(max(tr * tr / 4 - det, 0.0))
        l1 = tr / 2 + disc
        l2 = max(tr / 2 - disc, 0.0)
        length = 4 * np.sqrt(l1)
        width = 4 * np.sqrt(max(l2, cs2 / 12))
        orient = 0.5 * np.arctan2(2 * cxy, cxx - cyy)

        sub = np.zeros((rmax - rmin + 1, cmax - cmin + 1), bool)
        sub[r - rmin, c - cmin] = True
        edge = sub & ~(np.roll(sub, 1, 0) & np.roll(sub, -1, 0)
                       & np.roll(sub, 1, 1) & np.roll(sub, -1, 1))
        perim = float(edge.sum()) * cs

        d = dict(label=k, npx=npx, area=area, cx=mx, cy=my, L=float(length), W=float(width),
                 elong=float(length / max(width, cs)),
                 circ=float(4 * np.pi * area / max(perim * perim, 1e-9)),
                 orient=float(np.degrees(orient) % 180.0), perim=perim,
                 rmin=rmin, rmax=rmax, cmin=cmin, cmax=cmax)
        if fields:
            for name, arr in fields.items():
                v = arr[r, c].astype(np.float64)
                v = v[np.isfinite(v)]
                if v.size:
                    d[f"{name}_mean"] = float(v.mean())
                    d[f"{name}_max"] = float(v.max())
                    d[f"{name}_min"] = float(v.min())
                    d[f"{name}_p10"] = float(np.percentile(v, 10))
                    d[f"{name}_p90"] = float(np.percentile(v, 90))
        out[k] = d
    return out


# ---------------------------------------------------------------- polygonising


def _crack_edges(mask: np.ndarray) -> dict[tuple[int, int], list[tuple[int, int]]]:
    """Directed pixel-boundary edges (keeps the inside on the left)."""
    H, W = mask.shape
    m = np.zeros((H + 2, W + 2), bool)
    m[1:-1, 1:-1] = mask
    inside = np.argwhere(m) - 1  # (r, c) in original coordinates
    edges: dict[tuple[int, int], list[tuple[int, int]]] = {}

    def add(a, b):
        edges.setdefault(a, []).append(b)

    for r, c in inside:
        if not m[r, c + 1]:          # north neighbour (row r-1) after padding shift
            add((c, r), (c + 1, r))
        if not m[r + 2, c + 1]:      # south neighbour
            add((c + 1, r + 1), (c, r + 1))
        if not m[r + 1, c + 2]:      # east neighbour
            add((c + 1, r), (c + 1, r + 1))
        if not m[r + 1, c]:          # west neighbour
            add((c, r + 1), (c, r))
    return edges


def _trace_rings(edges: dict[tuple[int, int], list[tuple[int, int]]]) -> list[list[tuple[int, int]]]:
    rings = []
    while edges:
        start = next(iter(edges))
        ring = [start]
        cur = start
        while True:
            nxt_list = edges.get(cur)
            if not nxt_list:
                break
            nxt = nxt_list.pop()
            if not nxt_list:
                del edges[cur]
            ring.append(nxt)
            cur = nxt
            if cur == start:
                break
            if len(ring) > 1_000_000:
                break
        if len(ring) > 3:
            rings.append(ring)
    return rings


def _rdp(pts: np.ndarray, eps: float) -> np.ndarray:
    """Ramer-Douglas-Peucker, iterative."""
    n = len(pts)
    if n < 3:
        return pts
    keep = np.zeros(n, bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        i0, i1 = stack.pop()
        if i1 - i0 < 2:
            continue
        a, b = pts[i0], pts[i1]
        seg = b - a
        norm = np.hypot(*seg)
        p = pts[i0 + 1: i1]
        if norm < 1e-12:
            dist = np.hypot(*(p - a).T)
        else:
            rel = p - a
            dist = np.abs(seg[0] * rel[:, 1] - seg[1] * rel[:, 0]) / norm
        j = int(np.argmax(dist))
        if dist[j] > eps:
            keep[i0 + 1 + j] = True
            stack.append((i0, i0 + 1 + j))
            stack.append((i0 + 1 + j, i1))
    return pts[keep]


def _ring_area(ring: np.ndarray) -> float:
    x, y = ring[:, 0], ring[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def _point_in_ring(pt, ring: np.ndarray) -> bool:
    x, y = pt
    xr, yr = ring[:, 0], ring[:, 1]
    cond = (yr > y) != (np.roll(yr, -1) > y)
    with np.errstate(divide="ignore", invalid="ignore"):
        xint = xr + (y - yr) * (np.roll(xr, -1) - xr) / (np.roll(yr, -1) - yr)
    return bool(np.any(cond & (x < xint)))


def polygonize(mask: np.ndarray, g: Grid, eps: float | None = None) -> list[list[np.ndarray]]:
    """Trace a boolean mask into polygons.

    Returns a list of polygons; each polygon is a list of rings, the first ring
    being the exterior and the rest holes (GeoJSON ``Polygon`` coordinates).
    Coordinates are map metres.
    """
    if not mask.any():
        return []
    eps = 0.5 * g.cs if eps is None else eps
    rings = []
    for ring in _trace_rings(_crack_edges(mask)):
        arr = np.asarray(ring, dtype=float)
        xy = np.column_stack([g.xmin + arr[:, 0] * g.cs, g.ymin + arr[:, 1] * g.cs])
        xy = _rdp(xy, eps)
        if len(xy) < 4:
            continue
        if not np.allclose(xy[0], xy[-1]):
            xy = np.vstack([xy, xy[0]])
        if len(xy) >= 4:
            rings.append(xy)
    if not rings:
        return []

    rings.sort(key=lambda r: -abs(_ring_area(r)))
    polys: list[list[np.ndarray]] = []
    for ring in rings:
        if _ring_area(ring) < 0:  # hole
            placed = False
            for poly in polys:
                if _point_in_ring(ring[0], poly[0]):
                    poly.append(ring)
                    placed = True
                    break
            if not placed:
                polys.append([ring])
        else:
            polys.append([ring])
    return polys
