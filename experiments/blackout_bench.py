"""Matched-seed hub-blackout benchmark (development only; synthetic maps, NOT the private maps).

  python3 experiments/blackout_bench.py SEED0 N KINDS(comma|all|dark|control) "LABEL=BOT.py[@K=V;K=V]" ... [out=FILE.json]
First label is the reference. A label ending in "-off" plays the same maps with every blackout removed (upper bound).
"""
import ast, hashlib, os, statistics as q
CACHE = os.environ.get("BB_CACHE", "")  # folder for cached results; empty = no cache
import private_suite
from private_suite import *
DARK = ["4_blackout", "C_pads+blackout", "G_all", "multi", "b2b", "overlap", "edge"]
CONTROL = ["1_tight", "3_pads", "5_spoke", "7_hazard"]
BASES = ["1_tight", "3_pads", "2_heavy", "5_spoke", "7_hazard"]

def blackouts(kind, s, r):
    """Blackout schedules that private_suite does not generate."""
    H = [h["id"] for h in s["hubs"]]; out = []
    def add(h, t, L): out.append(dict(id=f"B{len(out)}", hub_id=h, warn_tick=t - 15, start_tick=t, end_tick=t + L))
    if kind == "multi":      # one or two hubs hit again and again, short powered gaps
        for h in r.sample(H, r.choice([1, 2])):
            t = r.randint(20, 40)
            while t < 215: L = r.randint(20, 35); add(h, t, L); t += L + r.randint(8, 25)
    elif kind == "b2b":      # chains of 2-3 outages with 0-2 powered ticks between them; hubs take turns
        t = r.randint(20, 40); i = r.randrange(len(H))
        while t < 205:
            for _ in range(r.choice([2, 3])): L = r.randint(15, 28); add(H[i % len(H)], t, L); t += L + 1 + r.randint(0, 2)
            i += 1; t += r.randint(0, 15)
    elif kind == "overlap":  # all hubs but one dark at the same time, then the set changes; now and then all of them
        t = r.randint(25, 45)
        while t < 200:
            L = r.randint(30, 45); k = len(H) if r.random() < .2 else len(H) - 1
            for h in r.sample(H, k): add(h, t + r.randint(0, 8), L + r.randint(-5, 5))
            t += L + r.randint(12, 30)
    elif kind == "edge":     # many short outages everywhere: arrivals just before / during / after are common
        for h in H:
            t = r.randint(16, 45)
            while t < 215: L = r.randint(8, 16); add(h, t, L); t += L + r.randint(12, 30)
    elif kind == "samehub":  # partly overlapping outages at one and the same hub
        for h in r.sample(H, r.choice([1, 2])):
            t = r.randint(20, 40)
            while t < 205: L = r.randint(18, 30); add(h, t, L); add(h, t + r.randint(4, L), L); t += 2 * L + r.randint(10, 25)
    r.shuffle(out)           # the engine lists blackouts in file order: do not let the order help
    return out

def make(kind, seed):
    if kind in KINDS: return generate(kind, seed)
    s = generate(BASES[seed % len(BASES)], seed); s["id"] = f"{kind}#{seed}"
    s["hub_blackouts"] = blackouts(kind, s, random.Random(f"{kind}-{seed}")); return s

def go(job):
    """Play one map; results are cached by file content, constants, map and generator."""
    label, path, kind, seed, consts = job
    if not CACHE: return play_one(job)
    key = hashlib.sha1(repr((Path(path).read_text(), sorted(consts.items()), kind, seed, label.endswith("-off"))).encode()).hexdigest(); f = Path(CACHE) / f"{key}.json"
    if f.exists(): return {**json.loads(f.read_text()), "tag": label}
    r = play_one(job); f.write_text(json.dumps(r)); return r

