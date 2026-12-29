"""Break down empty flying. unavoidable = last drop -> nearest hub (orders exist only at hubs)."""
import sys, math
from bench import *
def one(job):
    path, name, k = job; m = load(path); s = scenario(name, k); e = Engine(s, record_replay=False); cfg = e.get_init_config()
    e = Engine(s, record_replay=False, fleet_draft=m.SkyFleetController(cfg).select_fleet(cfg)); c = m.SkyFleetController(e.get_init_config())
    H = e.hubs; D = lambda a, b: math.hypot(a["x"] - b["x"], a["y"] - b["y"])
    st = {d["id"]: dict(hub=None, drop=None, legs=0) for d in e.drones}
    z = dict(moves=0, empty=0, extra_drop=0, hubhop=0, trips=0, stops=0, wait=0, avail=0, back=0, same=0)
    for _ in range(240):
        a = {x["drone_id"]: x for x in c.decide(e.get_observation())}
        ids = {o["id"]: o for o in e._all_orders}
        z["avail"] += sum(o["status"] == "AVAILABLE" for o in e._all_orders)
        pre = {d["id"]: (d["x"], d["y"], bool(d["cargo"])) for d in e.drones}
        e.step(list(a.values()))
        for d in e.drones:
            q = st[d["id"]]; x, y, had = pre[d["id"]]
            if d["status"] == "MOVING":
                z["moves"] += 1
                if not had: z["empty"] += 1; q["legs"] += 1
            if d["status"] == "DELIVERING":
                z["stops"] += 1
                if not d["cargo"]: q["drop"] = (d["x"], d["y"]); q["legs"] = 0; q["hub"] = None
            if d["status"] == "LOADING":
                z["trips"] += 1
                if q["legs"]:
                    if q["drop"]:
                        p = dict(x=q["drop"][0], y=q["drop"][1]); near = min(D(p, h) for h in H); here = min(H, key=lambda h: D(d, h))
                        z["back"] += 1; z["same"] += D(p, here) < near + 1; best = near / d["max_speed"]; z["extra_drop"] += max(0, q["legs"] - math.ceil(best))
                    else: z["hubhop"] += q["legs"]
                q["legs"] = 0; q["drop"] = None
    z["score"] = e.get_score()["total_score"]; return name, z
if __name__ == "__main__":
    nv, s0 = int(sys.argv[2]), int(sys.argv[3])
    with mp.get_context("fork").Pool(7) as p: R = p.map(one, [(sys.argv[1], n, k) for n in MAPS for k in [None, *range(s0, s0 + nv)]], 1)
    for n in MAPS + ["ALL"]:
        z = [r for m, r in R if n in (m, "ALL")]; t = lambda f: sum(r[f] for r in z)
        print(f"{n[:6]}: empty {100*t('empty')/t('moves'):.0f}% of flying; avoidable detour to a farther hub {100*(t('extra_drop')+t('hubhop'))/t('moves'):.0f}%; stops/trip {t('stops')/t('trips'):.2f}; trips/map {t('trips')/len(z):.0f}; next load at nearest hub {100*t('same')/max(1,t('back')):.0f}%; avg waiting orders {t('avail')/240/len(z):.0f}")
