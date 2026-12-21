"""The website. It reads ONLY from the SQL database.

Local:   python server.py   (or python demo.py)   then open http://127.0.0.1:8000
Hosted:  Vercel loads the `app` below, which rebuilds the pretend feed on each visit (see hosted.py)
"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import etl
import trips
from config.loader import load_assumptions
from db import connect

BASE = Path(__file__).resolve().parent
ASSET_TYPES = {".png": "image/png", ".svg": "image/svg+xml", ".jpg": "image/jpeg",
               ".jpeg": "image/jpeg", ".webp": "image/webp", ".ico": "image/x-icon"}


def respond(path, query, db_path, cfg, web):
    """Work out the answer for one address. Returns (status code, body bytes, content type)."""
    web = Path(web)
    if path == "/":
        return 200, (web / "index.html").read_bytes(), "text/html; charset=utf-8"
    if path.startswith("/assets/"):   # logo and other pictures
        name = path[len("/assets/"):]
        file = web / name
        if name != Path(name).name or file.suffix.lower() not in ASSET_TYPES or not file.is_file():
            return 404, b"not found", "text/plain"
        return 200, file.read_bytes(), ASSET_TYPES[file.suffix.lower()]
    origin = query.get("origin", [""])[0].upper()
    dest = query.get("dest", [""])[0].upper()
    conn = connect(db_path)
    try:
        if path == "/api/snapshot":     # everything the page needs, in one visit
            out = {"recent": etl.recent(conn), "airports": trips.api_airports(conn),
                   "trips": trips.api_trips(conn, cfg, origin, dest),
                   "analytics": trips.api_analytics(conn, cfg), "status": etl.status(conn)}
        elif path == "/api/status":
            out = etl.status(conn)
        elif path == "/api/logo":
            found = next((n for n in ("logo.svg", "logo.png", "logo.webp", "logo.jpg") if (web / n).is_file()), None)
            out = {"url": "/assets/" + found if found else None}
        elif path == "/api/recent":
            out = etl.recent(conn)
        elif path == "/api/airports":
            out = trips.api_airports(conn)
        elif path == "/api/trips":
            out = trips.api_trips(conn, cfg, origin, dest)
        else:
            return 404, b"not found", "text/plain"
    finally:
        conn.close()
    return 200, json.dumps(out).encode("utf-8"), "application/json"


def make_handler(db_path, cfg, web_dir="web"):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlparse(self.path)
            code, body, kind = respond(url.path, parse_qs(url.query), db_path, cfg, web_dir)
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    return Handler


def serve(db_path="data/flights.db", port=8000, host="127.0.0.1", config="config/assumptions.yaml"):
    cfg = load_assumptions(config)
    server = ThreadingHTTPServer((host, port), make_handler(db_path, cfg))
    print(f"Website: http://{host}:{port}   (Ctrl+C to stop)")
    server.serve_forever()


_cfg = {}


def app(environ, start_response):
    """The standard web entry point (WSGI) that a host such as Vercel runs for every visit."""
    import hosted
    if "cfg" not in _cfg:
        _cfg["cfg"] = load_assumptions(str(BASE / "config" / "assumptions.yaml"))
    db_path = hosted.ensure_data()
    code, body, kind = respond(environ.get("PATH_INFO") or "/", parse_qs(environ.get("QUERY_STRING", "")),
                               db_path, _cfg["cfg"], BASE / "web")
    start_response(f"{code} {'OK' if code == 200 else 'Not Found'}",
                   [("Content-Type", kind), ("Content-Length", str(len(body))), ("Cache-Control", "no-store")])
    return [body]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/flights.db")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    try:
        serve(a.db, a.port)
    except KeyboardInterrupt:
        print("server stopped")
