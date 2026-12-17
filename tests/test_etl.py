import json

import pytest

import etl
from db import connect


def ev(kind="SCHEDULE", n=1, no="ET1", **extra):
    base = {"event_id": f"E{n}", "type": kind, "event_time": "2026-12-14T04:00:00Z",
            "flight_no": no, "flight_date": "2026-12-14"}
    if kind == "SCHEDULE":
        base.update(origin="AAA", dest="BBB", sched_dep="2026-12-14T05:00:00Z",
                    sched_arr="2026-12-14T07:00:00Z", dep_stand="contact", arr_stand="remote")
    base.update(extra)
    return base


def write(path, *events, raw=()):
    with open(path, "a", encoding="utf-8") as f:
        for e in events:
            f.write(json.dumps(e) + "\n")
        for line in raw:
            f.write(line)


@pytest.fixture
def env(tmp_path):
    conn = connect(str(tmp_path / "t.db"))
    return conn, tmp_path / "events.jsonl"


def flight(conn, key="ET1|2026-12-14"):
    return conn.execute("SELECT * FROM flights WHERE flight_key = ?", (key,)).fetchone()


def test_a_valid_schedule_is_cleaned_and_times_become_utc():
    e = etl.parse_event(json.dumps(ev(flight_no=" et1 ", sched_dep="2026-12-14T08:00:00+03:00")))
    assert e["flight_no"] == "ET1" and e["sched_dep"] == "2026-12-14T05:00:00Z"


@pytest.mark.parametrize("line, reason", [
    ("{broken", "not valid JSON"),
    ("[1, 2]", "not a JSON object"),
    (json.dumps(ev(kind="BOARDING")), "unknown event type"),
    (json.dumps(ev(event_id="")), "bad event_id"),
    (json.dumps(ev(no="FLIGHT")), "bad flight_no"),
    (json.dumps(ev(flight_date="14/12/2026")), "bad flight_date"),
    (json.dumps(ev(origin="AB")), "bad airport code"),
    (json.dumps(ev(dest="AAA")), "origin equals destination"),
    (json.dumps(ev(sched_arr="2026-12-14T04:00:00Z")), "arrives before it departs"),
    (json.dumps(ev(sched_dep="2026-12-14T05:00:00")), "no timezone"),
    (json.dumps(ev(dep_stand="gate 5")), "bad stand type"),
    (json.dumps(ev(kind="ESTIMATE")), "no times given"),
])
def test_bad_events_are_rejected_with_a_reason(line, reason):
    with pytest.raises(ValueError, match=reason):
        etl.parse_event(line)


def test_schedule_then_estimate_builds_the_flight_row(env):
    conn, path = env
    write(path, ev(n=1), ev("ESTIMATE", n=2, est_arr="2026-12-14T07:20:00Z", est_dep="2026-12-14T05:20:00Z"))
    etl.process_file(conn, path)
    row = flight(conn)
    assert row["origin"] == "AAA" and row["est_arr"] == "2026-12-14T07:20:00Z"
    assert row["sched_arr"] == "2026-12-14T07:00:00Z"


def test_news_that_arrives_before_the_schedule_is_not_lost(env):
    conn, path = env
    write(path, ev("ESTIMATE", n=2, est_arr="2026-12-14T07:20:00Z"), ev(n=1))
    etl.process_file(conn, path)
    assert flight(conn)["est_arr"] == "2026-12-14T07:20:00Z"


def test_the_newest_event_time_wins_even_if_it_arrives_first(env):
    conn, path = env
    newer = ev("ESTIMATE", n=3, est_arr="2026-12-14T07:40:00Z", event_time="2026-12-14T04:30:00Z")
    older = ev("ESTIMATE", n=2, est_arr="2026-12-14T07:10:00Z", event_time="2026-12-14T04:10:00Z")
    write(path, ev(n=1), newer, older)
    etl.process_file(conn, path)
    assert flight(conn)["est_arr"] == "2026-12-14T07:40:00Z"


def test_a_repeated_event_counts_once(env):
    conn, path = env
    write(path, ev(n=1), ev(n=1))
    stats = etl.process_file(conn, path)
    assert stats["loaded"] == 1 and stats["duplicate"] == 1
    assert conn.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0] == 1


def test_replaying_the_whole_stream_changes_nothing(env):
    conn, path = env
    write(path, ev(n=1), ev("ESTIMATE", n=2, est_arr="2026-12-14T07:20:00Z"))
    etl.process_file(conn, path)
    before = [tuple(r) for r in conn.execute("SELECT * FROM flights")]
    conn.execute("DELETE FROM etl_state")
    etl.process_file(conn, path)
    assert [tuple(r) for r in conn.execute("SELECT * FROM flights")] == before


def test_never_more_than_20_flights(env):
    conn, path = env
    write(path, *[ev(n=i, no=f"ET{i}") for i in range(1, 23)])
    stats = etl.process_file(conn, path)
    assert conn.execute("SELECT COUNT(*) FROM flights").fetchone()[0] == 20
    assert stats["rejected"] == 2
    reasons = [r["reason"] for r in conn.execute("SELECT reason FROM dead_letters")]
    assert len(reasons) == 2 and all(r.startswith("capacity") for r in reasons)


def test_the_cap_does_not_block_updates_to_flights_already_loaded(env):
    conn, path = env
    write(path, *[ev(n=i, no=f"ET{i}") for i in range(1, 21)])
    etl.process_file(conn, path)
    write(path, ev("ESTIMATE", n=100, no="ET5", est_arr="2026-12-14T07:50:00Z"))
    etl.process_file(conn, path)
    assert flight(conn, "ET5|2026-12-14")["est_arr"] == "2026-12-14T07:50:00Z"


def test_every_line_is_loaded_or_explained(env):
    conn, path = env
    write(path, ev(n=1), ev(n=1), ev(n=2, no="ET2"), raw=["garbage\n", "\n", '{"type": "SCHEDULE"}\n'])
    stats = etl.process_file(conn, path)
    assert stats == {"loaded": 2, "duplicate": 1, "rejected": 0, "dead": 2}
    assert conn.execute("SELECT COUNT(*) FROM dead_letters").fetchone()[0] == 2


def test_a_half_written_line_waits_for_its_newline(env):
    conn, path = env
    full = json.dumps(ev(n=1))
    path.write_text(full[:30], encoding="utf-8")
    assert etl.process_file(conn, path) == {"loaded": 0, "duplicate": 0, "rejected": 0, "dead": 0}
    with open(path, "a", encoding="utf-8") as f:
        f.write(full[30:] + "\n")
    assert etl.process_file(conn, path)["loaded"] == 1


def test_it_resumes_where_it_stopped_even_after_a_restart(env, tmp_path):
    conn, path = env
    write(path, ev(n=1))
    etl.process_file(conn, path)
    conn.close()
    conn2 = connect(str(tmp_path / "t.db"))
    write(path, ev(n=2, no="ET2"))
    assert etl.process_file(conn2, path) == {"loaded": 1, "duplicate": 0, "rejected": 0, "dead": 0}
    assert etl.process_file(conn2, path) == {"loaded": 0, "duplicate": 0, "rejected": 0, "dead": 0}


def test_a_replaced_shorter_file_is_read_from_the_start(env):
    conn, path = env
    write(path, ev(n=1), ev(n=2, no="ET2"))
    etl.process_file(conn, path)
    path.write_text(json.dumps(ev(n=3, no="ET3")) + "\n", encoding="utf-8")
    assert etl.process_file(conn, path)["loaded"] == 1


def test_status_numbers_match_the_tables(env):
    conn, path = env
    write(path, ev(n=1), ev(n=1), raw=["garbage\n"])
    etl.process_file(conn, path)
    s = etl.status(conn)
    assert (s["flights"], s["events"], s["duplicates"], s["bad_lines"], s["max_flights"]) == (1, 1, 1, 1, 20)
