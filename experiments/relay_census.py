"""Which orders can no single trip deliver, would a relay make them possible, and what is it worth at best?
  python3 experiments/relay_census.py SEED0 N KINDS(comma|all) [public]
Environment RATE=0.5 prices drone time at half the average instead (default 1).
Best case on purpose: calm weather, loaded the tick it spawns, full battery, 7 battery in reserve. Prices time at the
average points per drone-tick V7 earns on the same map. All values are score points per map."""
import os, statistics as q
from private_suite import *
from bench import scenario
SPEC = Engine.__init__.__globals__["DRONE_SPECS"]; V7 = str(ROOT / "experiments/commit_crew_v7_recon.py")
def leg(cls, ax, ay, bx, by, r, load):
    d = max(0.0, math.hypot(bx - ax, by - ay) - r); s = SPEC[cls]; n = math.ceil(d / s["max_speed"])
    return n, n * (s["base_drain"] + .12 * load) + .035 * d
def go(job):
    kind, seed = job; m = load(V7); s = scenario(kind[4:], None) if kind.startswith("pub:") else generate(kind, seed)
    e = Engine(s, record_replay=False); cfg = e.get_init_config(); f = m.SkyFleetController(cfg).select_fleet(cfg)
    e = Engine(s, record_replay=False, fleet_draft=f); c = m.SkyFleetController(e.get_init_config())
    H = e.hubs; at = {d["id"]: (e._is_at_hub(d)["id"], 0) for d in e.drones}; hops, use = [], {}
    for t in range(240):
        e.step(c.decide(e.get_observation()))
        for d in e.drones:
            use[d["status"]] = use.get(d["status"], 0) + 1
            if d["crashed"]: continue
            if d["cargo"]: at[d["id"]] = None; continue
            h = e._is_at_hub(d)
            if h:
                p = at[d["id"]]
                if p and p[0] != h["id"]: hops.append((p[0], h["id"], p[1], t, d["drone_class"]))
                at[d["id"]] = (h["id"], t)
    g = e.get_score(); O = e._all_orders; T = sum(o["base_reward"] * PW[o["priority"]] for o in O)
    earned = g["components"]["delivery_value"] + g["components"]["ontime_sla"]
    rate = float(os.environ.get("RATE", 1)) * earned / (240 * len(e.drones)); R = dict(kind=kind, seed=seed, score=g["total_score"], n=len(O), rate=rate, hops=len(hops), hoptick=sum(b - a for _, _, a, b, _ in hops), ticks=240 * len(e.drones))
    for k in ("bad", "bad_weight", "bad_range", "bad_time", "bad_relay", "bad_relay_ontime", "bad_self", "bad_pts", "bad_net", "bad_free", "short_net", "short_free", "n_free", "short_undel"): R[k] = 0
    classes = sorted({d["drone_class"] for d in e.drones})
    def val(o, t, first):
        fr = max(.35, 1 - o["decay_rate"] * (t - first)) if o["perishable"] else 1.0
        return o["base_reward"] * PW[o["priority"]] * fr / T * (700 if t <= o["deadline_tick"] else 225 if t <= o["expire_tick"] and t < 240 else 0)
    def last(o, h, t, need=0):  # best final trip from hub h loaded at t: (points, ticks used, class, tick)
        for cls in classes:
            sp = SPEC[cls]
            if o["weight"] > sp["max_payload"]: continue
            n, en = leg(cls, h["x"], h["y"], o["x"], o["y"], 19.5, o["weight"]); b = min(leg(cls, o["x"], o["y"], k["x"], k["y"], 24.5, 0) for k in H)
            ok = en + b[1] + .3 <= sp["max_battery"] - 7
            yield ok, t + 1 + n, n + b[0] + 2, cls, en + b[1] + .3
    for o in O:
        o = dict(o)
        if o["recon_zone_id"] if "recon_zone_id" in o else False:
            if o["spawn_tick"] is None: o["spawn_tick"], o["deadline_tick"], o["expire_tick"] = 30, 30 + o["rel_deadline"], 30 + o["rel_expire"]
        A = e._hub_map[o["origin_hub_id"]]; sp = o["spawn_tick"]; L = list(last(o, A, sp))
        D = [(val(o, a, sp) - rate * n, val(o, a, sp)) for ok, a, n, _, _ in L if ok and val(o, a, sp) > 0]; direct = max(D, default=None)
        rel = []
        for B in H:
            if B is A: continue
            for cls in classes:
                if o["weight"] > SPEC[cls]["max_payload"]: continue
                n1, e1 = leg(cls, A["x"], A["y"], B["x"], B["y"], 24.5, o["weight"])
                if e1 > SPEC[cls]["max_battery"] - 7: continue
                for ok, a, n2, c2, en in last(o, B, sp + 1 + n1 + 1):  # +1: LOAD, +1: UNLOAD
                    v = val(o, a, sp)
                    if ok and v > 0: rel.append((v - rate * (n2 + n1 + 2), v, a <= o["deadline_tick"], False, 0))
                    if ok and c2 == cls:  # same drone keeps the cargo and recharges at B: no hand-off needed
                        ch = max(0, math.ceil((e1 + en + 7 - SPEC[cls]["max_battery"]) / 9)); v = val(o, a - 1 + ch, sp)
                        if v > 0: rel.append((v - rate * (n1 + n2 + ch), v, True, True, 0))
            for (p, r, a0, b0, cls) in hops:  # a drone V7 really flew empty A -> B: carrying costs only LOAD + UNLOAD ticks
                if p == A["id"] and r == B["id"] and a0 >= sp and o["weight"] <= SPEC[cls]["max_payload"]:
                    for ok, a, n2, c2, en in last(o, B, b0 + 2):
                        v = val(o, a, a0)
                        if ok and v > 0: rel.append((v - rate * (n2 + 2), v, a <= o["deadline_tick"], False, 1))
        best = max(rel, default=None); free = max((r for r in rel if r[4]), default=None)
        if direct is None:
            R["bad"] += 1; lift = [x for x in L]
            R["bad_weight" if not lift else "bad_time" if any(x[0] for x in lift) else "bad_range"] += 1
            if best:
                R["bad_relay"] += 1; R["bad_relay_ontime"] += any(r[2] and not r[3] for r in rel); R["bad_self"] += any(r[3] for r in rel)
                R["bad_pts"] += max(r[1] for r in rel); R["bad_net"] += max(0, best[0]); R["bad_free"] += max(0, free[0]) if free else 0
        else:
            d0 = max(0, direct[0])
            if best and best[0] > d0: R["short_net"] += best[0] - d0; R["short_undel"] += o["status"] != "DELIVERED"
            if free and free[0] > d0: R["short_free"] += free[0] - d0; R["n_free"] += 1
    return R
