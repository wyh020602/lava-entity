"""NumPy-only raster / morphology / connected-component toolkit.

Grid convention: raster[row=y, col=x], cell size ``cs`` metres, north = -row.
No SciPy, Open3D or GDAL is required.
"""
import heapq

import numpy as np


class Grid:
    def __init__(self, xmin, ymin, cs, H, W):
        self.xmin, self.ymin, self.cs, self.H, self.W = float(xmin), float(ymin), float(cs), int(H), int(W)

    def rc(self, xyz):
        c = ((xyz[:, 0] - self.xmin) / self.cs).astype(np.int64)
        r = ((xyz[:, 1] - self.ymin) / self.cs).astype(np.int64)
        return r, c

    def xy(self, r, c):
        return self.xmin + (c + 0.5) * self.cs, self.ymin + (r + 0.5) * self.cs

    @property
    def shape(self):
        return (self.H, self.W)


def make_grid(xyz, cs, pad=2):
    mn = xyz[:, :2].min(0)
    mx = xyz[:, :2].max(0)
    W = int(np.ceil((mx[0] - mn[0]) / cs)) + 2 * pad
    H = int(np.ceil((mx[1] - mn[1]) / cs)) + 2 * pad
    return Grid(mn[0] - pad * cs, mn[1] - pad * cs, cs, H, W)


def rasterize(g, xyz, vals=None, how="max", mask=None, fill=np.nan):
    """Aggregate point values onto the grid. how in max/min/mean/count/sum/std."""
    n = xyz.shape[0]
    r, c = g.rc(xyz)
    ok = (r >= 0) & (r < g.H) & (c >= 0) & (c < g.W)
    if mask is not None:
        ok &= mask
    if vals is None:
        vals = np.ones(n, np.float32)
    lin = (r[ok] * g.W + c[ok])
    v = vals[ok]
    out = np.full(g.H * g.W, fill, np.float64)
    if lin.size:
        order = np.argsort(lin, kind="stable")
        ls = lin[order]
        vs = v[order]
        uniq, starts = np.unique(ls, return_index=True)
        if how == "max":
            agg = np.maximum.reduceat(vs, starts)
        elif how == "min":
            agg = np.minimum.reduceat(vs, starts)
        elif how == "sum":
            agg = np.add.reduceat(vs, starts)
        elif how == "count":
            agg = np.diff(np.append(starts, ls.size)).astype(np.float64)
        elif how == "mean":
            agg = np.add.reduceat(vs, starts) / np.diff(np.append(starts, ls.size))
        elif how == "std":
            m = np.add.reduceat(vs, starts) / np.diff(np.append(starts, ls.size))
            m2 = np.add.reduceat(vs * vs, starts) / np.diff(np.append(starts, ls.size))
            agg = np.sqrt(np.maximum(m2 - m * m, 0))
        else:
            raise ValueError(how)
        out[uniq] = agg
    return out.reshape(g.H, g.W)


def sample_grid(g, xyz, img, fill=0.0):
    r, c = g.rc(xyz)
    ok = (r >= 0) & (r < g.H) & (c >= 0) & (c < g.W)
    out = np.full(xyz.shape[0], fill, np.float64)
    out[ok] = img[r[ok], c[ok]]
    out[~ok] = fill
    return out


# ------------------------------------------------------------- morphology (2D)


def _shift(out, src, dr, dc):
    H, W = src.shape
    rs0, rs1 = max(0, -dr), min(H, H - dr)
    rd0, rd1 = max(0, dr), min(H, H + dr)
    cs0, cs1 = max(0, -dc), min(W, W - dc)
    cd0, cd1 = max(0, dc), min(W, W + dc)
    if rs1 <= rs0 or cs1 <= cs0:
        return
    out[rd0:rd1, cd0:cd1] = np.maximum(out[rd0:rd1, cd0:cd1], src[rs0:rs1, cs0:cs1])


def gray_dilate(img, r, fill=None):
    """Square-SE grayscale dilation with radius r cells, done by doubling."""
    if fill is None:
        fill = np.nanmax(img)
    a = np.where(np.isnan(img), -np.inf, img).astype(np.float64)
    rad = 0
    step = 1
    while rad < r:
        step = min(step, r - rad)
        b = a.copy()
        for dr, dc in ((step, 0), (-step, 0), (0, step), (0, -step),
                       (step, step), (step, -step), (-step, step), (-step, -step)):
            _shift(b, a, dr, dc)
        a = b
        rad += step
        step *= 2
    return a


def gray_erode(img, r, fill=None):
    return -gray_dilate(-np.where(np.isnan(img), np.nan, img), r, fill)


def closing(img, r, fill=None):
    """Grayscale closing: removes depressions narrower than r."""
    f = np.nanmax(img) if fill is None else fill
    d = gray_dilate(img, r, f)
    return gray_erode(d, r, f)


def opening(img, r, fill=None):
    f = np.nanmin(img) if fill is None else fill
    e = gray_erode(img, r, f)
    return gray_dilate(e, r, f)


