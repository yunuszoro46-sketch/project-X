"""Representative private-LIKE stress suite (our interpretation of the guide, NOT the hidden maps).

  python3 experiments/private_suite.py OUT.json SEED0 NSEEDS BOT.py [BOT2.py ...]
Layouts, hubs and hazards are generated from scratch. Orders are resampled from public templates
(same distance / weight / reward / deadline / perishability correlations) around the new hubs.
"""
import json, math, random, sys
from bench import *
PW = {"STANDARD": 1, "URGENT": 2, "CRITICAL": 4}
KINDS = ["1_tight", "2_heavy", "3_pads", "4_blackout", "5_spoke", "6_recon", "7_hazard",
         "A_tight+heavy", "B_heavy+long+pads", "C_pads+blackout", "D_spoke+perish", "E_recon+", "F_hazard+pads", "G_all"]
FLAGS = {"A": "12", "B": "253", "C": "34", "D": "5p", "E": "66", "F": "73", "G": "1234567p"}
TEMPLATES = []
for _n in MAPS:
    _s = json.loads((ROOT / "scenarios" / f"{_n}.json").read_text()); _h = {h["id"]: h for h in _s["hubs"]}
    for _o in _s["orders"]:
        TEMPLATES.append((math.hypot(_o["x"] - _h[_o["hub_id"]]["x"], _o["y"] - _h[_o["hub_id"]]["y"]), _o))

def generate(kind, seed):
    f = FLAGS.get(kind[0], kind[0]); r = random.Random(f"{kind}-{seed}")
    n = r.choice([2, 3, 4, 5]) if "7" in f else r.choice([3, 3, 4]); hubs = []
    if "5" in f:  # hub-and-spoke: a central relay hub, staging hubs on the rim
        a0 = r.uniform(0, 6.28); hubs.append((500 + r.uniform(-60, 60), 500 + r.uniform(-60, 60)))
        hubs += [(500 + 370 * math.cos(a0 + 6.283 * i / (n - 1)), 500 + 370 * math.sin(a0 + 6.283 * i / (n - 1))) for i in range(n - 1)]
    while len(hubs) < n:
        p = (r.uniform(120, 880), r.uniform(120, 880))
        if all(math.dist(p, q) > 260 for q in hubs): hubs.append(p)
    ids = [f"{r.choice('ABKQZ')}{r.randint(10, 99)}-{i}" for i in range(n)]  # never H1, H2, ...
    H = [dict(id=i, name=i, x=round(x, 1), y=round(y, 1), charge_pads=1 if "3" in f else r.choice([2, 2, 3])) for i, (x, y) in zip(ids, hubs)]
    def order(oid, spawn, hub, far=False):
        while True:
            d, t = r.choice(TEMPLATES)
            if far != (d > 560): continue
            for _ in range(40):
                a = r.uniform(0, 6.283); x, y = hub["x"] + d * math.cos(a), hub["y"] + d * math.sin(a)
                if 25 <= x <= 975 and 25 <= y <= 975: break
            else: continue
            w = t["weight"] * (r.uniform(1.2, 2.0) if "2" in f else 1.0); per = t["perishable"]; dr = t["decay_rate"]
            if "p" in f and not per and r.random() < .5: per, dr = True, round(r.uniform(.02, .035), 3)
            return dict(id=oid, x=round(x, 1), y=round(y, 1), hub_id=hub["id"], origin_hub_id=hub["id"], weight=round(min(15.5, w), 1), priority=t["priority"],
                spawn_tick=spawn, deadline_tick=spawn + t["deadline_tick"] - t["spawn_tick"], expire_tick=spawn + t["expire_tick"] - t["spawn_tick"],
                base_reward=t["base_reward"], perishable=per, decay_rate=dr)
    O = []
    for i in range(r.randint(145, 200)):
        far = "5" in f and r.random() < .5; O.append(order(f"O{i:03d}", r.randint(0, 205), r.choice(H[1:] if far else H), far))
    O.sort(key=lambda o: (o["spawn_tick"], o["id"]))
    zones, hidden = [], []
    for z in range(3 if "6" in f else r.choice([0, 1])):
        for _ in range(200):
            x, y = r.uniform(80, 920), r.uniform(80, 920)
            if min(math.hypot(x - h["x"], y - h["y"]) for h in H) > (260 if f.count("6") > 1 else 200): break
        at = r.randint(15, 60); big = "6" in f; zones.append(dict(id=f"RZ{z}", x=x, y=y, radius=r.uniform(110, 160) if big else 80, active_tick=at, expire_tick=at + r.randint(80, 150)))
        for j in range(r.randint(9, 15) if big else 6):
            o = order(f"R{z}_{j:02d}", 0, min(H, key=lambda h: math.hypot(h["x"] - x, h["y"] - y)))
            o["rel_deadline"], o["rel_expire"] = o.pop("deadline_tick"), o.pop("expire_tick"); o.pop("spawn_tick"); o["recon_zone_id"] = f"RZ{z}"; hidden.append(o)
    storms, hard = [], "7" in f
    for i in range(3 if hard else r.choice([1, 1, 2])):
        rad = r.uniform(75, 100); sg = []
        if hard or r.random() < .5:
            t = r.randint(40, 120); sg = [dict(warn_tick=t - 10, start_tick=t, end_tick=t + r.randint(35, 55), surge_radius=rad * r.uniform(1.3, 1.55))]
        storms.append(dict(id=f"S{i}", x=r.uniform(100, 900), y=r.uniform(100, 900), vx=r.uniform(-3, 3), vy=r.uniform(-3, 3), radius=rad, surges=sg))
    nfz = []
    for i in range(3 if hard else 1):
        t = r.randint(30, 60) + 55 * i; h = r.choice(H)
        x, y = (h["x"] + r.uniform(-60, 60), h["y"] + r.uniform(-60, 60)) if hard and i == 1 else (r.uniform(200, 800), r.uniform(200, 800))
        nfz.append(dict(id=f"N{i}", x=x, y=y, radius=r.uniform(75, 105), warn_tick=t - 15, start_tick=t, end_tick=t + r.randint(50, 75)))
    bo = []
    if "4" in f:  # rotating, slightly overlapping, every hub hit, wraps round
        t = r.randint(25, 45); i = 0
        while t < 200:
            L = r.randint(35, 55); bo.append(dict(id=f"B{i}", hub_id=H[i % n]["id"], warn_tick=t - 15, start_tick=t, end_tick=t + L)); t += L - r.randint(0, 12); i += 1
    v = 20 if hard else 13; wind = [dict(tick=t, vx=round(r.uniform(-v, v), 1), vy=round(r.uniform(-v, v), 1)) for t in (0, *sorted(r.sample(range(40, 210), 3)))]
    b = r.choice([600, 650, 700, 750]) if "1" in f else r.choice([950, 1000, 1050])
    return dict(id=f"{kind}#{seed}", name=kind, biome="archipelago", seed=1, max_ticks=240, fleet_budget=b, max_fleet_size=14, default_fleet=[dict(drone_class="SCOUT", home_hub=ids[0])],
        hubs=H, storms=storms, wind_schedule=wind, no_fly_zones=nfz, hub_blackouts=bo, recon_zones=zones, orders=O, hidden_orders=hidden)

