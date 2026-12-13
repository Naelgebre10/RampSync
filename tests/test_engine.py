import copy
import random
import re
from pathlib import Path

import pytest

from airport import final_outcome, generate_wave, make_plan
from config.loader import load_assumptions
from engine import VAN_BUSY_MIN, Engine, p_exceed, tri_mean_var
from ingest import Knowledge, ingest
from observation import make_messages
from run_wave import CALIBRATED_SHIFT, simulate


@pytest.fixture(scope="module")
def cfg():
    return load_assumptions("config/assumptions.yaml")


def test_triangular_average_and_spread():
    mean, var = tri_mean_var({"low": 0, "high": 6, "likely": 3})
    assert mean == 3 and var == pytest.approx(1.5)


def test_p_exceed_basics():
    assert p_exceed(10, 4, 10) == pytest.approx(0.5)
    assert p_exceed(10, 4, 100) < 1e-6
    assert p_exceed(10, 4, -100) > 0.999999
    assert p_exceed(10, 0, 9) == 1.0 and p_exceed(10, 0, 11) == 0.0


def test_bell_curve_matches_a_simulation(cfg):
    rows = [cfg[i] for i in ("A1", "A3", "A4", "A5a", "A5c")]
    mean = sum(tri_mean_var(r)[0] for r in rows)
    var = sum(tri_mean_var(r)[1] for r in rows)
    rng = random.Random(1)
    sims = [sum(rng.triangular(r["low"], r["high"], r["likely"]) for r in rows) for _ in range(40000)]
    for limit in (mean, mean + var ** 0.5, mean + 1.5 * var ** 0.5):
        simulated = sum(s > limit for s in sims) / len(sims)
        assert abs(simulated - p_exceed(mean, var, limit)) < 0.03


def test_engine_and_ingest_never_import_the_truth():
    for name in ("engine.py", "ingest.py"):
        source = Path(name).read_text(encoding="utf-8")
        assert not re.search(r"^\s*(import|from)\s+(airport|observation)\b", source, re.M), name


def _run(cfg, seed, shift=CALIBRATED_SHIFT, extra=20.0):
    wave = generate_wave(cfg, seed, shift, extra)
    lines, _ = make_messages(cfg, wave, seed)
    events, _, _ = ingest(lines)
    know = Knowledge(events)
    eng = Engine(cfg, make_plan(wave))
    for minute in range(0, int(max(f["sched_dep"] for f in wave["outbound"])) + 2):
        know.update(minute)
        eng.step(minute, know)
    return wave, know, eng


def test_bags_are_never_rushed_after_their_no_show_or_rebook_is_known(cfg):
    # Early rushes can include a bag that LATER turns out to be a no-show
    # (the system could not know yet). After the news arrives, never.
    for seed in range(1, 8):
        _, know, eng = _run(cfg, seed)
        arrived = {m["tag"]: m["received"] for m in know.events if m["kind"] == "PAX"}
        for tag, minute in eng.rushed_at.items():
            if tag in arrived:
                assert minute < arrived[tag]


def test_never_more_missions_at_once_than_vans(cfg):
    vans = round(cfg["A18"]["likely"])
    for seed in range(1, 8):
        _, _, eng = _run(cfg, seed)
        for entry in eng.log:
            overlapping = [e for e in eng.log if entry["minute"] - VAN_BUSY_MIN < e["minute"] <= entry["minute"]]
            assert len(overlapping) <= vans


def test_a_huge_mission_cost_means_no_vans(cfg):
    pricey = copy.deepcopy(cfg)
    pricey["A21"]["likely"] = 1e9
    _, _, eng = _run(pricey, 3)
    assert eng.log == []


def test_the_engine_sends_vans_on_a_disrupted_day(cfg):
    _, _, eng = _run(cfg, 3)
    assert len(eng.log) > 0


def test_engine_never_makes_things_worse(cfg):
    for seed in range(1, 21):
        r = simulate(cfg, seed, CALIBRATED_SHIFT, 20.0)
        assert r["engine_missed"] <= r["baseline_missed"]


def test_same_seed_same_result(cfg):
    assert simulate(cfg, 5, CALIBRATED_SHIFT, 0.0) == simulate(cfg, 5, CALIBRATED_SHIFT, 0.0)


def test_calibrated_baseline_miss_rate_is_small(cfg):
    # No engine needed here: just count how many bags the truth says are missed.
    missed = normal = 0
    for seed in range(1, 101):
        for bag in generate_wave(cfg, seed, CALIBRATED_SHIFT)["bags"]:
            outcome = final_outcome(bag)
            if outcome in ("made", "missed"):
                normal += 1
                missed += outcome == "missed"
    assert 0.0005 <= missed / normal <= 0.006
