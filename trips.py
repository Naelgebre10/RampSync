"""Builds one-stop and two-stop trips from the SQL flights table and runs the
brain on each connection for 40 generated bags.

The brain here is the same as the engine's: stage times from the assumptions
table, a bell curve for the chance of missing the cargo door.
"""
import random
import zlib
from datetime import datetime, timezone

from engine import p_exceed, tri_mean_var

BAGS = 40
MIN_CONNECT = 40    # scheduled minutes between landing and the next take-off
MAX_CONNECT = 360
MAX_TRIPS = 12


def _minutes(iso):
    """UTC text -> minutes since 1970 (so we can subtract times)."""
    t = datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    return t.timestamp() / 60


def load_flights(conn):
    flights = []
    for row in conn.execute("SELECT * FROM flights ORDER BY sched_dep"):
        f = dict(row)
        f["t_sched_dep"] = _minutes(f["sched_dep"])
        f["t_sched_arr"] = _minutes(f["sched_arr"])
        f["t_dep"] = _minutes(f["act_dep"] or f["est_dep"] or f["sched_dep"])
        f["t_arr"] = _minutes(f["act_arr"] or f["est_arr"] or f["sched_arr"])
        flights.append(f)
    return flights


def build_itineraries(flights, origin=None, dest=None, limit=MAX_TRIPS):
    """Every one-stop (2 flights) and two-stop (3 flights) trip that connects on the schedule."""
    by_origin = {}
    for f in flights:
        by_origin.setdefault(f["origin"], []).append(f)

    def connects(a, b):
        gap = b["t_sched_dep"] - a["t_sched_arr"]
        return a["dest"] == b["origin"] and MIN_CONNECT <= gap <= MAX_CONNECT

    trips = []
    for a in flights:
        if origin and a["origin"] != origin:
            continue
        for b in by_origin.get(a["dest"], []):
            if not connects(a, b) or b["dest"] == a["origin"]:
                continue
            if not dest or b["dest"] == dest:
                trips.append([a, b])
            for c in by_origin.get(b["dest"], []):
                if not connects(b, c) or c["dest"] in (a["origin"], a["dest"]):
                    continue
                if not dest or c["dest"] == dest:
                    trips.append([a, b, c])
    trips.sort(key=lambda t: t[-1]["t_sched_arr"] - t[0]["t_sched_dep"])
    return trips if limit is None else trips[:limit]


def analyse_connection(cfg, f_in, f_out):
    """Stage by stage, using each stage's likely time, for one connection."""
    in_remote = f_in["arr_stand"] == "remote"
    out_remote = f_out["dep_stand"] == "remote"
    rows = [
        ("Unload from the inbound plane", cfg["A1"]),
        ("Drive to the transfer point", cfg["A2"] if in_remote else cfg["A3"]),
        ("Sort or hand over", cfg["A4"]),
        ("Ride to the outbound plane", cfg["A5b"] if out_remote else cfg["A5a"]),
        ("Load onto the outbound plane", cfg["A5c"]),
    ]
    on_blocks = f_in["t_arr"]
    door = f_out["t_dep"] - cfg["A6"]["likely"]

    clock, stages = on_blocks, []
    for name, row in rows:
        start, end = clock, clock + row["likely"]
        stages.append({"name": name, "low": row["low"], "likely": row["likely"], "high": row["high"],
                       "start": start, "end": end, "left_start": door - start, "left_end": door - end})
        clock = end

    mean = sum(tri_mean_var(r)[0] for _, r in rows)
    var = sum(tri_mean_var(r)[1] for _, r in rows)
    spare = door - clock
    return {
        "airport": f_in["dest"], "in_flight": f_in["flight_no"], "out_flight": f_out["flight_no"],
        "on_blocks": on_blocks, "door": door, "departure": f_out["t_dep"],
        "assumed": [label for label, value in (("inbound stand", f_in["arr_stand"]),
                                               ("outbound stand", f_out["dep_stand"])) if value == "unknown"],
        "stages": stages, "spare": spare,
        "verdict": "ok" if spare >= 10 else ("tight" if spare >= 0 else "late"),
        "p_miss": p_exceed(mean, var, door - on_blocks),
        "_rows": rows,
    }


def analyse_trip(cfg, legs, n_bags=BAGS):
    """Run the brain over every connection of one trip, then send generated bags through."""
    connections = [analyse_connection(cfg, legs[i], legs[i + 1]) for i in range(len(legs) - 1)]

    seed_text = "|".join(f"{f['flight_key']}|{f['t_arr']}|{f['t_dep']}" for f in legs)
    rng = random.Random(zlib.crc32(seed_text.encode()))  # same inputs, same generated bags
    bags = []
    for _ in range(n_bags):
        status = "made"
        for number, con in enumerate(connections, start=1):
            total = sum(rng.triangular(r["low"], r["high"], r["likely"]) for _, r in con["_rows"])
            if con["on_blocks"] + total > con["door"]:
                status = f"missed_{number}"
                break
        bags.append(status)

    reach = float(n_bags)
    for con in connections:
        con["expected_missed"] = reach * con["p_miss"]
        reach *= 1 - con["p_miss"]
        del con["_rows"]

    return {
        "stops": len(legs) - 1,
        "route": " \u2192 ".join([legs[0]["origin"]] + [f["dest"] for f in legs]),
        "legs": [{"flight_no": f["flight_no"], "origin": f["origin"], "dest": f["dest"],
                  "sched_dep": f["t_sched_dep"], "sched_arr": f["t_sched_arr"],
                  "dep": f["t_dep"], "arr": f["t_arr"]} for f in legs],
        "connections": connections,
        "bags": bags, "n_bags": n_bags,
        "expected_reach_final": reach,
        "sample_reach_final": bags.count("made"),
    }


def api_trips(conn, cfg, origin=None, dest=None):
    flights = load_flights(conn)
    return [analyse_trip(cfg, legs) for legs in build_itineraries(flights, origin or None, dest or None)]


def api_airports(conn):
    rows = conn.execute("SELECT origin AS a FROM flights UNION SELECT dest FROM flights ORDER BY 1").fetchall()
    return [r[0] for r in rows]


def api_analytics(conn, cfg):
    """Every flight that is part of a journey, and every distinct connection, for the analytics panel."""
    flights_by_no, conns = {}, {}
    for legs in build_itineraries(load_flights(conn), limit=None):
        for f in legs:
            flights_by_no[f["flight_no"]] = {"flight_no": f["flight_no"], "origin": f["origin"], "dest": f["dest"],
                                            "sched_dep": f["t_sched_dep"], "sched_arr": f["t_sched_arr"],
                                            "dep": f["t_dep"], "arr": f["t_arr"]}
        for i in range(len(legs) - 1):
            key = (legs[i]["flight_no"], legs[i + 1]["flight_no"])
            if key not in conns:
                c = analyse_connection(cfg, legs[i], legs[i + 1])
                del c["_rows"]
                conns[key] = c
    return {"flights": list(flights_by_no.values()), "connections": list(conns.values())}