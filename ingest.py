"""Reads message lines safely: checks them, drops repeats, quarantines bad ones.

Rules:
- A line is valid or it goes to the dead-letter list WITH a reason. Nothing vanishes.
- The same message id twice counts once (the earliest received is kept).
- Result does not depend on the order lines arrive in, and running it twice
  on the same lines gives the same answer.
"""
import math

FIELD_COUNTS = {"BSM": 7, "ONB": 5, "SCN": 5, "PAX": 6}
VALID_STATUS = {"no_show", "rebooked"}


def parse_line(line):
    """Turn one text line into a dict, or raise ValueError saying why not."""
    parts = line.strip().split("|")
    kind = parts[0]
    if kind not in FIELD_COUNTS:
        raise ValueError("unknown message type")
    if len(parts) != FIELD_COUNTS[kind]:
        raise ValueError("wrong number of fields")

    msg_id = parts[1]
    if not (msg_id.startswith("M") and msg_id[1:].isdigit()):
        raise ValueError("bad message id")

    try:
        event, received = float(parts[2]), float(parts[3])
    except ValueError:
        raise ValueError("time is not a number")
    if not (math.isfinite(event) and math.isfinite(received)):
        raise ValueError("time is not finite")
    if received < event:
        raise ValueError("received before it happened")

    msg = {"kind": kind, "id": msg_id, "event": event, "received": received}
    if kind == "BSM":
        tag, inbound, outbound = parts[4:7]
        if not (tag.isdigit() and len(tag) == 10):
            raise ValueError("bad bag tag")
        if not inbound or not outbound:
            raise ValueError("missing flight")
        msg.update(tag=tag, inbound=inbound, outbound=outbound)
    elif kind == "ONB":
        if not parts[4]:
            raise ValueError("missing flight")
        msg.update(flight=parts[4])
    elif kind == "SCN":
        if not (parts[4].isdigit() and len(parts[4]) == 10):
            raise ValueError("bad bag tag")
        msg.update(tag=parts[4])
    else:  # PAX
        if not (parts[4].isdigit() and len(parts[4]) == 10):
            raise ValueError("bad bag tag")
        if parts[5] not in VALID_STATUS:
            raise ValueError("bad passenger status")
        msg.update(tag=parts[4], status=parts[5])
    return msg


def ingest(lines):
    """Return (events, dead_letters, stats). Events are sorted by arrival time."""
    best = {}  # message id -> earliest-received version
    dead = []
    total = 0
    for line in lines:
        total += 1
        try:
            msg = parse_line(line)
        except ValueError as why:
            dead.append((line, str(why)))
            continue
        old = best.get(msg["id"])
        if old is None or msg["received"] < old["received"]:
            best[msg["id"]] = msg

    events = sorted(best.values(), key=lambda m: (m["received"], m["id"]))
    stats = {
        "lines": total,
        "valid_unique": len(events),
        "dead_letters": len(dead),
        "duplicates": total - len(events) - len(dead),
    }
    return events, dead, stats


class Knowledge:
    """What the system knows at a given minute: only messages already received."""

    def __init__(self, events):
        self.events = events
        self.pos = 0
        self.routing = {}   # tag -> (inbound flight, outbound flight)
        self.onblocks = {}  # inbound flight -> minute it reached the stand
        self.scans = {}     # tag -> minute it was unloaded
        self.status = {}    # tag -> "no_show" or "rebooked"

    def update(self, now):
        while self.pos < len(self.events) and self.events[self.pos]["received"] <= now:
            m = self.events[self.pos]
            self.pos += 1
            if m["kind"] == "BSM":
                self.routing[m["tag"]] = (m["inbound"], m["outbound"])
            elif m["kind"] == "ONB":
                self.onblocks[m["flight"]] = m["event"]
            elif m["kind"] == "SCN":
                self.scans[m["tag"]] = min(m["event"], self.scans.get(m["tag"], m["event"]))
            else:
                self.status[m["tag"]] = m["status"]
