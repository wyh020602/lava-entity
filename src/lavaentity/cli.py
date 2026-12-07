"""Command line interface (argparse, no third-party CLI framework)."""
from __future__ import annotations

import argparse
import glob
import json
import os
import sqlite3
import sys

from .catalogue import CLASSES


def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("-c", "--config", default="configs/site01.toml",
                   help="TOML configuration file")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="lava-entity",
        description="Point cloud -> semantic geo-entities -> GIS deliverables.")
    ap.add_argument("--version", action="version", version="lava-entity 0.1.0")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="run the whole pipeline")
    _add_common(p_run)
    p_run.add_argument("--set", action="append", default=[], metavar="GROUP.KEY=VALUE",
                       help="override a config value, e.g. --set surface.cell_size=0.2")
    p_run.add_argument("--out", help="override the output directory")
    p_run.add_argument("--no-cloud", action="store_true", help="skip the classified PLY")

    p_serve = sub.add_parser("serve", help="serve the interactive viewer + REST API")
    p_serve.add_argument("-r", "--result", default=None, help="result directory")
    p_serve.add_argument("--port", type=int, default=8765)
    p_serve.add_argument("--host", default="127.0.0.1")
    p_serve.add_argument("--no-browser", action="store_true")

    p_q = sub.add_parser("query", help="query the attribute store (SQLite)")
    p_q.add_argument("-r", "--result", default=None, help="result directory")
    p_q.add_argument("--cls", help="filter by class code, e.g. E06")
    p_q.add_argument("--min-area", type=float, default=None)
    p_q.add_argument("--min-depth", type=float, default=None)
    p_q.add_argument("--order", default="area_m2 DESC")
    p_q.add_argument("--limit", type=int, default=50)
    p_q.add_argument("--sql", help="raw SELECT statement")

    sub.add_parser("classes", help="print the entity catalogue")
    sub.add_parser("config", help="print the default configuration")

    p_eval = sub.add_parser("evaluate", help="threshold robustness + surface consistency")
    p_eval.add_argument("-r", "--result", default=None, help="result directory")
    p_eval.add_argument("--mode", default="one-at-a-time",
                        choices=("one-at-a-time", "global"),
                        help="single-gate sensitivity or all-threshold stress test")
    p_eval.add_argument("--scales", default="0.85,1.15",
                        help="comma separated threshold scale factors")

    p_info = sub.add_parser("info", help="summarise a result directory")
    p_info.add_argument("-r", "--result", default=None)
    _ = p_info

    p_ply = sub.add_parser("ply-info", help="inspect a point cloud file")
    p_ply.add_argument("path")
    return ap


def _default_result(path: str | None) -> str:
    if path:
        return os.path.abspath(path)
    matches = sorted(glob.glob(os.path.join("results", "*", "scene", "scene.json")))
    if not matches:
        raise SystemExit("no result found - run `lava-entity run -c <config>` first")
    scene = os.path.dirname(matches[-1])
    return os.path.abspath(os.path.dirname(scene))


def _db(result: str) -> str:
    return os.path.join(result, "lava_entities.sqlite")


def cmd_run(args) -> int:
    from .config import Config
    from .pipeline import run

    overrides = {}
    for item in args.set:
        key, _, value = item.partition("=")
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError:
            parsed = value
        overrides[key] = parsed
    if args.out:
        overrides["output.dir"] = args.out
    cfg = Config.load(args.config, overrides)
    if args.no_cloud:
        cfg.output.write_cloud = False
    metrics = run(cfg)
    print(json.dumps(metrics["entities"], ensure_ascii=False, indent=1))
    return 0


def cmd_serve(args) -> int:
    from .server import serve

    result = _default_result(args.result)
    serve(result, host=args.host, port=args.port, open_browser=not args.no_browser)
    return 0


