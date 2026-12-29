"""Unfamiliar-condition check: budgets, hubs, pads, cargo, priorities and hazards drawn far outside the ranges used for tuning.
extreme_bench.py SEED0 N WORKERS LABEL=BOT[@K=V] ... (synthetic, NOT the private maps)"""
import ast, statistics as q
import private_suite, heavy_bench
from private_suite import *
gen = private_suite.generate
def wild(kind, seed):
    r = random.Random(f"wild-{seed}"); s = gen(r.choice(KINDS), seed); H = s["hubs"]; s["id"] = f"wild#{seed}"
    s["fleet_budget"] = r.choice([400, 500, 550, 800, 850, 1150, 1300, 1500]); s["max_fleet_size"] = r.choice([6, 10, 14])
    for h in H: h["charge_pads"] = r.choice([1, 1, 2, 4])
    O = s["orders"] + s["hidden_orders"]; k = r.choice([.4, 1, 1, 1.8]); mix = r.choice([None, None, "CRITICAL", "STANDARD"])
    for o in O:
        o["weight"] = round(min(15.5, max(.5, o["weight"] * k)), 1)
        if mix and r.random() < .5: o["priority"] = mix
        if r.random() < .3: o["perishable"], o["decay_rate"] = True, round(r.uniform(.02, .05), 3)
    s["orders"] = r.sample(s["orders"], int(len(s["orders"]) * r.choice([.4, .7, 1]))); s["orders"].sort(key=lambda o: (o["spawn_tick"], o["id"]))
    if r.random() < .6:
        s["hub_blackouts"] = []
        for h in H:
            t = r.randint(18, 90)
            while t < 215: L = r.randint(10, 60); s["hub_blackouts"].append(dict(id=f"B{len(s['hub_blackouts'])}", hub_id=h["id"], warn_tick=t - 15, start_tick=t, end_tick=t + L)); t += L + r.randint(10, 80)
    if r.random() < .5:
        for i in range(2): t = r.randint(20, 150); s["no_fly_zones"].append(dict(id=f"X{i}", x=r.uniform(100, 900), y=r.uniform(100, 900), radius=r.uniform(60, 130), warn_tick=t - 15, start_tick=t, end_tick=t + r.randint(30, 80)))
    return s
if __name__ == "__main__":
    private_suite.generate = wild; s0, n, w = map(int, sys.argv[1:4]); J, T = [], []
    for a in sys.argv[4:]:
        t, _, b = a.partition("="); p, _, c = b.partition("@"); T.append(t); J += [(t, p, "wild", s, {x.split("=")[0]: ast.literal_eval(x.split("=")[1]) for x in c.split(";") if x}) for s in range(s0, s0 + n)]
    J.sort(key=lambda j: j[3])
    with mp.get_context("fork").Pool(w) as p: R = p.map(heavy_bench.go, J, 1)
    D = {(x["tag"], x["seed"]): x["score"] for x in R}
    for t in T:
        r = [x for x in R if x["tag"] == t]; s = sorted(x["score"] for x in r); d = [D[t, k] - D[T[0], k] for k in range(s0, s0 + n)]
        print(f"{t:<8} mean {q.mean(s):.1f} diff {q.mean(d):+.1f} ± {q.stdev(d) / n ** .5:.1f} up/down/same {sum(x >= .5 for x in d)}/{sum(x <= -.5 for x in d)}/{sum(abs(x) < .5 for x in d)} drop {min(d):.0f} min {s[0]:.0f} w20 {q.mean(s[:n // 5]):.1f} deliv {q.mean(x['deliv'][0] for x in r):.1f} ontime {q.mean(x['ontime'] for x in r):.1f} crash {sum(x['crash'] for x in r)} nfz {sum(x['nfz'] for x in r)} inv {sum(x['inv'] for x in r)} fallback {sum(x['fb'] for x in r)} cpu {max(x['cpu'] for x in r)} tick {max(x['mx'] for x in r)}")
    print("problems:", [(x["tag"], x["seed"], x["fleet"], x["crash"], x["nfz"], x["inv"], x["fb"]) for x in R if x["crash"] or x["nfz"] or x["inv"] or x["fb"]])