if __name__ == "__main__":
    s0, n = int(sys.argv[1]), int(sys.argv[2]); K = KINDS if sys.argv[3] == "all" else sys.argv[3].split(",")
    J = [("pub:" + x, 0) for x in MAPS] if "public" in sys.argv else []; J += [(k, s) for k in K for s in range(s0, s0 + n)]
    with mp.get_context("fork").Pool(2) as p: R = p.map(go, J, 1)
    print(f"{'kind':<27}score orders | impossible (weight range time) | relay-feasible ontime self | pts   net  net-on-real-hops | shorten: net  net-on-real-hops(orders) | hops/map  hop-tick%  pts/drone-tick")
    for k in dict.fromkeys(r["kind"] for r in R):
        r = [x for x in R if x["kind"] == k]; S = lambda f: sum(x[f] for x in r); a = lambda f: S(f) / len(r)
        print(f"{k:<27}{a('score'):5.0f} {S('n'):5} | {S('bad'):4} ({S('bad_weight')} {S('bad_range')} {S('bad_time')}) | {S('bad_relay'):3} {S('bad_relay_ontime'):3} {S('bad_self'):3} | {a('bad_pts'):5.1f} {a('bad_net'):5.1f} {a('bad_free'):5.1f} | {a('short_net'):5.1f} {a('short_free'):5.1f} ({a('n_free'):.1f}) | {a('hops'):5.1f} {100*S('hoptick')/S('ticks'):5.1f} {a('rate'):.3f}")
