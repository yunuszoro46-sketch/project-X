"""Matched-seed recon benchmark: recon_bench.py plain|windows|storms SEED0 N KINDS(comma|all) BOT[@K=V;K=V] BOT[@K=V] ...   (first bot = reference)
windows = harder zones: short staggered windows, centres pushed to map corners/edges far from hubs."""
import statistics as q
from private_suite import *
import targeted
def windows(s):
    r = random.Random(s["id"] + "w"); H = s["hubs"]
    for i, z in enumerate(s["recon_zones"]):
        z["x"], z["y"] = max(((r.uniform(40, 960), r.uniform(40, 960)) for _ in range(6)), key=lambda p: min(math.hypot(p[0] - h["x"], p[1] - h["y"]) for h in H))
        z["active_tick"] = r.randint(5, 40) + 60 * i; z["expire_tick"] = z["active_tick"] + r.randint(20, 45)
def stormy(s):  # hard zones plus five surging storms aimed at hubs and gale wind
    windows(s); targeted.storms(s)
if __name__ == "__main__":
    f, s0, n, K = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), KINDS if sys.argv[4] == "all" else sys.argv[4].split(","); J = []; T = []
    for a in sys.argv[5:]:
        p, _, g = a.partition("@"); t = Path(p).stem.replace("commit_crew_", "") + ("@" + g if g else ""); T.append(t); J += suite(t, p, s0, n, K, None, {"windows": windows, "storms": stormy}.get(f), {k: float(v) for k, v in (c.split("=") for c in g.split(";"))} if g else None)
    R = play_all(J); keep = {(k, s) for k in K for s in range(s0, s0 + n) if any(r["recon"][1] for r in R if (r["kind"], r["seed"]) == (k, s))}
    R = [r for r in R if (r["kind"], r["seed"]) in keep]; print(f"{len(keep)} maps with recon zones")
    for t in T:
        r = [x for x in R if x["tag"] == t]; a = lambda g: q.mean(map(g, r))
        print(f"{t:<30} score {a(lambda x:x['score']):.1f} zones {sum(x['recon'][0] for x in r)}/{sum(x['recon'][1] for x in r)} deliv {a(lambda x:x['deliv'][0]):.1f} ontime {a(lambda x:x['ontime']):.1f} val/sla/eff/safe/early {'/'.join('%.0f'%a(lambda x:x['comp'][i]) for i in range(5))} cr {sum(x['crash'] for x in r)} nfz {sum(x['nfz'] for x in r)} inv {sum(x['inv'] for x in r)} fb {sum(x['fb'] for x in r)} cpu {max(x['cpu'] for x in r)} tick {max(x['mx'] for x in r)}")
    for t in T[1:]: paired(R, T[0], t)
    for t in T[1:]:
        for k in K:
            d = [x["score"] - next(y["score"] for y in R if y["tag"] == T[0] and (y["kind"], y["seed"]) == (k, x["seed"])) for x in R if x["tag"] == t and x["kind"] == k]
            if d: print(f"   {t} {k}: {q.mean(d):+.1f} (n={len(d)}, min {min(d):+.0f})")
