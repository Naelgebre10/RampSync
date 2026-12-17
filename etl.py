"""Streaming ETL: reads flight events as they arrive and loads clean SQL.

  Extract   read new complete lines from the stream file (remembers where it stopped)
  Transform check every field, fix formats (times to UTC), quarantine bad lines
  Load      keep every accepted event, rebuild the flight row, cap at 20 flights

Run:  python etl.py            (keeps running, Ctrl+C to stop)
      python etl.py --once     (process what is there now, then stop)
"""
import argparse
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from db import connect

MAX_FLIGHTS = 20
STANDS = {"contact", "remote", "unknown"}
FLIGHT_NO = re.compile(r"^[A-Z0-9]{2}[0-9]{1,4}$")
AIRPORT = re.compile(r"^[A-Z]{3}$")
DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_FIELDS = ("est_dep", "est_arr", "act_dep", "act_arr")


def _time(value, name):
    """Return the time as UTC text like 2026-12-14T07:30:00Z, or raise ValueError."""
    if not isinstance(value, str):
        raise ValueError(f"{name} must be text")
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{name} is not a valid time")
    if t.tzinfo is None:
        raise ValueError(f"{name} has no timezone")
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_event(line):
    """Turn one text line into a clean event dict, or raise ValueError saying why not."""
    try:
        raw = json.loads(line)
    except ValueError:
        raise ValueError("not valid JSON")
    if not isinstance(raw, dict):
        raise ValueError("not a JSON object")

    kind = raw.get("type")
    if kind not in ("SCHEDULE", "ESTIMATE", "ACTUAL"):
        raise ValueError("unknown event type")
    event_id = raw.get("event_id")
    if not isinstance(event_id, str) or not event_id.strip() or len(event_id) > 64:
        raise ValueError("bad event_id")
    flight_no = str(raw.get("flight_no", "")).strip().upper()
    if not FLIGHT_NO.match(flight_no):
        raise ValueError("bad flight_no")
    flight_date = raw.get("flight_date")
    if not isinstance(flight_date, str) or not DATE.match(flight_date):
        raise ValueError("bad flight_date")

    ev = {"event_id": event_id.strip(), "type": kind,
          "event_time": _time(raw.get("event_time"), "event_time"),
          "flight_no": flight_no, "flight_date": flight_date}

    if kind == "SCHEDULE":
        origin = str(raw.get("origin", "")).strip().upper()
        dest = str(raw.get("dest", "")).strip().upper()
        if not (AIRPORT.match(origin) and AIRPORT.match(dest)):
            raise ValueError("bad airport code")
        if origin == dest:
            raise ValueError("origin equals destination")
        dep = _time(raw.get("sched_dep"), "sched_dep")
        arr = _time(raw.get("sched_arr"), "sched_arr")
        if arr <= dep:
            raise ValueError("arrives before it departs")
        dep_stand = str(raw.get("dep_stand", "unknown")).strip().lower()
        arr_stand = str(raw.get("arr_stand", "unknown")).strip().lower()
        if dep_stand not in STANDS or arr_stand not in STANDS:
            raise ValueError("bad stand type")
        ev.update(origin=origin, dest=dest, sched_dep=dep, sched_arr=arr,
                  dep_stand=dep_stand, arr_stand=arr_stand)
    else:
        names = ("est_dep", "est_arr") if kind == "ESTIMATE" else ("act_dep", "act_arr")
        found = {n: _time(raw[n], n) for n in names if raw.get(n) is not None}
        if not found:
            raise ValueError("no times given")
        ev.update(found)
    return ev


def _bump(conn, name, n=1):
    conn.execute("INSERT INTO counters(name, value) VALUES(?, ?) "
                 "ON CONFLICT(name) DO UPDATE SET value = value + ?", (name, n, n))


def _rebuild(conn, key):
    """Recompute one flight row from ALL its saved events, in event-time order.
    That makes the result independent of the order the events arrived in."""
    rows = conn.execute("SELECT payload FROM raw_events WHERE flight_key = ? "
                        "ORDER BY event_time, event_id", (key,)).fetchall()
    events = [json.loads(r["payload"]) for r in rows]
    schedules = [e for e in events if e["type"] == "SCHEDULE"]
    if not schedules:
        return False  # news about a flight we have no schedule for yet
    s = schedules[-1]
    row = {"flight_key": key, "flight_no": s["flight_no"], "flight_date": s["flight_date"],
           "origin": s["origin"], "dest": s["dest"], "sched_dep": s["sched_dep"],
           "sched_arr": s["sched_arr"], "est_dep": None, "est_arr": None,
           "act_dep": None, "act_arr": None, "dep_stand": s["dep_stand"],
           "arr_stand": s["arr_stand"], "updated_at": s["event_time"]}
    for e in events:
        if e["type"] == "SCHEDULE":
            continue
        for name in TIME_FIELDS:
            if name in e:
                row[name] = e[name]
        row["updated_at"] = max(row["updated_at"], e["event_time"])
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    conn.execute(f"INSERT OR REPLACE INTO flights({cols}) VALUES({marks})", list(row.values()))
    return True


