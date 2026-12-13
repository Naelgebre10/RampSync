"""Run one bag many times with random stage durations and count the misses.

Usage (from the project folder):
    python experiment.py
    python experiment.py --runs 5000 --seed 7
"""
import argparse
import random

from config.loader import load_assumptions
from sampling import draw_durations
from step1_one_bag import evaluate_bag

COMBOS = [
    ("contact -> contact", False, False),
    ("remote  -> contact", True, False),
    ("contact -> remote", False, True),
    ("remote  -> remote", True, True),
]


def run_trials(cfg, runs, seed, connection_min, in_remote, out_remote,
               inbound_delay=0.0, outbound_delay=0.0):
    """Evaluate the same kind of bag `runs` times. Returns (miss_rate, avg_margin)."""
    rng = random.Random(seed)  # our own generator, so results can be repeated
    door_lead = cfg["A6"]["likely"]
    misses = 0
    margin_sum = 0.0
    for i in range(runs):
        result = evaluate_bag(
            bag_id=f"B{i}",
            inbound_sched_arr=0,
            inbound_delay=inbound_delay,
            outbound_sched_dep=connection_min,
            outbound_delay=outbound_delay,
            door_close_before_dep=door_lead,
            inbound_remote_stand=in_remote,
            outbound_remote_stand=out_remote,
            durations=draw_durations(cfg, rng),
        )
        margin_sum += result["margin_min"]
        if result["status"] == "MISSED_CUTOFF":
            misses += 1
    return misses / runs, margin_sum / runs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--config", default="config/assumptions.yaml")
    args = parser.parse_args()

    cfg = load_assumptions(args.config)
    connection_times = [60, 70, 80, 90, 100, 120]

    print(f"Miss rate (%) for one bag, {args.runs} runs, seed {args.seed}")
    print(f"Door closes {cfg['A6']['likely']:g} min before departure. No flight delays.\n")
    header = "connection".ljust(11) + "".join(name.ljust(20) for name, _, _ in COMBOS)
    print(header)
    for conn in connection_times:
        row = f"{conn:>4} min".ljust(11)
        for _, in_r, out_r in COMBOS:
            rate, _ = run_trials(cfg, args.runs, args.seed, conn, in_r, out_r)
            row += f"{rate * 100:5.1f}%".ljust(20)
        print(row)


if __name__ == "__main__":
    main()