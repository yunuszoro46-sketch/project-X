"""Matched-seed relay benchmark (2 workers), first config = reference:
  python3 experiments/relay_bench.py OUT.json SEED0 N KINDS(comma|all) "LABEL=BOT[@K=V;K=V]" ...
Results are kept in OUT.json and reused, so adding a config only runs the new one."""
import ast, statistics as q
import private_suite
from private_suite import *
def go(job):
    label, path, kind, seed, consts = job; box = []
    class Spy(Engine):
        def __init__(self, *a, **k): super().__init__(*a, **k); box.append(self); self.loads = []
        def step(self, acts):
            before = {d["id"]: set(d["cargo"]) for d in self.drones}; r = super().step(acts)
            for d in self.drones:
                for o in set(d["cargo"]) - before[d["id"]]: self.loads.append((o, d["id"], d["debug_label"] or ""))
            return r
    private_suite.Engine = Spy; m = load(path); old = {k: m.__dict__[k] for k in consts}
    try: x = play((label, path, kind, seed, None, None, consts))
    finally: m.__dict__.update(old); private_suite.Engine = Engine
    e = box[-1]; O = e._order_map; H = e._hub_map
    att = [(o, d) for o, d, l in e.loads if l.startswith("relay")]; drops = {(o, v["hub_id"]) for v in e.events if v["type"] == "UNLOAD" for o in v["order_ids"] if (o, v["drone_id"]) in att}
    moved = {o for o, h in drops}; who = {}
    for o, d, _ in e.loads: who.setdefault(o, []).append(d)
    hand = {o for o in moved if len(who[o]) > 1 and who[o][-1] != who[o][-2]}; self_ = {o for o in moved if len(who[o]) > 1} - hand
    x.update(relay=[len(att), len(moved), len(hand), len(self_), sum(O[o]["status"] == "DELIVERED" for o in moved), sum(O[o]["status"] == "DELIVERED" for o in hand)]); return x
if __name__ == "__main__":
    out, s0, n, K = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), KINDS if sys.argv[4] == "all" else sys.argv[4].split(",")
    R = json.loads(out.read_text()) if out.exists() else []; done = {(r["tag"], r["kind"], r["seed"]) for r in R}; J, T = [], []
    for a in sys.argv[5:]:
        t, _, b = a.partition("="); p, _, c = b.partition("@"); T.append(t)
        J += [(t, p, k, s, {x.split("=")[0]: ast.literal_eval(x.split("=")[1]) for x in c.split(";") if x}) for k in K for s in range(s0, s0 + n) if (t, k, s) not in done]
    with mp.get_context("fork").Pool(int(__import__("os").environ.get("W", 2))) as p: R += p.map(go, J, 1)
    out.write_text(json.dumps(R)); R = [r for r in R if r["tag"] in T and r["kind"] in K and s0 <= r["seed"] < s0 + n]
    print("relay columns: orders picked up for relay / moved to another hub / then loaded by ANOTHER drone / by the same drone / moved and delivered / handed over and delivered")
    for k in [*K, "ALL"]:
        for t in T:
            r = [x for x in R if x["tag"] == t and k in (x["kind"], "ALL")]; S = lambda f: sum(x[f] for x in r); D = {(x["kind"], x["seed"]): x["score"] for x in R if x["tag"] == T[0]}
            d = [x["score"] - D[x["kind"], x["seed"]] for x in r]; se = q.stdev(d) / len(d) ** .5 if len(d) > 1 else 0
            print(f"{k:<18}{t:<10} score {q.mean(x['score'] for x in r):6.1f} min {min(x['score'] for x in r):4.0f} | {q.mean(d):+5.1f} ± {se:3.1f} | deliv {sum(x['deliv'][0] for x in r)} ontime {S('ontime')} | relay {'/'.join(str(sum(x['relay'][i] for x in r)) for i in range(6))} | cr {S('crash')} nfz {S('nfz')} inv {S('inv')} fb {S('fb')} cpu {max(x['cpu'] for x in r)}")
    for t in T[1:]:
        paired(R, T[0], t); D = {(x["tag"], x["kind"], x["seed"]): x["score"] for x in R}; d = [D[t, k, s] - D[T[0], k, s] for k in K for s in range(s0, s0 + n)]
        print(f"   improved {sum(x >= .5 for x in d)} regressed {sum(x <= -.5 for x in d)} unchanged {sum(abs(x) < .5 for x in d)}")
