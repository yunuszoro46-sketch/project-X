"""Matched-seed what-if tests. score_lab.py SEED0 N KINDS|all WORKERS "LABEL=BOT[@K=V;K=V]" ... (first = reference; KINDS may include public-map variants as "map")"""
import ast, statistics as q
import bench, heavy_bench
from private_suite import *
def go(j):
    label, path, kind, seed, consts = j
    if kind != "map": return heavy_bench.go(j)
    out = []
    for n in MAPS:
        r = bench.run((label, path, n, seed, None, consts)); out.append(dict(tag=label, kind=n[:6], seed=seed, score=r["score"], comp=list(r["comp"].values()), deliv=[r["deliv"], 0], ontime=r["ontime"], crash=r["crash"], nfz=r["nfz"], inv=r["inv"], fb=r["fallback"], cpu=round(r["cpu"], 1), fleet=r["fleet"]))
    return out
if __name__ == "__main__":
    s0, n, w = int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[4]); K = KINDS if sys.argv[3] == "all" else sys.argv[3].split(","); J, T = [], []
    for a in sys.argv[5:]:
        t, _, b = a.partition("="); p, _, c = b.partition("@"); T.append(t); J += [(t, p, k, s, {x.split("=")[0]: ast.literal_eval(x.split("=", 1)[1]) for x in c.split(";") if x}) for k in K for s in range(s0, s0 + n)]
    J.sort(key=lambda j: (j[2], j[3]))
    with mp.get_context("fork").Pool(w) as p: R = [y for x in p.imap_unordered(go, J, 1) for y in (x if isinstance(x, list) else [x])]
    D = {(x["tag"], x["kind"], x["seed"]): x["score"] for x in R}; keys = sorted({(x["kind"], x["seed"]) for x in R}); m = max(1, len(keys) // 5)
    for t in T:
        r = [x for x in R if x["tag"] == t]; a = lambda g: q.mean(map(g, r)); s = sorted(x["score"] for x in r); d = [D[(t, *k)] - D[(T[0], *k)] for k in keys]
        print(f"{t:<12} {q.mean(s):6.1f} diff {q.mean(d):+5.1f} ± {q.stdev(d) / len(d) ** .5:.1f} up/down/same {sum(x >= .5 for x in d)}/{sum(x <= -.5 for x in d)}/{sum(abs(x) < .5 for x in d)} drop {min(d):.0f} | min {s[0]:.0f} w20 {q.mean(s[:m]):.1f} | comp " + "/".join(f"{a(lambda x: x['comp'][i]):.0f}" for i in range(5)) + f" | deliv {a(lambda x: x['deliv'][0]):.1f} ontime {a(lambda x: x['ontime']):.1f} | cr {sum(x['crash'] for x in r)} nfz {sum(x['nfz'] for x in r)} inv {sum(x['inv'] for x in r)} fb {sum(x['fb'] for x in r)} cpu {max(x['cpu'] for x in r)}")
        if t != T[0]: print("             " + "  ".join(f"{k}:{q.mean(D[t, k, s] - D[T[0], k, s] for kk, s in keys if kk == k):+.0f}" for k in sorted({k for k, _ in keys})))
