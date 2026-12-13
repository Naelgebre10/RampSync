"""Turns the truth into the messy text messages a real system would receive.

Message formats (fields separated by |):
  BSM|id|event_min|received_min|tag|inbound_flight|outbound_flight   bag routing
  ONB|id|event_min|received_min|flight                                inbound flight on blocks
  SCN|id|event_min|received_min|tag                                   unload scan
  PAX|id|event_min|received_min|tag|status                            no_show or rebooked
These formats are simplified and are NOT the real IATA formats.
"""
import random

from airport import EXTRA, _tri


def make_messages(cfg, wave, seed, duplicate_rate=0.03, garble_rate=0.01):
    """Return (lines in arrival order, stats). Lost scans, lag, duplicates, garbage."""
    rng = random.Random(seed * 7919 + 1)  # its own generator, separate from the truth
    scan_coverage = cfg["A16"]["likely"]

    raw = []  # (event_min, fields_after_the_times, type)
    for bag in wave["bags"]:
        raw.append(("BSM", -30.0, [bag["tag"], bag["in"], bag["out"]]))
        if rng.random() < scan_coverage:
            raw.append(("SCN", bag["t_unloaded"], [bag["tag"]]))
        if bag["status"] != "normal":
            out = next(f for f in wave["outbound"] if f["id"] == bag["out"])
            when = out["sched_dep"] - EXTRA["pax_status_minutes_before_departure"]
            raw.append(("PAX", when, [bag["tag"], bag["status"]]))
    for flight in wave["inbound"]:
        raw.append(("ONB", flight["onblocks"], [flight["id"]]))

    messages = []  # (received_min, line)
    duplicates = garbled = 0
    for n, (kind, event, fields) in enumerate(raw, start=1):
        msg_id = f"M{n:06d}"
        received = event + _tri(rng, cfg["A17"])  # message lag
        line = "|".join([kind, msg_id, f"{event:.2f}", f"{received:.2f}"] + fields)

        if rng.random() < duplicate_rate:  # the sender repeats itself later
            later = received + rng.uniform(1, 10)
            dup = "|".join([kind, msg_id, f"{event:.2f}", f"{later:.2f}"] + fields)
            messages.append((later, dup))
            duplicates += 1

        if rng.random() < garble_rate:  # the line arrives broken
            cut = max(4, int(len(line) * rng.uniform(0.3, 0.8)))
            line = line[:cut]
            garbled += 1
        messages.append((received, line))

    messages.sort(key=lambda m: m[0])
    stats = {"messages": len(raw), "duplicates_added": duplicates, "garbled": garbled}
    return [line for _, line in messages], stats
