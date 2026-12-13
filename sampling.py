"""Turn the assumptions table into stage durations for one bag.

Two ways to get durations:
  likely_durations(cfg)    -> the Likely value of every stage (no randomness)
  draw_durations(cfg, rng) -> one random draw per stage, between Low and High,
                              most often near Likely
"""

# Which assumption id feeds which stage name in step1_one_bag.py
STAGE_TO_ID = {
    "unload": "A1",
    "in_drive_remote": "A2",
    "in_drive_contact": "A3",
    "sort": "A4",
    "out_ride_contact": "A5a",
    "out_ride_remote": "A5b",
    "load": "A5c",
}


def likely_durations(cfg):
    """Return {stage: Likely minutes} using the loaded assumptions."""
    return {stage: cfg[aid]["likely"] for stage, aid in STAGE_TO_ID.items()}


def draw_durations(cfg, rng):
    """Return {stage: random minutes}. `rng` is a random.Random(seed) object.

    Note: random.triangular takes (low, high, mode), and the mode is
    our Likely value.
    """
    durations = {}
    for stage, aid in STAGE_TO_ID.items():
        row = cfg[aid]
        durations[stage] = rng.triangular(row["low"], row["high"], row["likely"])
    return durations