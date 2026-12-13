"""The decision brain: looks only at what the system KNOWS and decides
when a rush van is worth sending.

It must never import airport.py (the truth). A test checks that.

How it thinks about one bag:
  1. Start from the last thing we know: the unload scan if we have one,
     otherwise the minute the inbound plane reached its stand.
  2. Add up the average time and the spread of the stages still to go.
  3. Use a bell curve to estimate the chance the bag is loaded after the door closes.
  4. Estimate that chance again assuming a rush van helps.
  5. The difference, times the cost of a missed bag, is what a van is worth for that bag.
A van goes out only if the group's total worth is more than the mission cost.
"""
import math

# Numbers that are NOT in the assumptions table yet. Add rows for them later.
VAN_BUSY_MIN = 20       # how long a van is tied up per mission
MIN_BAG_RISK = 0.05     # bags below this chance of missing are left alone


def tri_mean_var(row):
    """Average and spread of a Low / Likely / High triangular range."""
    a, b, c = row["low"], row["high"], row["likely"]
    mean = (a + b + c) / 3
    var = (a * a + b * b + c * c - a * b - a * c - b * c) / 18
    return mean, var


def p_exceed(mean, var, limit):
    """Chance that a bell-curve quantity ends up bigger than `limit`."""
    if var <= 0:
        return 1.0 if mean > limit else 0.0
    z = (limit - mean) / math.sqrt(var)
    return 0.5 * math.erfc(z / math.sqrt(2))


class Engine:
    def __init__(self, cfg, plan):
        self.cfg = cfg
        self.plan = plan
        self.vans_free_at = [0.0] * round(cfg["A18"]["likely"])
        self.dispatched = {}   # (inbound, outbound) -> minute sent
        self.rushed_at = {}    # tag -> minute a van was sent for it
        self.log = []

    def _stage_rows(self, in_id, out_id):
        c = self.cfg
        drive = c["A2"] if self.plan["in_remote"][in_id] else c["A3"]
        ride = c["A5b"] if self.plan["out_remote"][out_id] else c["A5a"]
        return {"unload": c["A1"], "drive": drive, "sort": c["A4"], "ride": ride, "load": c["A5c"]}

    def bag_risk(self, tag, in_id, out_id, know, now):
        """Return (chance of missing, chance of missing if a van helps)."""
        rows = self._stage_rows(in_id, out_id)
        if tag in know.scans:
            start = know.scans[tag]
            names, before_sort = ["drive", "sort", "ride", "load"], ["drive"]
        else:
            start = know.onblocks[in_id]
            names, before_sort = ["unload", "drive", "sort", "ride", "load"], ["unload", "drive"]

        mean = var = 0.0
        for name in names:
            m, v = tri_mean_var(rows[name])
            mean, var = mean + m, var + v

        door = self.plan["out_sched"][out_id] - self.cfg["A6"]["likely"]
        available = door - start
        p_no = p_exceed(mean, var, available)

        sort_start = start + sum(tri_mean_var(rows[n])[0] for n in before_sort)
        if now > sort_start:  # probably past the point where a van can still help
            return p_no, p_no

        saved_mean, saved_var = tri_mean_var(self.cfg["A19"])
        s = self.cfg["A22"]["likely"]
        p_van = s * p_exceed(mean - saved_mean, var + saved_var, available) + (1 - s) * p_no
        return p_no, p_van

    def step(self, now, know):
        """Look at everything known at minute `now`. Send vans if worth it."""
        cost_miss = self.cfg["A20"]["likely"]
        cost_mission = self.cfg["A21"]["likely"]

        groups = {}
        for tag, (in_id, out_id) in know.routing.items():
            if (in_id, out_id) in self.dispatched or in_id not in know.onblocks:
                continue
            if tag in know.status:  # no-show or rebooked: never rush these
                continue
            if in_id not in self.plan["in_remote"] or out_id not in self.plan["out_remote"]:
                continue
            groups.setdefault((in_id, out_id), []).append(tag)

        for key in sorted(groups):
            van = next((i for i, free in enumerate(self.vans_free_at) if free <= now), None)
            if van is None:
                return
            mission, worth = [], 0.0
            for tag in groups[key]:
                p_no, p_van = self.bag_risk(tag, key[0], key[1], know, now)
                if p_no >= MIN_BAG_RISK:
                    mission.append(tag)
                    worth += (p_no - p_van) * cost_miss
            if mission and worth > cost_mission:
                self.vans_free_at[van] = now + VAN_BUSY_MIN
                self.dispatched[key] = now
                for tag in mission:
                    self.rushed_at[tag] = now
                self.log.append({"minute": now, "inbound": key[0], "outbound": key[1],
                                 "bags": len(mission), "worth_usd": round(worth, 2)})