def apply_event(conn, ev):
    """Load one clean event. Returns 'loaded', 'duplicate' or 'rejected'."""
    key = f"{ev['flight_no']}|{ev['flight_date']}"
    if ev["type"] == "SCHEDULE":
        known = conn.execute("SELECT 1 FROM flights WHERE flight_key = ?", (key,)).fetchone()
        count = conn.execute("SELECT COUNT(*) FROM flights").fetchone()[0]
        if not known and count >= MAX_FLIGHTS:
            conn.execute("INSERT INTO dead_letters(line, reason) VALUES(?, ?)",
                         (json.dumps(ev), f"capacity: already {MAX_FLIGHTS} flights loaded"))
            _bump(conn, "rejected")
            return "rejected"
    cur = conn.execute("INSERT OR IGNORE INTO raw_events(event_id, flight_key, type, event_time, payload) "
                       "VALUES(?, ?, ?, ?, ?)",
                       (ev["event_id"], key, ev["type"], ev["event_time"], json.dumps(ev)))
    if cur.rowcount == 0:
        _bump(conn, "duplicate")
        return "duplicate"
    _rebuild(conn, key)
    _bump(conn, "loaded")
    return "loaded"


def process_file(conn, path):
    """Read every NEW complete line in the stream file and load it. Returns counts."""
    stats = {"loaded": 0, "duplicate": 0, "rejected": 0, "dead": 0}
    p = Path(path)
    if not p.exists():
        return stats
    row = conn.execute("SELECT offset FROM etl_state WHERE path = ?", (str(path),)).fetchone()
    offset = row["offset"] if row else 0
    if p.stat().st_size < offset:  # the file was replaced: start again
        offset = 0
    with open(p, "rb") as f:
        f.seek(offset)
        data = f.read()
    end = data.rfind(b"\n")
    if end < 0:  # nothing complete yet; a half-written line waits for its newline
        return stats
    chunk = data[: end + 1]
    for raw in chunk.split(b"\n")[:-1]:
        line = raw.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        try:
            ev = parse_event(line)
        except ValueError as why:
            conn.execute("INSERT INTO dead_letters(line, reason) VALUES(?, ?)", (line[:500], str(why)))
            _bump(conn, "dead")
            stats["dead"] += 1
            continue
        stats[apply_event(conn, ev)] += 1
    conn.execute("INSERT INTO etl_state(path, offset) VALUES(?, ?) "
                 "ON CONFLICT(path) DO UPDATE SET offset = excluded.offset",
                 (str(path), offset + len(chunk)))
    conn.commit()
    return stats


def status(conn):
    """Numbers for the website's status bar."""
    counters = {r["name"]: r["value"] for r in conn.execute("SELECT name, value FROM counters")}
    last = conn.execute("SELECT MAX(updated_at) FROM flights").fetchone()[0]
    return {
        "flights": conn.execute("SELECT COUNT(*) FROM flights").fetchone()[0],
        "max_flights": MAX_FLIGHTS,
        "events": conn.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0],
        "loaded": counters.get("loaded", 0), "duplicates": counters.get("duplicate", 0),
        "rejected": counters.get("rejected", 0), "bad_lines": counters.get("dead", 0),
        "last_update": last,
    }


def recent(conn, n=8):
    """The newest events, for the website's live stream panel."""
    out = []
    rows = conn.execute("SELECT event_id, flight_key, type, event_time, payload FROM raw_events "
                        "WHERE flight_key IN (SELECT flight_key FROM flights) "
                        "ORDER BY event_time DESC, event_id DESC LIMIT ?", (n,)).fetchall()
    for r in rows:
        p = json.loads(r["payload"])
        f = conn.execute("SELECT origin, dest, sched_dep, sched_arr FROM flights WHERE flight_key = ?",
                         (r["flight_key"],)).fetchone()
        item = {"id": r["event_id"], "type": r["type"], "flight_no": p["flight_no"],
                "origin": f["origin"] if f else p.get("origin"), "dest": f["dest"] if f else p.get("dest"),
                "event_time": r["event_time"], "time": None, "delay_min": None}
        if r["type"] == "SCHEDULE":
            item["time"] = _minutes(p["sched_dep"])
        else:
            shown = p.get("est_arr") or p.get("act_arr")
            if shown:
                item["time"] = _minutes(shown)
                if f:
                    item["delay_min"] = round(_minutes(shown) - _minutes(f["sched_arr"]))
        out.append(item)
    return out


def _minutes(iso):
    return datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() / 60


def run(events_path, db_path, once=False, poll=1.0, quiet=False):
    conn = connect(db_path)
    try:
        while True:
            stats = process_file(conn, events_path)
            if any(stats.values()) and not quiet:
                print(f"ETL: {stats}")
            if once:
                return stats
            time.sleep(poll)
    finally:
        conn.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", default="data/flight_events.jsonl")
    ap.add_argument("--db", default="data/flights.db")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--poll", type=float, default=1.0)
    a = ap.parse_args()
    try:
        run(a.events, a.db, a.once, a.poll)
    except KeyboardInterrupt:
        print("ETL stopped")
