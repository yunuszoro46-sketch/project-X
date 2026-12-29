"""Sweep fleets: H heavies + S scouts, rest runners, leftover budget -> scouts."""
import sys
from bench import *
COST = {"SCOUT": 80, "RUNNER": 110, "HEAVY": 150}
class Mix:
    def __init__(s, h, sc): s.h, s.sc = h, sc
    def __call__(s, cfg):
        b, n = cfg["fleet_budget"], {"HEAVY": 0, "SCOUT": 0, "RUNNER": 0}
        for c, want in (("HEAVY", s.h), ("SCOUT", s.sc), ("RUNNER", 99), ("SCOUT", 99)):
            while want and b >= COST[c] and sum(n.values()) < cfg["max_fleet_size"]:
                n[c] += 1; b -= COST[c]; want -= 1
        tot, out = dict(n), []
        while any(n.values()):  # interleave classes across hubs
            c = max(sorted(n), key=lambda c: n[c] / max(1, tot[c])); n[c] -= 1; out.append(c)
        H = [h["id"] for h in cfg["hubs"]]
        return [{"drone_class": c, "home_hub": H[i % len(H)]} for i, c in enumerate(out)]
def table(rows, extra=True):
    summary(rows)
    if extra:
        print(f"\n{'fleet':<12}{'deliv':>7}{'ontime':>7}{'heavy':>12}{'eff':>7}{'fly%':>7}{'chg%':>6}{'pad%':>6}{'idle%':>6}  public fleets")
        for tag in dict.fromkeys(r["tag"] for r in rows):
            R = [r for r in rows if r["tag"] == tag]; a = lambda f: sum(map(f, R)) / len(R)
            print(f"{tag:<12}{a(lambda r:r['deliv']):7.1f}{a(lambda r:r['ontime']):7.1f}{a(lambda r:r['heavy']):6.1f}/{a(lambda r:r['heavy_all']):4.1f} {a(lambda r:r['comp']['energy_efficiency']):7.1f}"
              + "".join(f"{a(lambda r:r[f]):{w}.1f}" for f, w in (("fly",7),("charge",6),("pad",6),("idle",6))) + "  " + " ".join(r["fleet"] for r in R if r["k"] is None))
if __name__ == "__main__":
    bot, nvar, seed0 = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    mixes = [tuple(map(int, x.split(","))) for x in sys.argv[4:]]
    table(run_all([j for h, s in mixes for j in jobs_for(f"H{h} S{s}", bot, nvar, seed0, Mix(h, s))]))
