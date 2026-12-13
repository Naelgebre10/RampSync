"""Run whole waves and compare: no engine (baseline) vs with the engine.

Usage (from the project folder):
    python run_wave.py
    python run_wave.py --waves 200 --seed 1
    python run_wave.py --waves 200 --extra-delay 20      (a disrupted day)
    python run_wave.py --waves 200 --connection-shift 0  (your raw assumptions)
"""
import argparse

from airport import final_outcome, generate_wave, make_plan
from config.loader import load_assumptions
from engine import Engine
from ingest import Knowledge, ingest
from observation import make_messages

# Chosen by sweeping the knob until the baseline miss rate was about 0.2%
# (the published 1.86 per 1,000 passengers is about 0.19%). Revisit with real data.
CALIBRATED_SHIFT = 65.0


def simulate(cfg, seed, connection_shift=0.0, extra_delay=0.0):
    """Simulate one wave. Returns a dict of counts."""
    wave = generate_wave(cfg, seed, connection_shift, extra_delay)
    lines, _ = make_messages(cfg, wave, seed)
    events, dead, ing = ingest(lines)

    know = Knowledge(events)
    eng = Engine(cfg, make_plan(wave))
    horizon = int(max(f["sched_dep"] for f in wave["outbound"])) + 1
    for minute in range(0, horizon + 1):
        know.update(minute)
        eng.step(minute, know)

    base_missed = eng_missed = normal = 0
    for bag in wave["bags"]:
        base = final_outcome(bag)
        with_engine = final_outcome(bag, eng.rushed_at.get(bag["tag"]))
        if base != "made" and base != "missed":
            continue  # held for no-show, or rebooked: not part of the miss rate
        normal += 1
        base_missed += base == "missed"
        eng_missed += with_engine == "missed"

    return {
        "bags": len(wave["bags"]), "normal_bags": normal,
        "seen_by_system": len(know.routing),
        "baseline_missed": base_missed, "engine_missed": eng_missed,
        "vans_sent": len(eng.log), "dead_letters": len(dead),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--waves", type=int, default=100)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--connection-shift", type=float, default=CALIBRATED_SHIFT,
                        help="minutes added to every scheduled connection (calibration knob)")
    parser.add_argument("--extra-delay", type=float, default=0.0,
                        help="extra minutes of delay on every inbound flight (stress test)")
    parser.add_argument("--config", default="config/assumptions.yaml")
    args = parser.parse_args()

    cfg = load_assumptions(args.config)
    total = {}
    for k in range(args.waves):
        for key, value in simulate(cfg, args.seed + k, args.connection_shift, args.extra_delay).items():
            total[key] = total.get(key, 0) + value

    normal = total["normal_bags"]
    saved = total["baseline_missed"] - total["engine_missed"]
    net = saved * cfg["A20"]["likely"] - total["vans_sent"] * cfg["A21"]["likely"]
    print(f"{args.waves} waves, {total['bags']} bags "
          f"(connection shift {args.connection_shift:g} min, extra delay {args.extra_delay:g} min)\n")
    print(f"Bags the system saw routing for : {100 * total['seen_by_system'] / total['bags']:.1f}%")
    print(f"Broken lines quarantined        : {total['dead_letters']}")
    print(f"Baseline miss rate (no engine)  : {100 * total['baseline_missed'] / normal:.2f}%  ({total['baseline_missed']} bags)")
    print(f"Miss rate with the engine       : {100 * total['engine_missed'] / normal:.2f}%  ({total['engine_missed']} bags)")
    print(f"Bags saved                      : {saved}")
    print(f"Vans sent                       : {total['vans_sent']}")
    print(f"Net saving (saved x ${cfg['A20']['likely']:g} - vans x ${cfg['A21']['likely']:g}) : ${net:,.0f}")


if __name__ == "__main__":
    main()
