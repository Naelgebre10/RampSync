# tests/test_step1.py
import pytest
from step1_one_bag import evaluate_bag, build_stages, DEFAULT_DURATIONS

# Baseline: sched arrival 60, inbound 10 min late (arrives 70),
# outbound departs 135, door closes 25 min before departure (110).
BASE = dict(
    bag_id="T",
    inbound_sched_arr=60,
    inbound_delay=10,
    outbound_sched_dep=135,
    outbound_delay=0,
    door_close_before_dep=25,
)


def run(**overrides):
    return evaluate_bag(**{**BASE, **overrides})

# Totals: unload 14 + in_drive (6 or 14) + sort 9 + out_ride (5 or 15) + load 8
@pytest.mark.parametrize(
    "in_remote, out_remote, expected",
    [(False, False, 42), (True, False, 50), (False, True, 52), (True, True, 60)],
)
def test_total_ground_time_for_four_stand_combinations(in_remote, out_remote, expected):
    res = run(inbound_remote_stand=in_remote, outbound_remote_stand=out_remote)
    assert res["total_ground_min"] == expected


def test_total_equals_sum_of_stage_minutes():
    res = run(inbound_remote_stand=True)
    assert res["total_ground_min"] == sum(m for _, m in res["stages"])


def test_stage_names_and_order_contact_to_contact():
    names = [name for name, _ in build_stages()]
    assert names == ["unload", "in_drive_contact", "sort", "out_ride_contact", "load"]


def test_contact_to_contact_misses_by_two_minutes():
    # arrival 70 + 42 = loaded at 112; door closes 110 -> margin -2
    res = run()
    assert res["bag_loaded_time"] == 112
    assert res["margin_min"] == -2.0
    assert res["status"] == "MISSED_CUTOFF"


def test_remote_to_remote_hand_worked_example():
    # arrival 70 + 60 = loaded at 130; door 110 -> margin -20
    res = run(inbound_remote_stand=True, outbound_remote_stand=True)
    assert res["bag_loaded_time"] == 130
    assert res["door_close_time"] == 110
    assert res["margin_min"] == -20.0
    assert res["status"] == "MISSED_CUTOFF"


def test_exact_boundary_is_on_time():
    # departure 137 -> door closes at 112 == loaded time 112 -> margin 0
    res = run(outbound_sched_dep=137)
    assert res["margin_min"] == 0.0
    assert res["status"] == "ON_TIME"


def test_inbound_delay_shifts_margin_one_for_one():
    early = run(inbound_delay=0)
    late = run(inbound_delay=30)
    assert late["margin_min"] - early["margin_min"] == -30.0


def test_outbound_delay_gives_extra_time():
    on_time = run(outbound_delay=0)
    delayed = run(outbound_delay=10)
    assert delayed["margin_min"] - on_time["margin_min"] == 10.0


def test_override_changes_only_that_stage():
    res = run(durations={"unload": 20})
    assert res["total_ground_min"] == 48  # 42 - 14 + 20
    stages = dict(res["stages"])
    assert stages["unload"] == 20
    assert stages["sort"] == 9
    assert stages["load"] == 8


def test_override_does_not_mutate_defaults():
    run(durations={"unload": 99})
    assert DEFAULT_DURATIONS["unload"] == 14.0


def test_unknown_duration_key_raises():
    # This will FAIL until you fix the typo weakness. Match the exception you choose.
    with pytest.raises(ValueError):
        run(durations={"unlod": 20})