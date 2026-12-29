"""Matched-seed heavy-cargo benchmark: heavy_bench.py SEED0 N KINDS(comma|all) "LABEL=BOT[@K=V;K=V]" ...  (first = reference)"""
import ast, statistics as q
import private_suite
from private_suite import *
COST = {"S": 80, "R": 110, "H": 150}
def go(job):
    """play() plus what each drone class delivered; constants not named by a config are reset to the file's own."""
    label, path, kind, seed, consts = job; box = []
    class Spy(Engine):
        def __init__(self, *a, **k): super().__init__(*a, **k); box.append(self)
    private_suite.Engine = Spy; m = load(path); old = {k: m.__dict__[k] for k in consts}
    try: x = play((label, path, kind, seed, None, None, consts))
    finally: m.__dict__.update(old); private_suite.Engine = Engine
    e = box[-1]; by = {}
    for v in e.events:
        if v["type"] == "DELIVERY": c = v["drone_id"][-1]; w = e._order_map[v["order_id"]]["weight"] > 7.5; a = by.setdefault(c, [0, 0, 0.0]); a[w] += 1; a[2] += v["points"]
    x["by"] = by; return x
if __name__ == "__main__":
    s0, n, K = int(sys.argv[1]), int(sys.argv[2]), KINDS if sys.argv[3] == "all" else sys.argv[3].split(","); J, T = [], []
    for a in sys.argv[4:]:
        t, _, b = a.partition("="); p, _, c = b.partition("@"); T.append(t)
        J += [(t, p, k, s, {x.split("=")[0]: ast.literal_eval(x.split("=")[1]) for x in c.split(";") if x}) for k in K for s in range(s0, s0 + n)]
    with mp.get_context("fork").Pool(3) as p: R = p.map(go, J, 1)
    for t in T:
        r = [x for x in R if x["tag"] == t]; a = lambda g: q.mean(map(g, r)); by = {}
        for x in r:
            for c in "SRH":
                z = by.setdefault(c, [0, 0, 0, 0.0]); z[0] += x["fleet"].count(c); v = x["by"].get(c, [0, 0, 0.0]); z[1] += v[0]; z[2] += v[1]; z[3] += v[2]
        print(f"{t:<14} score {a(lambda x:x['score']):.1f} min {min(x['score'] for x in r):.0f} heavy {sum(x['heavy'][0] for x in r)}/{sum(x['heavy'][1] for x in r)} deliv {a(lambda x:x['deliv'][0]):.1f} ontime {a(lambda x:x['ontime']):.1f} idle% {a(lambda x:x['idle']):.0f} cr {sum(x['crash'] for x in r)} nfz {sum(x['nfz'] for x in r)} inv {sum(x['inv'] for x in r)} fb {sum(x['fb'] for x in r)} cpu {max(x['cpu'] for x in r)}")
        print("     per drone (light+heavy orders, points, points per 100 credits): " + "  ".join(f"{c}: {z[1]/z[0]:.1f}+{z[2]/z[0]:.1f}, {z[3]/z[0]:.0f}, {100*z[3]/z[0]/COST[c]:.0f}" for c, z in by.items() if z[0]))
        print("     fleets: " + ", ".join(sorted({f"{x['budget']}:{x['fleet']}(${sum(COST[c] for c in x['fleet'])})" for x in r})))
    for t in T[1:]:
        paired(R, T[0], t); D = {(x["tag"], x["kind"], x["seed"]): x["score"] for x in R}
        print("     " + "  ".join(f"{k}:{q.mean(D[t, k, s] - D[T[0], k, s] for s in range(s0, s0 + n)):+.0f}" for k in K))
