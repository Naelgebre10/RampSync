"""The SQL database (SQLite: real SQL, one file, nothing to install)."""
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS raw_events(      -- every accepted event, kept as received
  event_id TEXT PRIMARY KEY, flight_key TEXT NOT NULL, type TEXT NOT NULL,
  event_time TEXT NOT NULL, payload TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS ix_raw_flight ON raw_events(flight_key);
CREATE TABLE IF NOT EXISTS flights(         -- the clean, current picture of each flight
  flight_key TEXT PRIMARY KEY, flight_no TEXT, flight_date TEXT, origin TEXT, dest TEXT,
  sched_dep TEXT, sched_arr TEXT, est_dep TEXT, est_arr TEXT, act_dep TEXT, act_arr TEXT,
  dep_stand TEXT, arr_stand TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS dead_letters(    -- lines we refused, with the reason
  id INTEGER PRIMARY KEY AUTOINCREMENT, line TEXT, reason TEXT);
CREATE TABLE IF NOT EXISTS etl_state(       -- how far we have read the stream
  path TEXT PRIMARY KEY, offset INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS counters(
  name TEXT PRIMARY KEY, value INTEGER NOT NULL);
"""


def connect(path):
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn
