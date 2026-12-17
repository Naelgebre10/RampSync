import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import etl
import feed_sim
import server
from config.loader import load_assumptions
from db import connect

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


@pytest.fixture
def site(tmp_path):
    events, db = tmp_path / "e.jsonl", str(tmp_path / "f.db")
    feed_sim.run(str(events), seed=3, rounds=6, interval=0, run_id="T")
    conn = connect(db)
    etl.process_file(conn, events)
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<html>hello</html>", encoding="utf-8")
    (web / "logo.png").write_bytes(PNG)
    (web / "notes.txt").write_text("secret", encoding="utf-8")
    (tmp_path / "outside.png").write_bytes(b"outside")
    cfg = load_assumptions("config/assumptions.yaml")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler(db, cfg, str(web)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield base, conn
    httpd.shutdown()


def fetch(base, path):
    return urllib.request.urlopen(base + path)


def test_the_logo_file_is_served_when_it_exists(site):
    base, _ = site
    r = fetch(base, "/assets/logo.png")
    assert r.read() == PNG and r.headers["Content-Type"] == "image/png"


def test_a_missing_logo_is_a_clean_404(site):
    base, _ = site
    with pytest.raises(urllib.error.HTTPError) as e:
        fetch(base, "/assets/logo.svg")
    assert e.value.code == 404


@pytest.mark.parametrize("path", ["/assets/notes.txt", "/assets/../outside.png", "/assets/..%2Foutside.png",
                                  "/assets/%2e%2e/outside.png", "/assets/sub/logo.png"])
def test_only_pictures_inside_the_web_folder_can_be_fetched(site, path):
    base, _ = site
    with pytest.raises(urllib.error.HTTPError) as e:
        fetch(base, path)
    assert e.value.code == 404


def test_the_stream_panel_gets_the_newest_events_first(site):
    base, conn = site
    items = json.loads(fetch(base, "/api/recent").read())
    assert 0 < len(items) <= 8
    times = [i["event_time"] for i in items]
    assert times == sorted(times, reverse=True)
    assert {"id", "type", "flight_no", "origin", "dest", "event_time", "time", "delay_min"} <= set(items[0])


def test_recent_reports_how_late_an_estimate_is(tmp_path):
    conn = connect(str(tmp_path / "t.db"))
    path = tmp_path / "e.jsonl"
    base = {"flight_no": "ET1", "flight_date": "2026-12-14"}
    lines = [
        {"event_id": "E1", "type": "SCHEDULE", "event_time": "2026-12-14T04:00:00Z", "origin": "AAA", "dest": "BBB",
         "sched_dep": "2026-12-14T05:00:00Z", "sched_arr": "2026-12-14T07:00:00Z", **base},
        {"event_id": "E2", "type": "ESTIMATE", "event_time": "2026-12-14T05:30:00Z",
         "est_arr": "2026-12-14T07:20:00Z", **base},
    ]
    path.write_text("".join(json.dumps(x) + "\n" for x in lines), encoding="utf-8")
    etl.process_file(conn, path)
    newest = etl.recent(conn, 8)[0]
    assert newest["type"] == "ESTIMATE" and newest["delay_min"] == 20
    assert etl.recent(conn, 1)[0]["id"] == "E2" and len(etl.recent(conn, 1)) == 1


def test_the_page_is_told_which_logo_exists(site, tmp_path):
    base, _ = site
    assert json.loads(fetch(base, "/api/logo").read()) == {"url": "/assets/logo.png"}
    (tmp_path / "web" / "logo.png").unlink()
    assert json.loads(fetch(base, "/api/logo").read()) == {"url": None}


def test_the_stream_panel_hides_news_about_flights_that_are_not_loaded(tmp_path):
    conn = connect(str(tmp_path / "t.db"))
    path = tmp_path / "e.jsonl"
    stray = {"event_id": "E9", "type": "ESTIMATE", "event_time": "2026-12-14T05:00:00Z", "flight_no": "ET77",
             "flight_date": "2026-12-14", "est_arr": "2026-12-14T07:20:00Z"}
    path.write_text(json.dumps(stray) + "\n", encoding="utf-8")
    etl.process_file(conn, path)
    assert conn.execute("SELECT COUNT(*) FROM raw_events").fetchone()[0] == 1
    assert etl.recent(conn, 8) == []
