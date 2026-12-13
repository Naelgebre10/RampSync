import pytest

from airport import final_outcome, generate_wave, make_plan
from config.loader import load_assumptions


@pytest.fixture(scope="module")
def cfg():
    return load_assumptions("config/assumptions.yaml")


def test_same_seed_gives_identical_wave(cfg):
    assert generate_wave(cfg, 7) == generate_wave(cfg, 7)


def test_different_seeds_give_different_waves(cfg):
    assert generate_wave(cfg, 7) != generate_wave(cfg, 8)


def test_tags_are_unique_ten_digit_strings(cfg):
    tags = [b["tag"] for b in generate_wave(cfg, 3)["bags"]]
    assert len(tags) == len(set(tags))
    assert all(len(t) == 10 and t.isdigit() for t in tags)


def test_every_bag_points_at_real_flights(cfg):
    wave = generate_wave(cfg, 3)
    ins = {f["id"] for f in wave["inbound"]}
    outs = {f["id"] for f in wave["outbound"]}
    assert all(b["in"] in ins and b["out"] in outs for b in wave["bags"])


def test_plan_holds_only_schedule_facts(cfg):
    plan = make_plan(generate_wave(cfg, 3))
    assert set(plan) == {"in_remote", "out_remote", "out_sched"}


BAG = {"status": "normal", "t_loaded": 100.0, "door_close": 95.0, "t_sort_start": 60.0,
       "rush_success": True, "rush_saved": 8.0}


def test_bag_without_a_rush_that_is_late_misses():
    assert final_outcome(BAG) == "missed"


def test_early_successful_rush_saves_the_bag():
    assert final_outcome(BAG, rushed_at=50) == "made"      # 100 - 8 = 92 <= 95


def test_rush_after_the_sort_step_is_too_late():
    assert final_outcome(BAG, rushed_at=70) == "missed"


def test_failed_rush_does_not_help():
    assert final_outcome({**BAG, "rush_success": False}, rushed_at=50) == "missed"


def test_no_show_and_rebooked_are_not_misses():
    assert final_outcome({**BAG, "status": "no_show"}) == "held_no_show"
    assert final_outcome({**BAG, "status": "rebooked"}) == "rebooked"