def play(job):
    tag, path, kind, seed, fleet, tweak, consts = job
    m = load(path); m.__dict__.update(consts); s = generate(kind, seed)
    if tweak: tweak(s)
    e = Engine(s, record_replay=False); cfg = e.get_init_config(); d = fleet(cfg) if fleet else m.SkyFleetController(cfg).select_fleet(cfg)
    d, err = validate_fleet_draft(d, e.fleet_budget, e.max_fleet_size, {h["id"] for h in e.hubs}); assert not err, err
    e = Engine(s, record_replay=False, fleet_draft=d); c = m.SkyFleetController(e.get_init_config()); st = {}; cpu = mx = 0.0
    for _ in range(240):
        obs = e.get_observation(); t0 = time.process_time(); a = c.decide(obs); dt = time.process_time() - t0; cpu += dt; mx = max(mx, dt); e.step(a)
        for q in e.drones: st[q["status"]] = st.get(q["status"], 0) + 1
    g = e.get_score(); t = g["stats"]; A = e._all_orders; ok = lambda o: o["status"] == "DELIVERED"; N = len(e.drones) * 240; val = lambda L: sum(o["base_reward"] * PW[o["priority"]] for o in L); T = val(A)
    cap = max(q["max_payload"] for q in e.drones); frac = lambda L: [sum(map(ok, L)), len(L)]; per = [o["delivered_freshness"] for o in A if ok(o) and o["perishable"]]; H = e._hub_map
    od = lambda o: math.hypot(o["x"] - H[o["origin_hub_id"]]["x"], o["y"] - H[o["origin_hub_id"]]["y"])
    return dict(tag=tag, kind=kind, seed=seed, score=g["total_score"], comp=list(g["components"].values()), deliv=[t["delivered_orders"], t["total_orders"]], ontime=t["ontime_orders"],
        crit=frac([o for o in A if o["priority"] == "CRITICAL"]), urg=frac([o for o in A if o["priority"] == "URGENT"]), heavy=frac([o for o in A if o["weight"] > 7.5]), far=frac([o for o in A if od(o) > 560]),
        fresh=round(sum(per) / len(per), 3) if per else None, hv_lost=sum(not ok(o) and o["priority"] == "CRITICAL" for o in A),
        lost=dict(hidden=val([o for o in A if o["status"] == "HIDDEN"]) / T, heavy=val([o for o in A if not ok(o) and o["status"] != "HIDDEN" and o["weight"] > 7.5]) / T, far=val([o for o in A if not ok(o) and od(o) > 560]) / T, total=val([o for o in A if not ok(o)]) / T),
        recon=[t["recon_scanned"], t["recon_total"]], crash=t["crashed_drones"], nfz=t["nfz_violations"], inv=t["invalid_actions"], fb=c.fallbacks,
        wait=round(100 * (st.get("WAITING_PAD", 0) + st.get("NO_POWER", 0)) / N, 1), chg=round(100 * st.get("CHARGING", 0) / N, 1), idle=round(100 * sum(st.get(x, 0) for x in ("DOCKED", "IDLE", "HOVER")) / N, 1),
        cpu=round(cpu, 1), mx=round(mx, 2), fleet="".join(q["drone_class"][0] for q in e.drones), budget=s["fleet_budget"])

