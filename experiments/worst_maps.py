"""Forensics of the worst maps. worst_maps.py BOT.py SEED0 N WORKERS OUT.json : runs the 14-kind suite, then replays the 10 worst with one obstacle removed at a time.
Removing an obstacle gives a ceiling for fixing it, not a promise. Synthetic maps, not the hidden ones."""
import statistics as q
import private_suite, score_audit
from private_suite import *
gen = private_suite.generate
def rel(s):  # every order starts at the hub nearest its customer: the best any relay could do, for free
    for o in s["orders"] + s["hidden_orders"]: o["hub_id"] = o["origin_hub_id"] = min(s["hubs"], key=lambda h: math.hypot(h["x"] - o["x"], h["y"] - o["y"]))["id"]
def rec(s):
    for z in s["recon_zones"]: z["x"], z["y"] = s["hubs"][0]["x"], s["hubs"][0]["y"]
def pads(s):
    for h in s["hubs"]: h["charge_pads"] = 14
def calm(s): s["storms"], s["no_fly_zones"] = [], []; s["wind_schedule"] = [dict(tick=0, vx=0.0, vy=0.0)]
def light(s):
    for o in s["orders"] + s["hidden_orders"]: o["weight"] = min(o["weight"], 7.5)
FIX = dict(no_blackouts=lambda s: s.update(hub_blackouts=[]), free_pads=pads, no_hazards=calm, free_recon=rec, nearest_hub=rel, max_7_5kg=light, budget_plus_200=lambda s: s.update(fleet_budget=s["fleet_budget"] + 200))
def go(j):
    path, kind, seed, fix = j
    def g(k, s): m = gen(k, s); FIX[fix](m) if fix else None; return m
    private_suite.generate = g
    try: x = score_audit.audit((path, kind, seed))
    finally: private_suite.generate = gen
    x["fix"] = fix; x.pop("land"); return x
if __name__ == "__main__":
    path, s0, n, w, out = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), sys.argv[5]
    with mp.get_context("fork").Pool(w) as p:
        R = p.map(go, [(path, k, s, None) for s in range(s0, s0 + n) for k in KINDS], 1); W = sorted(R, key=lambda x: x["score"])[:10]
        F = p.map(go, [(path, x["kind"], x["seed"], f) for x in W for f in FIX], 1)
    json.dump(dict(all=R, fix=F), open(out, "w")); print(f"{len(R)} maps, mean {q.mean(x['score'] for x in R):.1f}")
    for x in W: print(x["kind"], x["seed"], x["score"], x["fleet"], "gain if removed:", {f: round(y["score"] - x["score"]) for f in FIX for y in F if (y["kind"], y["seed"], y["fix"]) == (x["kind"], x["seed"], f)})
