"""Local viewer server: static assets + a small read-only REST API over SQLite.

Only the standard library is used, so ``lava-entity serve`` works on a machine
with nothing but numpy installed.
"""
from __future__ import annotations

import json
import mimetypes
import os
import sqlite3
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
MIME = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
        ".html": "text/html; charset=utf-8", ".json": "application/json; charset=utf-8",
        ".bin": "application/octet-stream", ".png": "image/png", ".geojson":
        "application/geo+json", ".csv": "text/csv; charset=utf-8"}

SQL_FORBIDDEN = ("insert", "update", "delete", "drop", "alter", "attach", "pragma", "create")


def _safe_join(root: str, rel: str) -> str | None:
    root = os.path.realpath(root)
    target = os.path.realpath(os.path.join(root, rel.lstrip("/\\")))
    if target == root or target.startswith(root + os.sep):
        return target
    return None


class Handler(BaseHTTPRequestHandler):
    server_version = "lava-entity/0.1"
    result_dir = ""
    db_path = ""

    # ------------------------------------------------------------------ http
    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path.startswith("/api/"):
                self._api(path[5:], parse_qs(parsed.query))
            elif path.startswith("/scene/"):
                self._file(os.path.join(self.result_dir, "scene"), path[len("/scene/"):])
            else:
                self._file(WEB_DIR, "index.html" if path in ("/", "") else path[1:])
        except BrokenPipeError:
            pass
        except Exception as exc:  # pragma: no cover - defensive
            self._json({"error": str(exc)}, status=500)

    def log_message(self, fmt, *args):
        if not os.environ.get("LAVA_QUIET"):
            super().log_message(fmt, *args)

    # --------------------------------------------------------------- helpers
    def _json(self, payload, status=200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _file(self, root, rel):
        target = _safe_join(root, rel)
        if not target or not os.path.isfile(target):
            self.send_error(404, f"not found: {rel}")
            return
        size = os.path.getsize(target)
        self.send_response(200)
        self.send_header("Content-Type", MIME.get(os.path.splitext(target)[1].lower())
                         or mimetypes.guess_type(target)[0] or "application/octet-stream")
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "max-age=60")
        self.end_headers()
        with open(target, "rb") as fh:
            while chunk := fh.read(1 << 20):
                self.wfile.write(chunk)

    def _con(self):
        con = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        return con

    def _query(self, sql: str, params=(), limit: int | None = None) -> list[dict]:
        """Run one read-only query and always release the file handle."""
        con = self._con()
        try:
            cur = con.execute(sql, params)
            rows = cur.fetchmany(limit) if limit else cur.fetchall()
            return [dict(r) for r in rows]
        finally:
            con.close()

    # ------------------------------------------------------------------- api
    def _api(self, route, qs):
        if route == "scene":
            target = os.path.join(self.result_dir, "scene", "scene.json")
            with open(target, encoding="utf-8") as fh:
                self._json(json.load(fh))
            return

        if route == "classes":
            self._json({"classes": self._query("SELECT * FROM class_summary")})
            return

        if route == "summary":
            ent = self._query("SELECT COUNT(*) n, ROUND(SUM(area_m2),2) area FROM entities")[0]
            rel = self._query("SELECT COUNT(*) n FROM relations")[0]
            top = self._query("SELECT code, cls, area_m2 FROM entities "
                              "ORDER BY area_m2 DESC LIMIT 5")
            self._json({"entities": ent["n"], "area_m2": ent["area"],
                        "relations": rel["n"], "largest": top})
            return

        if route == "entities":
            sql = ("SELECT id, code, cls, name_cn, area_m2, depth_m, height_m, volume_m3, "
                   "width_depth_ratio, form, slope_deg, roughness_m, quality, cx, cy "
                   "FROM entities")
            where, params = [], []
            if cls := qs.get("cls", [None])[0]:
                where.append("cls = ?")
                params.append(cls.upper())
            if v := qs.get("min_area", [None])[0]:
                where.append("area_m2 >= ?")
                params.append(float(v))
            if v := qs.get("min_depth", [None])[0]:
                where.append("depth_m >= ?")
                params.append(float(v))
            if where:
                sql += " WHERE " + " AND ".join(where)
            order = qs.get("order", ["area_m2 DESC"])[0]
            if order not in {"area_m2 DESC", "area_m2 ASC", "depth_m DESC",
                             "code ASC", "volume_m3 DESC"}:
                order = "area_m2 DESC"
            sql += f" ORDER BY {order} LIMIT ?"
            params.append(int(qs.get("limit", ["200"])[0]))
            rows = self._query(sql, params)
            self._json({"count": len(rows), "entities": rows})
            return

        if route.startswith("entities/"):
            eid = int(route.split("/")[1])
            rows = self._query("SELECT * FROM entities WHERE id = ?", (eid,))
            if not rows:
                self._json({"error": "no such entity"}, 404)
                return
            out = rows[0]
            out.pop("geometry_wkt", None)
            out["relations"] = self._query(
                "SELECT src_code, relation, relation_zh, dst_code FROM relations "
                "WHERE src_id = ? OR dst_id = ?", (eid, eid))
            self._json(out)
            return

        if route == "sql":
            sql = (qs.get("q", [""])[0]).strip().rstrip(";")
            low = sql.lower()
            if not low.startswith(("select", "with")) or any(k in low for k in SQL_FORBIDDEN):
                self._json({"error": "only SELECT statements are allowed"}, 400)
                return
            rows = self._query(sql, limit=500)
            self._json({"count": len(rows), "rows": rows})
            return

        if route == "geojson":
            target = os.path.join(self.result_dir, "entities.geojson")
            if os.path.isfile(target):
                with open(target, encoding="utf-8") as fh:
                    self._file_raw(fh.read().encode("utf-8"), "application/geo+json")
            else:
                self._json({"error": "entities.geojson not exported"}, 404)
            return

        self._json({"error": f"unknown endpoint /api/{route}"}, 404)

    def _file_raw(self, body, ctype):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def serve(result_dir: str, host: str = "127.0.0.1", port: int = 8765,
          open_browser: bool = True) -> None:
    result_dir = os.path.abspath(result_dir)
    scene_json = os.path.join(result_dir, "scene", "scene.json")
    if not os.path.isfile(scene_json):
        raise FileNotFoundError(
            f"{scene_json} not found - run `lava-entity run` first")
    db = os.path.join(result_dir, "lava_entities.sqlite")
    if not os.path.isfile(db):
        raise FileNotFoundError(f"{db} not found - run `lava-entity run` first")

    Handler.result_dir = result_dir
    Handler.db_path = db
    httpd = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{port}/"
    print(f"lava-entity viewer  ->  {url}")
    print(f"  result   : {result_dir}")
    print(f"  api      : {url}api/summary")
    print("  Ctrl+C to stop")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        httpd.server_close()
