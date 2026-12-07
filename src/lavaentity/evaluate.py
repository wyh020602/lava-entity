"""Reproducible accuracy checks for a finished run.

Two questions a reviewer will ask about a rule-based segmentation:

* **Threshold robustness** - how much does the entity map change when a
  threshold moves by +-15%? Two protocols are reported:

  - ``one-at-a-time`` (default): move a single *key gate* and keep everything
    else fixed. This is the standard sensitivity analysis and answers "which
    knob actually matters".
  - ``global``: move **every** floating threshold together. This is a
    deliberately harsh worst case - twenty-odd gates shifting in the same
    direction - and it is reported as a stress test, not as the expected
    accuracy.

* **Surface consistency** - how well does the 0.10 m DSM explain the very points
  it was built from (bias / MAD / RMS / P95)? An internal check that the raster
  model and the point cloud describe the same surface.

The command needs the artefacts of a *full* run (``work/surface.npz``,
``work/points.npz``, ``work/classes.npy``), so it runs on a result directory, not
on the slim demo bundle.
"""
from __future__ import annotations

import json
import os

import numpy as np

from .catalogue import CLASSES
from .detect import Rules, detect
from .features import PointSet
from .surface import Surface

DEFAULT_SCALES = (0.85, 1.15)
MODES = ("one-at-a-time", "global")

#: gates that decide class membership; one-at-a-time sensitivity runs on these
KEY_GATES: tuple[tuple[str, str], ...] = (
    ("depression", "e06_depth_min"),     # pit / trough depth
    ("depression", "e02_elong_min"),     # fissure elongation
    ("bump", "e09_circ_min"),            # tumulus circularity
    ("scarp", "e03_slope_min"),          # flow-front steepness
    ("debris", "e04_rough_mean_max"),    # debris roughness ceiling
    ("ring", "ring_ratio_max"),          # ring-ridge centre/rim ratio
)


def scale_rules(rules: Rules, factor: float, only: tuple[str, str] | None = None) -> Rules:
    """Multiply floating-point thresholds by ``factor``.

    With ``only=(group, key)`` a single gate is moved; otherwise every float is
    scaled (the global stress test). Integer counts are never touched: scaling
    "at least 3 bands" to 3.45 is meaningless.
    """
    data = rules.to_dict()
    for group, params in data.items():
        for key, value in list(params.items()):
            if isinstance(value, bool) or not isinstance(value, float):
                continue
            if only is not None and (group, key) != tuple(only):
                continue
            params[key] = value * factor
    return Rules.from_dict(data)


def class_iou(a: np.ndarray, b: np.ndarray, idx: int) -> float:
    """IoU of one class between two class rasters (NaN when the class is absent)."""
    ma = a == idx
    mb = b == idx
    union = int(np.count_nonzero(ma | mb))
    if union == 0:
        return float("nan")
    return float(np.count_nonzero(ma & mb) / union)


def surface_consistency(pts: PointSet, surf: Surface) -> dict:
    """Residual of every point against the DSM surface it produced."""
    rr, cc = surf.grid.rc(pts.xyz)
    ok = (rr >= 0) & (rr < surf.grid.H) & (cc >= 0) & (cc < surf.grid.W)
    res = pts.xyz[ok, 2].astype(np.float64) - surf.z2[rr[ok], cc[ok]]
    res = res[np.isfinite(res)]
    if res.size == 0:
        return {"n": 0}
    return {
        "n": int(res.size),
        "bias_m": round(float(res.mean()), 4),
        "mad_m": round(float(np.median(np.abs(res - np.median(res)))), 4),
        "rms_m": round(float(np.sqrt((res ** 2).mean())), 4),
        "p95_m": round(float(np.percentile(np.abs(res), 95)), 4),
    }


def _iou_table(baseline: np.ndarray, cls: np.ndarray) -> tuple[dict, float | None, float | None]:
    ious = {}
    for spec in CLASSES[1:]:
        v = class_iou(baseline, cls, spec.idx)
        ious[spec.code] = None if np.isnan(v) else round(v, 3)
    present = [v for v in ious.values() if v is not None]
    if not present:
        return ious, None, None
    return ious, round(float(np.mean(present)), 3), round(float(np.min(present)), 3)


