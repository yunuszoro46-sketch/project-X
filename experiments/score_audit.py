"""Where do the points go? Splits every lost point by cause. score_audit.py BOT.py SEED0 N [kinds|all] [workers]
Private-like synthetic maps (private_suite.py), not the hidden ones. Order losses add up exactly to 700 - (delivery + on-time points)."""
import statistics as q
import private_suite
from private_suite import *
from skyfleet.helpers import DRONE_SPECS
def audit(job):
    path, kind, seed = job; box, tr = [], dict(empty=0, loaded=0, charge=0, blocked=0, dock_dark=0, dock_low=0, dock_ready=0, hover=0, other=0); land = []; loads = [0, 0]; hist = {}
    class Spy(Engine):
        def __init__(self, *a, **k): super().__init__(*a, **k); box.append(self)
        def step(self, acts):
            pre = {d["id"]: (d["status"], bool(d["cargo"])) for d in self.drones}; out = super().step(acts)
            avail = sum(o["status"] == "AVAILABLE" for o in self._all_orders)
            for d in self.drones:
                if d["crashed"]: continue
                s = d["status"]; dock = self._is_at_hub(d) is not None
                k = ("loaded" if pre[d["id"]][1] else "empty") if s in ("MOVING", "DELIVERING") else "charge" if s == "CHARGING" else "blocked" if s in ("WAITING_PAD", "NO_POWER") else ("dock_ready" if d["battery"] > .9 * d["max_battery"] else "dock_dark" if self._hub_power_info(self._is_at_hub(d)["id"])["power_status"] == "OUTAGE" else "dock_low") if s in ("DOCKED", "IDLE") and dock else "hover" if s in ("HOVER", "IDLE") else "other"
                tr[k] += 1
                if s == "LOADING": loads[0] += 1; loads[1] += len(d["cargo"])
                if s == "MOVING" and dock and hist.get(d["id"]) is False: land.append(d["battery"])
                hist[d["id"]] = dock
            return out
    private_suite.Engine = Spy
    try: x = play(("a", path, kind, seed, None, None, {}))
    finally: private_suite.Engine = Engine
    e = box[-1]; A = e._all_orders; T = sum(o["base_reward"] * PW[o["priority"]] for o in A); H = e._hub_map; cap = max(d["max_payload"] for d in e.drones)
    L = {}; P = {}; O = []; early = [0.0, 0.0]; C = {}
    def lose(c, v, p):
        if v: O.append([c, round(v, 2), p, o["weight"], int(o["perishable"]), round(d), o["id"]])
        L[c] = L.get(c, 0) + v; P[c, p] = P.get((c, p), 0) + v
    for o in A:
        val = 700 * o["base_reward"] * PW[o["priority"]] / T; p = o["priority"][:4]; h = H[o["origin_hub_id"]]; d = math.hypot(o["x"] - h["x"], o["y"] - h["y"]); z = C.setdefault(p, [0, 0, 0, 0.0, 0]); z[0] += 1
        if o["status"] == "HIDDEN": lose("hidden, never revealed", val, p); continue
        cls = [s for s in DRONE_SPECS.values() if s["max_payload"] >= o["weight"]]; fast = o["spawn_tick"] + 1 + math.ceil(max(0, d - 15) / max(s["max_speed"] for s in cls)); end = o["deadline_tick"]
        if p != "STAN": early[1] += val / 700 * 60 * max(0, end - fast) / max(1, end - o["spawn_tick"])
        if o["status"] == "DELIVERED":
            z[1] += 1; t = o["delivered_tick"]; f = o["delivered_freshness"]; un = min(1 - f, o["decay_rate"] * max(0, fast - o["spawn_tick"] - 1)) if o["perishable"] else 0; lose("freshness: unavoidable flight time", val * un, p); lose("freshness: extra time aboard", val * (1 - f - un), p); z[4] += t - o["spawn_tick"]
            if t > end: lose("late delivery", val * f * 475 / 700, p)
            else:
                z[2] += 1; fr = max(0, end - t) / max(1, end - o["spawn_tick"])
                if p != "STAN": early[0] += val / 700 * 60 * f * fr
        elif o["weight"] > cap: lose("missed: no drone can lift it", val, p)
        elif fast > min(239, o["expire_tick"]): lose("missed: spawned too late to reach", val, p)
        elif o["weight"] > 7.5: lose("missed: heavy, HEAVY busy", val, p)
        elif not any(2 * d / s["max_speed"] * (s["base_drain"] + .035 * s["max_speed"]) * .5 + d / s["max_speed"] * (s["base_drain"] + .035 * s["max_speed"] + .12 * o["weight"]) * .5 < s["max_battery"] for s in cls): lose("missed: out of range", val, p)
        else: lose(f"missed: light, fleet busy", val, p)
    x.update(O=O, L=L, P={f"{c}|{p}": v for (c, p), v in P.items()}, early=early, tr=tr, land=land, loads=loads, C=C, work=e.useful_work, bat=e.get_score()["stats"]["total_battery_used"], T=T); return x
