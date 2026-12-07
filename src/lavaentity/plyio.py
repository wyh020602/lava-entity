"""PLY input/output.

Two entry points:

* :func:`read_ply` - a general PLY reader (ascii / binary little / binary big
  endian, any scalar property type), returns ``{property_name: ndarray}``.
* :func:`load_cloud` - turns whatever point cloud you have (Gaussian-splatting
  output, UAV dense cloud, LiDAR export) into a :class:`PointCloud` with
  ``xyz`` in metres and optional ``rgb`` / ``opacity``.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

_TYPES = {
    "char": "i1", "int8": "i1",
    "uchar": "u1", "uint8": "u1",
    "short": "i2", "int16": "i2",
    "ushort": "u2", "uint16": "u2",
    "int": "i4", "int32": "i4",
    "uint": "u4", "uint32": "u4",
    "float": "f4", "float32": "f4",
    "double": "f8", "float64": "f8",
}

_SH_C0 = 0.28209479177387814  # Y_00


@dataclass
class PointCloud:
    """A metric point cloud plus whatever attributes the source file carried."""

    xyz: np.ndarray
    rgb: np.ndarray | None = None
    opacity: np.ndarray | None = None
    scalar_fields: dict[str, np.ndarray] = field(default_factory=dict)
    source: str = ""
    kind: str = "points"  # "gaussian" | "points"

    def __len__(self) -> int:
        return int(self.xyz.shape[0])

    @property
    def bounds(self) -> tuple[np.ndarray, np.ndarray]:
        return self.xyz.min(0), self.xyz.max(0)

    def subset(self, mask: np.ndarray) -> PointCloud:
        return PointCloud(
            xyz=self.xyz[mask],
            rgb=None if self.rgb is None else self.rgb[mask],
            opacity=None if self.opacity is None else self.opacity[mask],
            scalar_fields={k: v[mask] for k, v in self.scalar_fields.items()},
            source=self.source,
            kind=self.kind,
        )


def _read_header(fh) -> tuple[dict, int]:
    lines = []
    offset = 0
    while True:
        line = fh.readline()
        if not line:
            raise ValueError("not a PLY file: EOF before end_header")
        offset += len(line)
        lines.append(line)
        if line.strip() == b"end_header":
            break
    header = b"".join(lines).decode("ascii", "replace")
    meta: dict = {"format": "ascii", "elements": [], "comments": []}
    current = None
    for ln in header.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        key, _, rest = ln.partition(" ")
        if key == "comment":
            meta["comments"].append(rest)
        elif key == "format":
            meta["format"] = rest.split()[0]
        elif key == "element":
            parts = rest.split()
            current = {"name": parts[0], "count": int(parts[1]), "properties": []}
            meta["elements"].append(current)
        elif key == "property" and current is not None:
            parts = rest.split()
            if parts[0] == "list":
                current["properties"].append((parts[1], parts[2], parts[3], True))
            else:
                current["properties"].append((parts[0], parts[1], None, False))
    return meta, offset


def read_ply(path: str) -> tuple[dict[str, np.ndarray], dict]:
    """Read every scalar vertex property of a PLY file.

    Binary files are memory-mapped, so a 350 MB cloud is never copied into RAM
    just to look at it.
    """
    with open(path, "rb") as fh:
        meta, body_start = _read_header(fh)

    fmt = meta["format"]
    elements = meta["elements"]
    if not elements:
        raise ValueError("PLY has no elements")
    vertex = next((e for e in elements if e["name"] == "vertex"), None)
    if vertex is None:
        raise ValueError("PLY has no vertex element")
    if any(p[3] for p in vertex["properties"]):
        raise ValueError("list-valued vertex properties are not supported")
    props = vertex["properties"]
    n = vertex["count"]

    if fmt == "ascii":
        with open(path, encoding="ascii", errors="replace") as fh:
            fh.seek(body_start)
            tokens = fh.read().split()
        arr = np.asarray(tokens[: n * len(props)], dtype=np.float64).reshape(n, len(props))
        out = {name: arr[:, i] for i, (_, name, _, _) in enumerate(props)}
    else:
        endian = "<" if fmt == "binary_little_endian" else ">"
        dtype = np.dtype([(name, endian + _TYPES[typ]) for typ, name, _, _ in props])
        mm = np.memmap(path, dtype=dtype, mode="r", offset=body_start, shape=(n,))
        out = {name: mm[name] for _, name, _, _ in props}
    meta["n_vertex"] = n
    return out, meta


def _as_rgb(fields: dict[str, np.ndarray], kind: str) -> np.ndarray | None:
    if kind == "gaussian" and "f_dc_0" in fields:
        dc = np.stack([fields[f"f_dc_{i}"] for i in range(3)], 1)
        return np.clip(dc * _SH_C0 + 0.5, 0, 1).astype(np.float32)
    keys = [k for k in ("red", "green", "blue") if k in fields]
    if len(keys) == 3:
        rgb = np.stack([fields[k] for k in keys], 1).astype(np.float32)
        if rgb.max() > 1.5:  # uchar 0..255 encoding
            rgb /= 255.0
        return np.clip(rgb, 0, 1)
    keys = [k for k in ("r", "g", "b") if k in fields]
    if len(keys) == 3:
        rgb = np.stack([fields[k] for k in keys], 1).astype(np.float32)
        if rgb.max() > 1.5:
            rgb /= 255.0
        return np.clip(rgb, 0, 1)
    return None


def load_cloud(path: str) -> PointCloud:
    """Load a point cloud, normalising both 3DGS and plain PLY conventions."""
    fields, meta = read_ply(path)
    kind = "gaussian" if "f_dc_0" in fields else "points"
    xyz = np.stack([fields[k] for k in ("x", "y", "z")], 1).astype(np.float32)
    rgb = _as_rgb(fields, kind)

    opacity = None
    if kind == "gaussian" and "opacity" in fields:
        opacity = (1.0 / (1.0 + np.exp(-fields["opacity"].astype(np.float64)))).astype(np.float32)
    elif "alpha" in fields:
        alpha = fields["alpha"].astype(np.float32)
        opacity = alpha / 255.0 if alpha.max() > 1.5 else np.clip(alpha, 0, 1)

    extra = {
        k: v.astype(np.float32)
        for k, v in fields.items()
        if k not in {"x", "y", "z", "red", "green", "blue", "r", "g", "b", "opacity", "alpha"}
        and not k.startswith(("f_dc_", "f_rest_", "scale_", "rot_"))
    }
    return PointCloud(xyz=xyz, rgb=rgb, opacity=opacity, scalar_fields=extra,
                      source=str(path), kind=kind)


def write_ply(path: str, xyz: np.ndarray, props, names, comments=()) -> int:
    """Write a binary little-endian PLY with float32 vertex properties."""
    n = int(xyz.shape[0])
    hdr = ["ply", "format binary_little_endian 1.0"]
    hdr += [f"comment {c}" for c in comments]
    hdr.append(f"element vertex {n}")
    hdr += [f"property float {k}" for k in ("x", "y", "z")]
    hdr += [f"property float {nm}" for nm in names]
    hdr.append("end_header")
    head = ("\n".join(hdr) + "\n").encode("ascii")
    arr = np.empty((n, 3 + len(names)), np.float32)
    for k, col in enumerate([xyz[:, 0], xyz[:, 1], xyz[:, 2], *props]):
        arr[:, k] = col
    with open(path, "wb") as fh:
        fh.write(head)
        fh.write(arr.tobytes())
    return arr.nbytes + len(head)


def save_png(arr, path: str) -> None:
    """Write a float array (0..1) or uint8 array as PNG."""
    a = np.asarray(arr)
    if a.ndim == 2:
        a = np.stack([a] * 3, -1)
    a = np.nan_to_num(a, nan=0.0)
    if a.dtype != np.uint8:
        a = (np.clip(a, 0, 1) * 255).astype(np.uint8)
    Image.fromarray(a).save(path)


def main(argv=None) -> int:  # pragma: no cover - tiny diagnostic helper
    ap = argparse.ArgumentParser(description="inspect a PLY point cloud")
    ap.add_argument("path")
    args = ap.parse_args(argv)
    cloud = load_cloud(args.path)
    lo, hi = cloud.bounds
    print(f"{args.path}\n  kind={cloud.kind} n={len(cloud)}")
    print(f"  bounds min={np.round(lo, 2)} max={np.round(hi, 2)}")
    print(f"  rgb={'yes' if cloud.rgb is not None else 'no'} "
          f"opacity={'yes' if cloud.opacity is not None else 'no'}")
    print(f"  extra fields={sorted(cloud.scalar_fields)}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