def cmd_query(args) -> int:
    result = _default_result(args.result)
    con = sqlite3.connect(f"file:{_db(result)}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    if args.sql:
        sql = args.sql.strip().rstrip(";")
        if not sql.lower().startswith(("select", "with")):
            raise SystemExit("only SELECT statements are allowed")
        rows = con.execute(sql).fetchall()
    else:
        where, params = [], []
        if args.cls:
            where.append("cls = ?")
            params.append(args.cls.upper())
        if args.min_area is not None:
            where.append("area_m2 >= ?")
            params.append(args.min_area)
        if args.min_depth is not None:
            where.append("depth_m >= ?")
            params.append(args.min_depth)
        sql = "SELECT * FROM entities"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += f" ORDER BY {args.order} LIMIT ?"
        params.append(args.limit)
        rows = con.execute(sql, params).fetchall()
    if not rows:
        print("no rows")
        return 0
    cols = list(rows[0].keys())
    show = [c for c in cols if c not in {"geometry_wkt"}] if "geometry_wkt" in cols else cols
    show = show[:12]
    widths = {c: max(len(c), max(len(str(r[c])) for r in rows)) for c in show}
    print("  ".join(c.ljust(widths[c]) for c in show))
    print("  ".join("-" * widths[c] for c in show))
    for r in rows:
        print("  ".join(str(r[c]).ljust(widths[c]) for c in show))
    print(f"\n{len(rows)} row(s)")
    return 0


def cmd_classes(_args) -> int:
    print(f"{'idx':<4}{'code':<6}{'name_cn':<12}{'name_en':<26}{'min_m2':>7}  evidence")
    for s in CLASSES:
        print(f"{s.idx:<4}{s.code:<6}{s.name_cn:<12}{s.name_en:<26}{s.min_area:>7.2f}  {s.evidence}")
    return 0


def cmd_config(_args) -> int:
    from .config import Config

    print(json.dumps(Config().dump(), ensure_ascii=False, indent=2))
    return 0


def cmd_info(args) -> int:
    result = _default_result(args.result)
    with open(os.path.join(result, "metrics.json"), encoding="utf-8") as fh:
        m = json.load(fh)
    print(f"site      : {m['site']} ({m.get('input', {}).get('kind')})")
    print(f"points    : {m['points'].get('n_points')}")
    print(f"surface   : {m['surface']['domain_m2']} m2 @ {m['surface']['cell_size']} m")
    e = m["entities"]
    print(f"entities  : {e['n']} covering {e['covered_m2']} m2 ({e['covered_share']}%)")
    print(f"relations : {e['n_relations']}")
    print("by class  :")
    for spec in CLASSES[1:]:
        n = e["by_class"].get(spec.code, 0)
        if n:
            print(f"   {spec.code} {spec.name_cn:<8} {n:>3}")
    print(f"runtime   : {m['runtime_s']} s")
    print("files     :")
    for f in sorted(os.listdir(result)):
        p = os.path.join(result, f)
        if os.path.isfile(p):
            print(f"   {f:<28}{os.path.getsize(p) / 1024:>9.1f} KB")
    return 0


def cmd_evaluate(args) -> int:
    from .evaluate import run as evaluate

    result = _default_result(args.result)
    scales = tuple(float(s) for s in args.scales.split(",") if s.strip())
    out = evaluate(result, scales=scales, mode=args.mode)

    cons = out["surface_consistency"]
    print(f"\nsurface consistency  n={cons.get('n')}  bias={cons.get('bias_m')} m  "
          f"MAD={cons.get('mad_m')} m  RMS={cons.get('rms_m')} m  P95={cons.get('p95_m')} m")
    print(f"\nthreshold perturbation ({out['mode']})")
    for row in out["threshold_perturbation"]:
        label = row.get("parameter", "all thresholds")
        print(f"  {label:<30} x{row['scale']:.2f}  mean IoU {row['mean_iou']}  "
              f"min {row['min_iou']}")
    s = out["summary"]
    print(f"\nsummary: {s}")
    return 0


def cmd_ply_info(args) -> int:
    from .plyio import main as ply_main

    return ply_main([args.path])


def main(argv=None) -> int:
    # Windows consoles default to a legacy code page; keep Chinese output safe
    # even when stdout is redirected to a file or a pipe.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    handlers = {"run": cmd_run, "serve": cmd_serve, "query": cmd_query,
                "classes": cmd_classes, "config": cmd_config, "evaluate": cmd_evaluate,
                "info": cmd_info, "ply-info": cmd_ply_info}
    try:
        return handlers[args.cmd](args)
    except KeyboardInterrupt:
        print("\ninterrupted")
        return 130
    except (ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
