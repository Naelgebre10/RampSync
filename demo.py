"""Starts everything in one window: the simulated feed, the streaming ETL and the website.

    python demo.py            then open http://127.0.0.1:8000
    python demo.py --fresh    delete old data first
"""
import argparse
import os
import threading
from pathlib import Path

import etl
import feed_sim
import server

ap = argparse.ArgumentParser()
ap.add_argument("--fresh", action="store_true")
ap.add_argument("--port", type=int, default=8000)
a = ap.parse_args()

events, db = "data/flight_events.jsonl", "data/flights.db"
if a.fresh:
    for p in (events, db):
        Path(p).unlink(missing_ok=True)

threading.Thread(target=feed_sim.run, args=(events,), kwargs={"interval": 2.0}, daemon=True).start()
threading.Thread(target=etl.run, args=(events, db), kwargs={"poll": 1.0, "quiet": True}, daemon=True).start()
try:
    server.serve(db, int(os.environ.get('PORT', a.port)), '0.0.0.0' if os.environ.get('PORT') else '127.0.0.1')
except KeyboardInterrupt:
    print("stopped")
