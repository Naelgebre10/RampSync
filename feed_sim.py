"""A simulated live flight feed (stand-in until a real flight-data source is connected).

It appends one JSON event per line to a file, forever or for N rounds:
  SCHEDULE  a flight is published (all 23 flights first)
  ESTIMATE  new estimated times, so delays move over time
It also repeats a few lines and writes a few broken ones, like a real feed.
The flights are MADE UP. Replace this file with a real source later.

Run:  python feed_sim.py                (until Ctrl+C)
      python feed_sim.py --rounds 20 --interval 0
"""
import argparse
import json
import random
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

# (flight, from, to, departs UTC, minutes in the air, departure stand, arrival stand)
CORE = [
    ("ET9001", "NBO", "ADD", "05:30", 110, "unknown", "remote"),
    ("ET9002", "LOS", "ADD", "02:30", 280, "unknown", "contact"),
    ("ET9003", "KGL", "ADD", "06:30", 125, "unknown", "remote"),
    ("ET9004", "DAR", "ADD", "06:40", 165, "unknown", "contact"),
    ("ET9005", "JUB", "ADD", "06:10", 85, "unknown", "remote"),
    ("ET9010", "ADD", "DXB", "09:00", 210, "contact", "unknown"),
    ("ET9011", "ADD", "JNB", "09:25", 315, "remote", "unknown"),
    ("ET9012", "ADD", "FRA", "09:45", 375, "contact", "unknown"),
    ("ET9013", "ADD", "BOM", "10:10", 300, "remote", "unknown"),
    ("ET9014", "ADD", "CAN", "10:40", 520, "contact", "unknown"),
    ("ET9015", "ADD", "LHR", "11:20", 410, "remote", "unknown"),
    ("ET9016", "ADD", "BKK", "12:00", 465, "contact", "unknown"),
    ("ET9020", "DXB", "BKK", "15:00", 345, "unknown", "unknown"),
    ("ET9021", "JNB", "CPT", "17:00", 120, "unknown", "unknown"),
    ("ET9022", "FRA", "IAD", "17:30", 560, "unknown", "unknown"),
    ("ET9023", "BOM", "BKK", "18:00", 280, "unknown", "unknown"),
    ("ET9024", "LHR", "JFK", "19:30", 450, "unknown", "unknown"),
]
# Published after the first 17. The first three fit under the 20-flight cap, the last three do not.
EXTRA = [
    ("ET9030", "ADD", "NBO", "09:10", 110, "contact", "unknown"),
    ("ET9031", "ADD", "KGL", "09:30", 125, "contact", "unknown"),
    ("ET9032", "ADD", "LOS", "10:00", 280, "remote", "unknown"),
    ("ET9033", "DXB", "DEL", "14:00", 210, "unknown", "unknown"),
    ("ET9034", "FRA", "JFK", "18:00", 500, "unknown", "unknown"),
    ("ET9035", "BKK", "SIN", "23:00", 150, "unknown", "unknown"),
]


def _iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def run(path, seed=1, rounds=0, interval=1.0, mess=True, day=None, run_id=None):
    rng = random.Random(seed)
    day = day or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    base = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    run_id = run_id or str(int(time.time()))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    counter = [0]
    flights = {}

    out = open(path, "a", encoding="utf-8")

    def emit(payload):
        counter[0] += 1
        payload = {"event_id": f"E{run_id}-{counter[0]:06d}", "event_time": _iso(datetime.now(timezone.utc)), **payload}
        line = json.dumps(payload)
        out.write(line + "\n")
        out.flush()
        if mess and rng.random() < 0.03:   # the sender repeats itself
            out.write(line + "\n")
            out.flush()
        if mess and rng.random() < 0.02:   # a broken line
            out.write(line[: rng.randint(10, max(11, len(line) - 5))] + "\n")
            out.flush()

    for no, origin, dest, hhmm, minutes, dep_stand, arr_stand in CORE + EXTRA:
        h, m = hhmm.split(":")
        dep = base + timedelta(hours=int(h), minutes=int(m))
        arr = dep + timedelta(minutes=minutes)
        usual = rng.triangular(-5, 40, 5)
        flights[no] = {"dep": dep, "arr": arr, "delay": usual, "base": usual}
        emit({"type": "SCHEDULE", "flight_no": no, "flight_date": day, "origin": origin, "dest": dest,
              "sched_dep": _iso(dep), "sched_arr": _iso(arr), "dep_stand": dep_stand, "arr_stand": arr_stand})
        if interval:
            time.sleep(interval / 5)

    n = 0
    try:
        while rounds == 0 or n < rounds:
            n += 1
            for no in rng.sample(sorted(flights), 4):
                f = flights[no]
                f["delay"] = max(-10, min(90, f["base"] + 0.75 * (f["delay"] - f["base"]) + rng.uniform(-10, 12)))
                d = timedelta(minutes=round(f["delay"]))
                emit({"type": "ESTIMATE", "flight_no": no, "flight_date": day,
                      "est_dep": _iso(f["dep"] + d), "est_arr": _iso(f["arr"] + d)})
            if interval:
                time.sleep(interval)
    finally:
        out.close()
    return counter[0]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--path", default="data/flight_events.jsonl")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--rounds", type=int, default=0, help="0 means keep going")
    ap.add_argument("--interval", type=float, default=2.0)
    a = ap.parse_args()
    try:
        run(a.path, a.seed, a.rounds, a.interval)
    except KeyboardInterrupt:
        print("feed stopped")
