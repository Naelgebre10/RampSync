import json
import tempfile
import time

import pytest

import etl
import feed_sim
import hosted
import server
import trips
from config.loader import load_assumptions
from db import connect


@pytest.fixture(autouse=True)
def scratch(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    return tmp_path


def call(path, query=""):
    seen = {}

    def start_response(status, headers):
        seen["status"], seen["headers"] = status, dict(headers)

    body = b"".join(server.app({"PATH_INFO": path, "QUERY_STRING": query, "REQUEST_METHOD": "GET"}, start_response))
    return seen["status"], seen["headers"], body


def rows(db):
    conn = connect(db)
    try:
        return [tuple(r) for r in conn.execute("SELECT flight_key, est_dep, est_arr FROM flights ORDER BY 1")]
    finally:
        conn.close()


def test_the_host_can_find_a_top_level_app():
    assert callable(server.app)


def test_the_same_moment_always_gives_the_same_flights(scratch):
    first = rows(hosted.ensure_data(now=600.0))
    for old in (scratch / "rampsync").glob("*"):
        old.unlink()
    assert rows(hosted.ensure_data(now=600.0)) == first


def test_the_very_first_moment_does_not_hang_and_loads_the_flights():
    assert len(rows(hosted.ensure_data(now=0.0))) == 20


def test_different_moments_give_different_delays():
    a = rows(hosted.ensure_data(now=6 * 20.0))
    b = rows(hosted.ensure_data(now=6 * 150.0))
    assert a != b


def test_a_second_visit_in_the_same_moment_reuses_the_data(scratch):
    path = hosted.ensure_data(now=1200.0)
    stamp = (scratch / "rampsync").joinpath(path.split("/")[-1].split("\\")[-1]).stat().st_mtime
    assert hosted.ensure_data(now=1203.0) == path
    assert (scratch / "rampsync").joinpath(path.split("/")[-1].split("\\")[-1]).stat().st_mtime == stamp


def test_older_moments_are_tidied_away(scratch):
    for step in (10, 11, 12, 13):
        hosted.ensure_data(now=step * 6.0)
    names = {p.name for p in (scratch / "rampsync").glob("*")}
    assert not any(n.endswith("_10.db") or n.endswith("_11.db") for n in names)
    assert "flights_13.db" in names


def test_the_app_serves_the_page():
    status, headers, body = call("/")
    assert status.startswith("200") and b"RampSync" in body and headers["Content-Type"].startswith("text/html")


def test_the_app_answers_the_snapshot_in_one_visit():
    status, _, body = call("/api/snapshot", "origin=NBO&dest=BKK")
    data = json.loads(body)
    assert status.startswith("200")
    assert {"recent", "airports", "trips", "analytics", "status"} <= set(data)
    assert len(data["trips"]) >= 2 and "NBO" in data["airports"]
    assert data["analytics"]["flights"] and data["analytics"]["connections"]


def test_the_app_gives_a_clean_404_for_other_addresses():
    status, _, _ = call("/nothing-here")
    assert status.startswith("404")


def test_analytics_lists_each_flight_and_connection_once():
    cfg = load_assumptions("config/assumptions.yaml")
    conn = connect(hosted.ensure_data(now=900.0))
    out = trips.api_analytics(conn, cfg)
    nos = [f["flight_no"] for f in out["flights"]]
    pairs = [(c["in_flight"], c["out_flight"]) for c in out["connections"]]
    assert len(nos) == len(set(nos)) and len(pairs) == len(set(pairs))
    assert {"flight_no", "origin", "dest", "sched_dep", "sched_arr", "dep", "arr"} <= set(out["flights"][0])
    assert "_rows" not in out["connections"][0] and "p_miss" in out["connections"][0]
    assert len(nos) <= 20
    json.dumps(out)


def test_delays_stay_realistic_over_a_long_run(tmp_path):
    events = tmp_path / "long.jsonl"
    feed_sim.run(str(events), seed=2, rounds=400, interval=0, run_id="L")
    conn = connect(str(tmp_path / "long.db"))
    etl.process_file(conn, events)
    late = [round(trips._minutes(r["est_arr"]) - trips._minutes(r["sched_arr"]))
            for r in conn.execute("SELECT est_arr, sched_arr FROM flights WHERE est_arr IS NOT NULL")]
    assert late and max(late) <= 90 and min(late) >= -10
    assert sum(late) / len(late) < 45


def test_rebuilding_the_busiest_moment_is_quick():
    start = time.time()
    hosted.ensure_data(now=6 * 499.0)
    assert time.time() - start < 3
