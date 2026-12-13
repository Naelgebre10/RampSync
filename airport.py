"""The pretend airport: builds one connecting wave and knows the TRUTH.

Only the simulator and the final scoring may read this truth. The decision
engine must never import this file (a test checks that).
"""
import random

from sampling import draw_durations
from step1_one_bag import build_stages

# Numbers that are NOT in the assumptions table yet. Add rows for them later.
EXTRA = {
    "inbound_first_arrival_min": 0,      # scheduled arrivals spread over this window
    "inbound_last_arrival_min": 50,
    "outbound_first_departure_min": 70,  # scheduled departures spread over this window
    "outbound_last_departure_min": 200,
    "pax_status_minutes_before_departure": 35,  # when no-show / rebook becomes known
}


def _tri(rng, row):
    """One random value from a table row: between Low and High, usually near Likely."""
    return rng.triangular(row["low"], row["high"], row["likely"])


def _spread(first, last, i, n):
    """Evenly space n times between first and last; return the i-th one."""
    return first if n == 1 else first + (last - first) * i / (n - 1)


def generate_wave(cfg, seed, connection_shift=0.0, extra_inbound_delay=0.0):
    """Build flights and bags with their true times. Same seed = same wave."""
    rng = random.Random(seed)
    lead = cfg["A6"]["likely"]
    remote_share = cfg["A10"]["likely"]  # already a fraction after loading

    n_in = max(1, round(_tri(rng, cfg["A7"])))
    n_out = max(1, round(_tri(rng, cfg["A8"])))

    inbound = []
    for i in range(n_in):
        sched = _spread(EXTRA["inbound_first_arrival_min"], EXTRA["inbound_last_arrival_min"], i, n_in)
        delay = _tri(rng, cfg["A11"]) + extra_inbound_delay
        inbound.append({
            "id": f"I{i + 1}", "sched_arr": sched, "delay": delay,
            "onblocks": sched + delay, "remote": rng.random() < remote_share,
        })

    outbound = []
    for o in range(n_out):
        sched = _spread(EXTRA["outbound_first_departure_min"], EXTRA["outbound_last_departure_min"], o, n_out)
        delay = _tri(rng, cfg["A12"])
        outbound.append({
            "id": f"O{o + 1}", "sched_dep": sched, "delay": delay,
            "door_close": sched + delay - lead, "remote": rng.random() < remote_share,
        })

    bags = []
    serial = 0
    for flight in inbound:
        n_bags = max(1, round(_tri(rng, cfg["A9"])))
        for _ in range(n_bags):
            serial += 1
            wanted_departure = flight["sched_arr"] + _tri(rng, cfg["A13"]) + connection_shift
            out = min(outbound, key=lambda f: abs(f["sched_dep"] - wanted_departure))

            r = rng.random()
            if r < cfg["A14"]["likely"]:
                status = "no_show"
            elif r < cfg["A14"]["likely"] + cfg["A15"]["likely"]:
                status = "rebooked"
            else:
                status = "normal"

            durations = draw_durations(cfg, rng)
            stages = build_stages(flight["remote"], out["remote"], durations)
            unload, drive = stages[0][1], stages[1][1]
            total = sum(minutes for _, minutes in stages)
            ob = flight["onblocks"]

            bags.append({
                "tag": f"0071{serial:06d}",  # 10 digits, synthetic
                "in": flight["id"], "out": out["id"], "status": status,
                "t_unloaded": ob + unload,
                "t_sort_start": ob + unload + drive,
                "t_loaded": ob + total,
                "door_close": out["door_close"],
                "rush_success": rng.random() < cfg["A22"]["likely"],
                "rush_saved": _tri(rng, cfg["A19"]),
            })

    return {"inbound": inbound, "outbound": outbound, "bags": bags}


def make_plan(wave):
    """The part of the world a real airport would publish ahead of time:
    schedules and stand types. No delays, no true bag times."""
    return {
        "in_remote": {f["id"]: f["remote"] for f in wave["inbound"]},
        "out_remote": {f["id"]: f["remote"] for f in wave["outbound"]},
        "out_sched": {f["id"]: f["sched_dep"] for f in wave["outbound"]},
    }


def final_outcome(bag, rushed_at=None):
    """What really happened to a bag. A rush helps only if it succeeds AND
    starts before the bag reaches the sorting step."""
    if bag["status"] == "no_show":
        return "held_no_show"
    if bag["status"] == "rebooked":
        return "rebooked"
    loaded = bag["t_loaded"]
    if rushed_at is not None and bag["rush_success"] and rushed_at <= bag["t_sort_start"]:
        loaded -= bag["rush_saved"]
    return "made" if loaded <= bag["door_close"] else "missed"
