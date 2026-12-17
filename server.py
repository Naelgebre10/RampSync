"""The website. It reads ONLY from the SQL database.

Run:  python server.py        then open http://127.0.0.1:8000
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


ASSET_TYPES = {".png": "image/png", ".svg": "image/svg+xml", ".jpg": "image/jpeg",
               ".jpeg": "image/jpeg", ".webp": "image/webp", ".ico": "image/x-icon"}


def make_handler(db_path, cfg, web_dir="web"):
    web = Path(web_dir)
    page = web / "index.html"

    class Handler(BaseHTTPRequestHandler):
        def _send(self, code, body, kind):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            url = urlparse(self.path)
            q = parse_qs(url.query)
            if url.path == "/":
                return self._send(200, page.read_bytes(), "text/html; charset=utf-8")
            if url.path.startswith("/assets/"):   # logo and other pictures
                name = url.path[len("/assets/"):]
                path = web / name
                if name != Path(name).name or path.suffix.lower() not in ASSET_TYPES or not path.is_file():
                    return self._send(404, "not found", "text/plain")
                return self._send(200, path.read_bytes(), ASSET_TYPES[path.suffix.lower()])
            conn = connect(db_path)
            try:
                if url.path == "/api/status":
                    out = etl.status(conn)
                elif url.path == "/api/logo":
                    found = next((n for n in ("logo.svg", "logo.png", "logo.webp", "logo.jpg") if (web / n).is_file()), None)
                    out = {"url": "/assets/" + found if found else None}
                elif url.path == "/api/recent":
                    out = etl.recent(conn)
                elif url.path == "/api/airports":
                    out = trips.api_airports(conn)
                elif url.path == "/api/trips":
                    out = trips.api_trips(conn, cfg, q.get("origin", [""])[0].upper(), q.get("dest", [""])[0].upper())
                else:
                    return self._send(404, "not found", "text/plain")
            finally:
                conn.close()
            self._send(200, json.dumps(out), "application/json")

        def log_message(self, *args):
            pass

    return Handler


def serve(db_path="data/flights.db", port=8000, host="127.0.0.1", config="config/assumptions.yaml"):
    cfg = load_assumptions(config)
    server = ThreadingHTTPServer((host, port), make_handler(db_path, cfg))
    print(f"Website: http://{host}:{port}   (Ctrl+C to stop)")
    server.serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/flights.db")
    ap.add_argument("--port", type=int, default=8000)
    a = ap.parse_args()
    try:
        serve(a.db, a.port)
    except KeyboardInterrupt:
        print("server stopped")