def play_all(jobs):
    with mp.get_context("fork").Pool(7) as p: return p.map(play, jobs, 1)
def suite(tag, path, seed0, n, kinds=KINDS, fleet=None, tweak=None, consts=None):
    return [(tag, path, k, s, fleet, tweak, consts or {}) for k in kinds for s in range(seed0, seed0 + n)]
def paired(R, a, b, kinds=None):
    import statistics as q
    D = {(r["tag"], r["kind"], r["seed"]): r["score"] for r in R if not kinds or r["kind"] in kinds}; d = [D[k] - D[(a,) + k[1:]] for k in D if k[0] == b]
    lo = lambda t: sorted(v for k, v in D.items() if k[0] == t); A, B = lo(a), lo(b); k = max(1, len(A) // 5)
    sets = lambda t: q.mean(aggregate_round_scores([v for x, v in D.items() if x[0] == t and x[2] == s])["final_score"] for s in {x[2] for x in D})
    print(f"{b} vs {a}: mean {q.mean(d):+.1f} +/- {q.stdev(d)/len(d)**.5:.1f} (n={len(d)})  70/30 set score {sets(a):.1f}->{sets(b):.1f}  worst {A[0]:.0f}->{B[0]:.0f}  worst-20% avg {q.mean(A[:k]):.1f}->{q.mean(B[:k]):.1f}  biggest single drop {min(d):+.0f}")
def report(R, tag):
    print(f"\n[{tag}]\n{'kind':<18}{'score':>6}{'min':>5} | {'val':>5}{'sla':>5}{'eff':>5}{'safe':>5}{'erly':>5} | {'deliv':>8}{'ontime%':>8}{'crit':>7}{'urg':>7}{'heavy':>7}{'far':>7}{'fresh':>6}{'critLost':>9} | lost% hid/heavy/far/all | recon wait% chg% idle% | cr nfz inv fb  cpu tick")
    for k in KINDS:
        r = [x for x in R if x["tag"] == tag and x["kind"] == k]
        if not r: continue
        n = len(r); a = lambda f: sum(map(f, r)) / n; pc = lambda f: f"{100*sum(x[f][0] for x in r)/max(1,sum(x[f][1] for x in r)):.0f}%"
        print(f"{k:<18}{a(lambda x:x['score']):6.0f}{min(x['score'] for x in r):5.0f} | " + "".join(f"{a(lambda x:x['comp'][i]):5.0f}" for i in range(5)) + f" | {a(lambda x:x['deliv'][0]):4.0f}/{a(lambda x:x['deliv'][1]):3.0f}{100*sum(x['ontime'] for x in r)/sum(x['deliv'][0] for x in r):7.0f}%{pc('crit'):>7}{pc('urg'):>7}{pc('heavy'):>7}{pc('far'):>7}{a(lambda x:x['fresh'] or 0):6.2f}{a(lambda x:x['hv_lost']):9.1f} | "
            + "/".join(f"{100*a(lambda x:x['lost'][q]):.0f}" for q in ("hidden", "heavy", "far", "total")) + f"  | {sum(x['recon'][0] for x in r)}/{sum(x['recon'][1] for x in r)} {a(lambda x:x['wait']):5.1f}{a(lambda x:x['chg']):6.1f}{a(lambda x:x['idle']):6.1f} | {sum(x['crash'] for x in r)} {sum(x['nfz'] for x in r)} {sum(x['inv'] for x in r)} {sum(x['fb'] for x in r)}  {max(x['cpu'] for x in r)} {max(x['mx'] for x in r)}")
if __name__ == "__main__":
    out, s0, n = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); P = sys.argv[4:]; T = [Path(p).stem.replace("commit_crew_", "") for p in P]
    R = play_all([j for t, p in zip(T, P) for j in suite(t, p, s0, n)]); Path(out).write_text(json.dumps(R))
    for t in T: report(R, t)
    for t in T[1:]: paired(R, T[0], t)