if __name__ == "__main__":
    path, s0, n = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); K = KINDS if len(sys.argv) < 5 or sys.argv[4] == "all" else sys.argv[4].split(","); w = int(sys.argv[5]) if len(sys.argv) > 5 else 2
    with mp.get_context("fork").Pool(w) as p: R = p.map(audit, [(path, k, s) for k in K for s in range(s0, s0 + n)], 1)
    low = sorted(R, key=lambda x: x["score"])[:max(1, len(R) // 5)]
    for name, r in (("ALL", R), ("WORST 20%", low)):
        a = lambda g: q.mean(map(g, r)); print(f"== {name} n={len(r)} score {a(lambda x: x['score']):.1f} | delivery {a(lambda x: x['comp'][0]):.0f}/450 on-time {a(lambda x: x['comp'][1]):.0f}/250 efficiency {a(lambda x: x['comp'][2]):.0f}/175 safety {a(lambda x: x['comp'][3]):.0f}/125 early {a(lambda x: x['comp'][4]):.1f}/60 (reachable ceiling {a(lambda x: x['early'][1]):.1f})")
        for c in sorted({c for x in r for c in x["L"]}, key=lambda c: -a(lambda x: x["L"].get(c, 0))): print(f"   {c:<36}{a(lambda x: x['L'].get(c, 0)):6.1f} pts   " + "  ".join(f"{p} {a(lambda x: x['P'].get(f'{c}|{p}', 0)):.1f}" for p in ("CRIT", "URGE", "STAN")))
    N = sum(sum(x["tr"].values()) for x in R); print("drone time: " + "  ".join(f"{k} {100 * sum(x['tr'][k] for x in R) / N:.1f}%" for k in R[0]["tr"]))
    for p in ("CRIT", "URGE", "STAN"): z = [sum(x["C"].get(p, [0] * 5)[i] for x in R) for i in range(5)]; print(f"{p}: {z[0]} orders, delivered {100 * z[1] / z[0]:.0f}%, on time {100 * z[2] / z[0]:.0f}%, mean spawn-to-drop {z[4] / max(1, z[1]):.0f} ticks")
    b = sorted(v for x in R for v in x["land"]); print(f"landing battery: n {len(b)} p5 {b[len(b) // 20]:.0f} median {q.median(b):.0f} p90 {b[9 * len(b) // 10]:.0f}  orders per load {sum(x['loads'][1] for x in R) / sum(x['loads'][0] for x in R):.2f}  work/battery {sum(x['work'] for x in R) / sum(x['bat'] for x in R):.1f}  mean work {q.mean(x['work'] for x in R):.0f} battery {q.mean(x['bat'] for x in R):.0f} T {q.mean(x['T'] for x in R):.0f}")
    print("score by kind: " + "  ".join(f"{k} {q.mean(x['score'] for x in R if x['kind'] == k):.0f}" for k in K))
