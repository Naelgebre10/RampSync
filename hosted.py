"""Data for a hosted site that has no background program and keeps no files between visits
(for example Vercel).

Instead of a feed that keeps running, every visit gets the same pretend feed REBUILT up to the
current moment: one "round" of flight updates every 6 seconds, and the same moment always gives
the same flights. The streaming ETL then loads that into SQL exactly as before.
"""
import tempfile
import threading
import time
from pathlib import Path

import etl
import feed_sim
from db import connect

ROUND_SECONDS = 6
CYCLE_ROUNDS = 500   # the pretend day repeats every 50 minutes
_lock = threading.Lock()


def current_round(now=None):
    return int((time.time() if now is None else now) // ROUND_SECONDS) % CYCLE_ROUNDS


def data_paths(rnd):
    base = Path(tempfile.gettempdir()) / "rampsync"
    return base / f"events_{rnd}.jsonl", base / f"flights_{rnd}.db"


def ensure_data(now=None):
    """Return the path of a SQL database that matches this moment, building it if needed."""
    rnd = current_round(now)
    events, db = data_paths(rnd)
    with _lock:
        if db.exists():
            return str(db)
        events.parent.mkdir(parents=True, exist_ok=True)
        events.unlink(missing_ok=True)
        building = db.with_suffix(".building")
        building.unlink(missing_ok=True)
        feed_sim.run(str(events), seed=1, rounds=rnd + 1, interval=0, run_id="V")
        conn = connect(str(building))
        etl.process_file(conn, events)
        conn.close()
        building.replace(db)          # appears all at once, never half built
        for old in db.parent.glob("*"):   # tidy up older rounds
            if old.stem.split("_")[-1] not in (str(rnd), str((rnd - 1) % CYCLE_ROUNDS)):
                old.unlink(missing_ok=True)
    return str(db)
