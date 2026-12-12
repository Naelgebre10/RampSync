# step1_one_bag.py
# Single source of truth for Likely stage durations in this module.
# All times are minutes since wave start.

DEFAULT_DURATIONS: dict[str, float] = {
    "unload": 14.0,
    "in_drive_contact": 6.0,
    "in_drive_remote": 14.0,
    "sort": 9.0,
    "out_ride_contact": 5.0,
    "out_ride_remote": 15.0,
    "load": 8.0,
}

# CHANGE 1: A6 now lives next to the durations, so it has one home.
DEFAULT_DOOR_CLOSE_BEFORE_DEP: float = 15.0


def _merge_durations(durations: dict[str, float] | None) -> dict[str, float]:
    """Merge overrides into the defaults, failing loudly on typos or bad values."""
    overrides = durations or {}

    # CHANGE 2: unknown keys raise instead of being silently ignored.
    unknown = set(overrides) - set(DEFAULT_DURATIONS)
    if unknown:
        raise ValueError(f"Unknown duration key(s): {sorted(unknown)}")

    # CHANGE 3: negative durations are never physically valid.
    negative = {k: v for k, v in overrides.items() if v < 0}
    if negative:
        raise ValueError(f"Durations cannot be negative: {negative}")

    return {**DEFAULT_DURATIONS, **overrides}


def build_stages(
    inbound_remote_stand: bool = False,
    outbound_remote_stand: bool = False,
    durations: dict[str, float] | None = None,
) -> list[tuple[str, float]]:
    """Build ordered (stage_name, minutes) pairs from a single durations dict."""
    d = _merge_durations(durations)
    in_drive_key = "in_drive_remote" if inbound_remote_stand else "in_drive_contact"
    out_ride_key = "out_ride_remote" if outbound_remote_stand else "out_ride_contact"

    return [
        ("unload", d["unload"]),
        (in_drive_key, d[in_drive_key]),
        ("sort", d["sort"]),
        (out_ride_key, d[out_ride_key]),
        ("load", d["load"]),
    ]


def evaluate_bag(
    bag_id: str,
    inbound_sched_arr: float,
    inbound_delay: float,
    outbound_sched_dep: float,
    outbound_delay: float,
    door_close_before_dep: float = DEFAULT_DOOR_CLOSE_BEFORE_DEP,
    inbound_remote_stand: bool = False,
    outbound_remote_stand: bool = False,
    durations: dict[str, float] | None = None,
) -> dict:
    """Evaluate a single bag's physical timeline using ordered stage durations."""
    stages = build_stages(
        inbound_remote_stand=inbound_remote_stand,
        outbound_remote_stand=outbound_remote_stand,
        durations=durations,
    )
    actual_arrival = inbound_sched_arr + inbound_delay
    total_ground_min = sum(minutes for _, minutes in stages)
    bag_loaded_time = actual_arrival + total_ground_min

    outbound_actual_dep = outbound_sched_dep + outbound_delay
    door_close_time = outbound_actual_dep - door_close_before_dep

    margin_min = door_close_time - bag_loaded_time
    timeline_str = ", ".join(f"{name} {minutes:g}" for name, minutes in stages)

    return {
        "bag_id": bag_id,
        "actual_arrival": actual_arrival,
        "stages": stages,
        "timeline": timeline_str,
        "total_ground_min": total_ground_min,
        "bag_loaded_time": bag_loaded_time,
        "door_close_time": door_close_time,
        "margin_min": round(margin_min, 2),  # display only
        "status": "ON_TIME" if margin_min >= 0 else "MISSED_CUTOFF",
    }


if __name__ == "__main__":
    result = evaluate_bag(
        bag_id="DEMO",
        inbound_sched_arr=60,
        inbound_delay=10,
        outbound_sched_dep=135,
        outbound_delay=0,
        inbound_remote_stand=True,
    )
    print(result["bag_id"], result["status"], "margin", result["margin_min"])
    print(result["timeline"])