def play_one(job):
    label, path, kind, seed, consts = job; m = load(path); old = {k: m.__dict__[k] for k in consts}; m.__dict__.update(consts)
    try:
        s = make(kind, seed)
        if label.endswith("-off"): s["hub_blackouts"] = []
        t0 = time.process_time(); e = Engine(s, record_replay=False); cfg = e.get_init_config(); c0 = m.SkyFleetController(cfg)
        d, err = validate_fleet_draft(c0.select_fleet(cfg), e.fleet_budget, e.max_fleet_size, {h["id"] for h in e.hubs}); assert not err, err
        e = Engine(s, record_replay=False, fleet_draft=d); c = m.SkyFleetController(e.get_init_config()); cpu = mx = 0.0
        if hasattr(c, "oracle"): c.oracle = s["hub_blackouts"]
        B = s["hub_blackouts"]; dark = lambda h, t: any(b["hub_id"] == h and b["start_tick"] <= t <= b["end_tick"] for b in B)
        def soon(h, t):  # ticks of power left at h, and whether that outage is already announced
            z = [(b["start_tick"] - t, b["warn_tick"] <= t) for b in B if b["hub_id"] == h and b["start_tick"] > t]
            return min(z, default=(999, False))
        T = dict.fromkeys("fly charge nopower waitpad yield dark_low dark_ok full idle".split(), 0); stay = {}; ST = {}; where = {}
        for t in range(240):
            obs = e.get_observation(); z = time.process_time(); acts = c.decide(obs); dt = time.process_time() - z; cpu += dt; mx = max(mx, dt)
            lab = {a["drone_id"]: a.get("debug_label", "") for a in acts}; pre = {x["id"]: x["battery"] for x in e.drones}; e.step(acts)
            for x in e.drones:
                i = x["id"]
                if x["crashed"]: continue
                h = next((h["id"] for h in e.hubs if math.hypot(h["x"] - x["x"], h["y"] - x["y"]) <= 25), None); frac = pre[i] / x["max_battery"]
                if h is None or x["status"] not in ("CHARGING", "NO_POWER", "WAITING_PAD", "DOCKED", "IDLE"):
                    T["fly"] += 1
                    if h is None: where.pop(i, None)
                elif x["status"] == "CHARGING": T["charge"] += 1
                elif x["status"] == "NO_POWER": T["nopower"] += 1
                elif x["status"] == "WAITING_PAD": T["waitpad"] += 1
                elif dark(h, t) and frac < .97: T["dark_low" if frac < .5 else "dark_ok"] += 1
                elif lab.get(i) == "yield_pad": T["yield"] += 1
                elif frac >= .97: T["full"] += 1
                else: T["idle"] += 1
                if h and where.get(i, (None,))[0] != h:  # landed: in which phase of the outage cycle?
                    left, known = soon(h, t + 1)
                    ph = "during" if dark(h, t + 1) else (("before_known" if known else "before_unknown") if left <= 12 else "after" if dark(h, t - 4) else "clear")
                    where[i] = (h, ph); a = stay.setdefault(ph, [0, 0]); a[0] += 1
                elif h and x["status"] in ("CHARGING", "NO_POWER", "WAITING_PAD", "DOCKED", "IDLE"): stay[where[i][1]][1] += 1
    finally: m.__dict__.update(old)
    g = e.get_score(); u = g["stats"]
    late = sum(o["status"] == "DELIVERED" for o in e._all_orders) - u["ontime_orders"]
    return dict(tag=label, kind=kind, seed=seed, score=g["total_score"], deliv=u["delivered_orders"], total=u["total_orders"], ontime=u["ontime_orders"], late=late, crash=u["crashed_drones"],
        nfz=u["nfz_violations"], inv=u["invalid_actions"], fb=c.fallbacks, cpu=cpu, mx=mx, n=len(e.drones), T=T, stay=stay, recon=[u["recon_scanned"], u["recon_total"]])

def show(R, T, K):
    for t in T:
        r = [x for x in R if x["tag"] == t]; a = lambda g: q.mean(map(g, r)); v = sorted(x["score"] for x in r)
        print(f"{t:<12} n {len(r)} score {q.mean(v):.1f} worst {v[0]:.0f} w20 {q.mean(v[:max(1, len(v)//5)]):.1f} deliv {a(lambda x:x['deliv']):.1f}/{a(lambda x:x['total']):.0f} ontime {a(lambda x:x['ontime']):.1f} ({100*sum(x['ontime'] for x in r)/sum(x['deliv'] for x in r):.1f}%) cr {sum(x['crash'] for x in r)} nfz {sum(x['nfz'] for x in r)} inv {sum(x['inv'] for x in r)} fb {sum(x['fb'] for x in r)} cpu {a(lambda x:x['cpu']):.1f}/{max(x['cpu'] for x in r):.1f} tick {max(x['mx'] for x in r):.2f} recon {sum(x['recon'][0] for x in r)}/{sum(x['recon'][1] for x in r)}")
        print("     ticks/map: " + " ".join(f"{k} {a(lambda x:x['T'][k]):.0f}" for k in r[0]["T"]) + "  | landings(n/map, ground ticks each): " + "  ".join(f"{p} {sum(x['stay'].get(p,[0,0])[0] for x in r)/len(r):.1f},{sum(x['stay'].get(p,[0,0])[1] for x in r)/max(1,sum(x['stay'].get(p,[0,0])[0] for x in r)):.1f}" for p in ("clear", "before_unknown", "before_known", "during", "after")))
    D = {(x["tag"], x["kind"], x["seed"]): x["score"] for x in R}
    for t in T[1:]:
        for name, ks in (("ALL", K), ("dark", [k for k in K if k in DARK]), ("control", [k for k in K if k in CONTROL])):
            z = [D[x] - D[(T[0],) + x[1:]] for x in D if x[0] == t and x[1] in ks]
            if len(z) < 2: continue
            lo = lambda g: (lambda v: (v[0], q.mean(v[:max(1, len(v)//5)])))(sorted(D[x] for x in D if x[0] == g and x[1] in ks)); A, B = lo(T[0]), lo(t)
            print(f"{t} vs {T[0]} {name:<8} {q.mean(z):+.1f} +/- {q.stdev(z)/len(z)**.5:.1f} (n={len(z)})  worst {A[0]:.0f}->{B[0]:.0f}  w20 {A[1]:.1f}->{B[1]:.1f}  biggest drop {min(z):+.0f}  up/down/same {sum(v>=.5 for v in z)}/{sum(v<=-.5 for v in z)}/{sum(abs(v)<.5 for v in z)}")
        print("     " + "  ".join(f"{k}:{q.mean(D[x]-D[(T[0],)+x[1:]] for x in D if x[0]==t and x[1]==k):+.1f}" for k in K))

if __name__ == "__main__":
    s0, n, K = int(sys.argv[1]), int(sys.argv[2]), {"all": DARK + CONTROL, "dark": DARK, "control": CONTROL}.get(sys.argv[3]) or sys.argv[3].split(","); J, T, out = [], [], None
    for a in sys.argv[4:]:
        t, _, b = a.partition("=")
        if t == "out": out = b; continue
        p, _, c = b.partition("@"); T.append(t); C = {x.split("=")[0]: ast.literal_eval(x.split("=")[1]) for x in c.split(";") if x}
        J += [(t, p, k, s, C) for k in K for s in range(s0, s0 + n)]
    with mp.get_context("fork").Pool(4) as p: R = p.map(go, J, 1)
    if out: Path(out).write_text(json.dumps(R))
    show(R, T, K)
