import json
import re
import threading
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import etl
import feed_sim
import server
import trips
from config.loader import load_assumptions
from db import connect


@pytest.fixture(scope="module")
def cfg():
    return load_assumptions("config/assumptions.yaml")


def fl(no, origin, dest, dep, arr, dep_stand="contact", arr_stand="contact", key=None):
    """A flight dict like load_flights makes (times are minutes)."""
    return {"flight_key": key or no, "flight_no": no, "origin": origin, "dest": dest,
            "dep_stand": dep_stand, "arr_stand": arr_stand, "t_sched_dep": dep, "t_sched_arr": arr,
            "t_dep": dep, "t_arr": arr}


NET = [
    fl("F1", "AAA", "HUB", 0, 60),
    fl("F2", "HUB", "BBB", 120, 240),     # 60 min after F1 lands: connects
    fl("F3", "BBB", "CCC", 300, 360),     # 60 min after F2 lands: connects
    fl("F4", "HUB", "DDD", 70, 130),      # only 10 min: too short
    fl("F5", "HUB", "EEE", 720, 800),     # 660 min: too long
    fl("F6", "HUB", "AAA", 120, 200),     # goes back where we started
]


def test_one_stop_and_two_stop_trips_are_found():
    routes = sorted(" ".join([t[0]["origin"]] + [f["dest"] for f in t]) for t in trips.build_itineraries(NET, "AAA"))
    assert routes == ["AAA HUB BBB", "AAA HUB BBB CCC"]


def test_destination_filter_keeps_only_trips_that_end_there():
    found = trips.build_itineraries(NET, "AAA", "CCC")
    assert [len(t) for t in found] == [3]


def test_stage_minutes_and_minutes_left_are_worked_out_correctly(cfg):
    f_in = fl("A1", "XXX", "HUB", 0, 1000, arr_stand="remote")
    f_out = fl("A2", "HUB", "YYY", 1072, 1200, dep_stand="contact")
    c = trips.analyse_connection(cfg, f_in, f_out)
    assert [round(s["left_start"]) for s in c["stages"]] == [57, 43, 29, 20, 15]
    assert round(c["stages"][-1]["left_end"]) == 7
    assert (c["door"], c["spare"], c["verdict"]) == (1057, 7, "tight")
    assert [s["likely"] for s in c["stages"]] == [14, 14, 9, 5, 8]


def test_unknown_stands_are_reported_as_assumed(cfg):
    c = trips.analyse_connection(cfg, fl("A", "X", "H", 0, 1000, arr_stand="unknown"), fl("B", "H", "Y", 1200, 1300))
    assert c["assumed"] == ["inbound stand"]


def test_a_later_landing_raises_the_chance_of_missing(cfg):
    out = fl("B", "H", "Y", 1090, 1200)
    early = trips.analyse_connection(cfg, fl("A", "X", "H", 0, 1000), out)["p_miss"]
    late = trips.analyse_connection(cfg, fl("A", "X", "H", 0, 1020), out)["p_miss"]
    assert late > early


def test_generated_bags_are_repeatable_and_add_up(cfg):
    legs = [NET[0], NET[1], NET[2]]
    a, b = trips.analyse_trip(cfg, legs), trips.analyse_trip(cfg, legs)
    assert a == b
    assert len(a["bags"]) == 40 and a["sample_reach_final"] == a["bags"].count("made")
    assert set(a["bags"]) <= {"made", "missed_1", "missed_2"}


def test_expected_bags_reaching_the_end_follow_both_connections(cfg):
    t = trips.analyse_trip(cfg, [NET[0], NET[1], NET[2]])
    p1, p2 = (c["p_miss"] for c in t["connections"])
    assert t["expected_reach_final"] == pytest.approx(40 * (1 - p1) * (1 - p2))


def test_a_hopeless_connection_loses_every_bag_and_an_easy_one_loses_none(cfg):
    hopeless = trips.analyse_trip(cfg, [fl("A", "X", "H", 0, 1000), fl("B", "H", "Y", 1010, 1100)])
    easy = trips.analyse_trip(cfg, [fl("A", "X", "H", 0, 1000), fl("B", "H", "Y", 1400, 1500)])
    assert set(hopeless["bags"]) == {"missed_1"} and hopeless["expected_reach_final"] < 0.01
    assert set(easy["bags"]) == {"made"} and easy["expected_reach_final"] == pytest.approx(40)


def _loaded_db(tmp_path, rounds=20):
    events, db = tmp_path / "e.jsonl", str(tmp_path / "f.db")
    feed_sim.run(str(events), seed=3, rounds=rounds, interval=0, run_id="T")
    conn = connect(db)
    etl.process_file(conn, events)
    return conn, db, events


def test_the_simulated_feed_through_the_etl_fills_sql_with_20_flights(tmp_path, cfg):
    conn, _, _ = _loaded_db(tmp_path)
    assert conn.execute("SELECT COUNT(*) FROM flights").fetchone()[0] == 20
    assert etl.status(conn)["rejected"] == 3
    found = trips.api_trips(conn, cfg, "NBO", "BKK")
    assert {t["stops"] for t in found} == {1, 2}


def test_the_feed_is_repeatable_apart_from_the_clock(tmp_path):
    def shape(name):
        p = tmp_path / name
        feed_sim.run(str(p), seed=5, rounds=10, interval=0, run_id="R")
        rows = []
        for line in p.read_text(encoding="utf-8").splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                rows.append(("broken", len(line)))
                continue
            rows.append((d["type"], d["flight_no"], d.get("est_arr")))
        return rows
    assert shape("a.jsonl") == shape("b.jsonl")


def test_the_website_answers_from_sql(tmp_path, cfg):
    _, db, _ = _loaded_db(tmp_path)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(db, cfg))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        get = lambda path: urllib.request.urlopen(base + path).read().decode("utf-8")
        assert "RampSync" in get("/")
        assert json.loads(get("/api/status"))["flights"] == 20
        assert "NBO" in json.loads(get("/api/airports"))
        assert len(json.loads(get("/api/trips?origin=NBO&dest=BKK"))) >= 2
        with pytest.raises(urllib.error.HTTPError):
            get("/nothing-here")
    finally:
        httpd.shutdown()


def test_the_website_code_only_reads_sql_never_the_feed_or_the_truth():
    for name in ("trips.py", "server.py"):
        source = Path(name).read_text(encoding="utf-8")
        assert not re.search(r"^\s*(import|from)\s+(feed_sim|airport|observation)\b", source, re.M), name