def box_blur(img, r, mask=None):
    """Separable box mean with radius r, NaN-aware (numpy only)."""
    a = np.asarray(img, float)
    m = (~np.isnan(a)).astype(float) if mask is None else mask.astype(float)
    v = np.where(np.isnan(a), 0.0, a) * m
    k = 2 * r + 1

    def conv1(x, axis):
        cs = np.cumsum(x, axis=axis)
        pad = [(0, 0)] * x.ndim
        pad[axis] = (r + 1, r)
        cs = np.pad(cs, pad, mode="edge")
        n = x.shape[axis]
        hi = np.take(cs, np.arange(k, k + n), axis=axis)
        lo = np.take(cs, np.arange(0, n), axis=axis)
        return hi - lo

    out = conv1(conv1(v, 0), 1) / np.maximum(conv1(conv1(m, 0), 1), 1e-9)
    return out


def gauss_blur(img, sigma, mask=None):
    return box_blur(box_blur(box_blur(img, max(1, int(round(sigma))), mask), max(1, int(round(sigma))), mask), max(1, int(round(sigma))), mask)


def gradients(z, cs):
    """dz/dx, dz/dy (north-positive y -> row decreasing)"""
    dzdx = (np.roll(z, -1, 1) - np.roll(z, 1, 1)) / (2 * cs)
    dzdy = -(np.roll(z, -1, 0) - np.roll(z, 1, 0)) / (2 * cs)
    return dzdx, dzdy


def slope_aspect(z, cs):
    dzdx, dzdy = gradients(z, cs)
    slope = np.degrees(np.arctan(np.hypot(dzdx, dzdy)))
    aspect = np.degrees(np.arctan2(-dzdx, -dzdy)) % 360.0
    return slope, aspect, dzdx, dzdy


def hillshade(z, cs, az=315.0, alt=45.0, zfac=1.0):
    dzdx, dzdy = gradients(z, cs)
    dzdx *= zfac
    dzdy *= zfac
    sl = np.arctan(np.hypot(dzdx, dzdy))
    asp = np.arctan2(-dzdx, -dzdy)
    a = np.radians(alt)
    b = np.radians(az)
    hs = np.sin(a) * np.cos(sl) + np.cos(a) * np.sin(sl) * np.cos(b - asp)
    return np.clip(hs, 0, 1)


def openness(z, cs, r=6, positive=True):
    """Yokoyama openness: mean horizon angle in 8 directions (deg)."""
    H, W = z.shape
    zf = np.where(np.isnan(z), np.nanmedian(z), z)
    acc = np.zeros_like(zf)
    cnt = 0
    for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
        scale = cs if (dr == 0 or dc == 0) else cs / np.sqrt(2)
        best = np.full_like(zf, -1e9)
        for k in range(1, r + 1):
            zs = np.roll(np.roll(zf, dr * k, 0), dc * k, 1)
            ang = (zs - zf) / (k * scale)
            best = np.maximum(best, ang)
        acc += np.degrees(np.arctan(best))
        cnt += 1
    o = acc / cnt
    return o if positive else -o


# ---------------------------------------------------------------- components


def label_runs(mask):
    """8-connected component labelling via row runs + BFS over runs.

    mask: (H,W) bool -> (labels int32, n) with 0 = background.
    """
    H, W = mask.shape
    padded = np.zeros((H, W + 2), np.int8)
    padded[:, 1:-1] = mask.astype(np.int8)
    d = np.diff(padded, axis=1)  # +1 start, -1 end
    rs, cs_ = np.nonzero(d == 1)
    re_, ce = np.nonzero(d == -1)
    # runs are per-row; d==1 and d==-1 rows match in order
    nr = len(rs)
    if nr == 0:
        return np.zeros((H, W), np.int32), 0
    if nr != len(re_) or not np.array_equal(rs, re_):
        raise RuntimeError("run start/end mismatch")
    starts = cs_.astype(np.int64)      # inclusive col (0..W-1)
    ends = ce.astype(np.int64) - 1     # inclusive
    # build per-row run index ranges
    row_run = [[] for _ in range(H)]
    for k in range(nr):
        row_run[rs[k]].append(k)
    parent = np.arange(nr, dtype=np.int64)

    def find(a):
        root = a
        while parent[root] != root:
            root = parent[root]
        while parent[a] != root:
            parent[a], a = root, parent[a]
        return root

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    for r in range(H - 1):
        A = row_run[r]
        B = row_run[r + 1]
        i = j = 0
        while i < len(A) and j < len(B):
            a, b = A[i], B[j]
            if starts[a] <= ends[b] + 1 and starts[b] <= ends[a] + 1:
                union(a, b)
            if ends[a] < ends[b]:
                i += 1
            else:
                j += 1
    roots = np.array([find(k) for k in range(nr)], np.int64)
    uniq, inv = np.unique(roots, return_inverse=True)
    lab_runs = inv.reshape(-1) + 1
    labels = np.zeros((H, W), np.int32)
    for k in range(nr):
        labels[rs[k], starts[k]: ends[k] + 1] = lab_runs[k]
    return labels, int(uniq.size)