def evaluate_oat(surf: Surface, pts: PointSet, rules: Rules, baseline: np.ndarray,
                 scales=DEFAULT_SCALES, log=None) -> list[dict]:
    rows = []
    for group, key in KEY_GATES:
        for factor in scales:
            det = detect(surf, pts, scale_rules(rules, factor, only=(group, key)))
            ious, mean, low = _iou_table(baseline, det.cls)
            rows.append({"parameter": f"{group}.{key}", "scale": factor,
                         "mean_iou": mean, "min_iou": low,
                         "iou_by_class": ious,
                         "n_entities_by_class": dict(det.counts)})
            if log:
                log(f"{group}.{key} x{factor:.2f}: mean IoU {mean} (min {low})")
    return rows


def evaluate_global(surf: Surface, pts: PointSet, rules: Rules, baseline: np.ndarray,
                    scales=DEFAULT_SCALES, log=None) -> list[dict]:
    rows = []
    for factor in scales:
        det = detect(surf, pts, scale_rules(rules, factor))
        ious, mean, low = _iou_table(baseline, det.cls)
        rows.append({"scale": factor, "mean_iou": mean, "min_iou": low,
                     "iou_by_class": ious, "n_entities_by_class": dict(det.counts)})
        if log:
            log(f"all thresholds x{factor:.2f}: mean IoU {mean} (min {low})")
    return rows


def run(result_dir: str, scales=DEFAULT_SCALES, mode: str = "one-at-a-time",
        log=print) -> dict:
    """Evaluate a finished run and write ``evaluation.json`` next to it."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}, got {mode!r}")
    result_dir = os.path.abspath(result_dir)
    work = os.path.join(result_dir, "work")
    needed = [os.path.join(work, n) for n in ("surface.npz", "points.npz", "classes.npy")]
    needed.append(os.path.join(result_dir, "metrics.json"))
    for path in needed:
        if not os.path.isfile(path):
            raise FileNotFoundError(
                f"{os.path.basename(path)} missing - `evaluate` needs a full run "
                "directory, not the slim demo bundle")

    with open(os.path.join(result_dir, "metrics.json"), encoding="utf-8") as fh:
        metrics = json.load(fh)
    rules = Rules.from_dict(metrics.get("config", {}).get("detect", {}))

    surf = Surface.from_npz(os.path.join(work, "surface.npz"))
    pts = PointSet.load(os.path.join(work, "points.npz"))
    baseline = np.load(os.path.join(work, "classes.npy"))

    log(f"site {metrics.get('site')}: baseline has {int((baseline > 0).sum())} entity cells")
    consistency = surface_consistency(pts, surf)
    log(f"point -> DSM: bias {consistency.get('bias_m')} m, RMS {consistency.get('rms_m')} m")

    if mode == "one-at-a-time":
        rows = evaluate_oat(surf, pts, rules, baseline, scales=scales, log=log)
        summary = {
            "protocol": "single gate moved by the scale factor, all others fixed",
            "n_parameters": len(KEY_GATES),
            "mean_iou_median": _median([r["mean_iou"] for r in rows]),
            "mean_iou_low": min(r["mean_iou"] for r in rows if r["mean_iou"] is not None),
            "worst_parameter": min(
                (r for r in rows if r["mean_iou"] is not None),
                key=lambda r: r["mean_iou"])["parameter"],
        }
    else:
        rows = evaluate_global(surf, pts, rules, baseline, scales=scales, log=log)
        summary = {
            "protocol": "every floating threshold moved by the scale factor (worst case)",
            "mean_iou_low": min(r["mean_iou"] for r in rows if r["mean_iou"] is not None),
            "mean_iou_high": max(r["mean_iou"] for r in rows if r["mean_iou"] is not None),
        }

    out = {
        "site": metrics.get("site"),
        "n_points": int(len(pts)),
        "mode": mode,
        "surface_consistency": consistency,
        "threshold_perturbation": rows,
        "summary": summary,
        "notes": (
            "IoU is computed on the 0.10 m class raster against the shipped baseline run. "
            "Empty classes (no cells in either run) are reported as null and excluded from "
            "the mean. Ground-truth IoU against manual interpretation is a separate, "
            "annotation-dependent measurement and is not part of this command."),
    }
    path = os.path.join(result_dir, "evaluation.json" if mode == "one-at-a-time"
                        else f"evaluation_{mode}.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    log(f"wrote {path}")
    return out


def _median(values) -> float | None:
    v = [x for x in values if x is not None]
    return round(float(np.median(v)), 3) if v else None