def region_props(g, labels, n, z=None, min_area=0.0, cs_area=None):
    """Compute per-label properties. Returns list of dicts (1-based index)."""
    cs_area = g.cs * g.cs if cs_area is None else cs_area
    flat = labels.ravel()
    cnt = np.bincount(flat, minlength=n + 1).astype(np.float64)
    rr, cc = np.nonzero(labels > 0)
    lab = labels[rr, cc]
    sx = np.bincount(lab, weights=g.xmin + (cc + 0.5) * g.cs, minlength=n + 1)
    sy = np.bincount(lab, weights=g.ymin + (rr + 0.5) * g.cs, minlength=n + 1)
    out = []
    for k in range(1, n + 1):
        c = cnt[k]
        if c * cs_area < min_area:
            continue
        d = dict(label=k, npix=int(c), area=c * cs_area,
                 cx=sx[k] / c, cy=sy[k] / c)
        if z is not None:
            d["zmin"] = float(z[rr[lab == k], cc[lab == k]].min())
            d["zmax"] = float(z[rr[lab == k], cc[lab == k]].max())
        out.append(d)
    return out


def edge_mask(mask, r=1):
    """Boundary cells of a mask (thickness r inside)."""
    core = mask.copy()
    for _ in range(r):
        e = core.copy()
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            sh = np.zeros_like(core)
            rs0, rs1 = max(0, -dr), min(mask.shape[0], mask.shape[0] - dr)
            rd0, rd1 = max(0, dr), min(mask.shape[0], mask.shape[0] + dr)
            cs0, cs1 = max(0, -dc), min(mask.shape[1], mask.shape[1] - dc)
            cd0, cd1 = max(0, dc), min(mask.shape[1], mask.shape[1] + dc)
            sh[rd0:rd1, cd0:cd1] = core[rs0:rs1, cs0:cs1]
            e &= sh
        core = e
    return mask & ~core


def dilate_mask(mask, r=1):
    out = mask.copy()
    rad = 0
    step = 1
    while rad < r:
        step = min(step, r - rad)
        b = out.copy()
        for dr, dc in ((step, 0), (-step, 0), (0, step), (0, -step)):
            _shift_mask(b, out, dr, dc)
        out = b
        rad += step
        step *= 2
    return out


def _shift_mask(out, src, dr, dc):
    H, W = src.shape
    rs0, rs1 = max(0, -dr), min(H, H - dr)
    rd0, rd1 = max(0, dr), min(H, H + dr)
    cs0, cs1 = max(0, -dc), min(W, W - dc)
    cd0, cd1 = max(0, dc), min(W, W + dc)
    if rs1 <= rs0 or cs1 <= cs0:
        return
    out[rd0:rd1, cd0:cd1] |= src[rs0:rs1, cs0:cs1]


def erode_mask(mask, r=1):
    return ~dilate_mask(~mask, r)


# ---------------------------------------------------------------- pit filling


def priority_flood(z, nodata=None):
    """Fill depressions exactly (Priority-Flood). nan cells are treated as nodata."""
    H, W = z.shape
    bad = np.isnan(z) if nodata is None else (nodata | np.isnan(z))
    zf = np.where(bad, np.inf, z).astype(np.float64)
    filled = zf.copy()
    closed = np.zeros((H, W), bool)
    h = []
    # push border
    for r in range(H):
        for c in (0, W - 1):
            if not closed[r, c]:
                closed[r, c] = True
                heapq.heappush(h, (filled[r, c], r, c))
    for c in range(W):
        for r in (0, H - 1):
            if not closed[r, c]:
                closed[r, c] = True
                heapq.heappush(h, (filled[r, c], r, c))
    while h:
        zv, r, c = heapq.heappop(h)
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            rr, cc = r + dr, c + dc
            if 0 <= rr < H and 0 <= cc < W and not closed[rr, cc]:
                closed[rr, cc] = True
                nz = filled[rr, cc]
                if nz <= zv:
                    nz = zv
                    filled[rr, cc] = nz
                heapq.heappush(h, (nz, rr, cc))
    filled[bad] = np.nan
    return filled


def fill_holes_nan(img, iters=200):
    """Inpaint NaN cells by iterative neighbour mean."""
    a = np.asarray(img, float).copy()
    m = np.isnan(a)
    if not m.any():
        return a
    a[m] = np.nanmean(a)
    for _ in range(iters):
        if not m.any():
            break
        s = np.zeros_like(a)
        cnt = np.zeros_like(a)
        for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            sh = np.roll(np.roll(a, dr, 0), dc, 1)
            sm = np.roll(np.roll(m, dr, 0), dc, 1)
            s += np.where(sm, 0, sh)
            cnt += (~sm).astype(float)
        upd = m & (cnt > 0)
        a[upd] = s[upd] / cnt[upd]
        m = m & ~upd
    return a
