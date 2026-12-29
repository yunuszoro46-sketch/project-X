"""Recon-only lab (W3 workers). recon_lab.py SCEN(comma) SEED0 N "LABEL=BOT[@K=V;K=V]" ... [--why] [--json OUT] [--kinds a,b]   (first = reference) [--ref JSON,JSON: saved runs to compare with, reference first]
SCEN: ordinary (as generated) | corner (far-corner centres) | short (20-45 tick windows) | hard (both) | storms (hard + severe storms) | tight (hard, budget 600-750) | blocked (NFZ + blackout beside zones) | other (kinds without '6')
--why logs, for each missed zone, what stopped a scan on every tick from the trigger to expiry (reference bot only)."""
import ast, statistics as q
import private_suite
from private_suite import *
import targeted, recon_bench
RK = ["6_recon", "E_recon+", "G_all"]; W3 = 4
def corner(s):
    r = random.Random(s["id"] + "c"); H = s["hubs"]
    for z in s["recon_zones"]: z["x"], z["y"] = max(((r.uniform(40, 960), r.uniform(40, 960)) for _ in range(6)), key=lambda p: min(math.hypot(p[0] - h["x"], p[1] - h["y"]) for h in H))
def short(s):
    r = random.Random(s["id"] + "s")
    for i, z in enumerate(s["recon_zones"]): z["active_tick"] = r.randint(5, 40) + 60 * i; z["expire_tick"] = z["active_tick"] + r.randint(20, 45)
def tight(s): recon_bench.windows(s); s["fleet_budget"] = random.Random(s["id"] + "t").choice([600, 650, 700, 750])
def blocked(s):  # overlapping windows, an NFZ just beside each zone and a blackout at its nearest hub
    r = random.Random(s["id"] + "b"); corner(s); s["hub_blackouts"] = []
    for i, z in enumerate(s["recon_zones"]):
        z["active_tick"] = a = r.randint(30, 60); z["expire_tick"] = a + r.randint(35, 60); an = r.uniform(0, 6.28)
        s["no_fly_zones"].append(dict(id=f"NZ{i}", x=min(980, max(20, z["x"] + 110 * math.cos(an))), y=min(980, max(20, z["y"] + 110 * math.sin(an))), radius=90, warn_tick=a - 15, start_tick=a, end_tick=a + 50))
    for i, h in enumerate(s["hubs"][:2]): s["hub_blackouts"].append(dict(id=f"BZ{i}", hub_id=h["id"], warn_tick=20 + 30 * i, start_tick=35 + 30 * i, end_tick=75 + 30 * i))
SC = dict(ordinary=None, corner=corner, short=short, hard=recon_bench.windows, storms=recon_bench.stormy, tight=tight, blocked=blocked, other=None)
def leg_why(c, dr, z):
    o = c._fly(dr, dr["x"], dr["y"], 0.0, c.now, z["x"], z["y"], dr["sensor_radius"] - 5.0)
    if o is None or o[4]: return "unsafe(NFZ)", None
    if o[2] <= z["active_tick"]: return "early", None
    if o[2] > z["expire_tick"]: return "late", None
    t = c._scan_leg(dr, z)
    if t is None: return "unsafe(home)", None
    return ("battery" if t[1] + 7.0 > dr["battery"] else "ok"), t
def go(job):
    label, path, sc, kind, seed, consts, why = job; m = load(path); old = {k: m.__dict__[k] for k in consts}; m.__dict__.update(consts)
    try:
        s = generate(kind, seed)
        if SC[sc]: SC[sc](s)
        e = Engine(s, record_replay=False); d = m.SkyFleetController(e.get_init_config()).select_fleet(e.get_init_config())
        d, err = validate_fleet_draft(d, e.fleet_budget, e.max_fleet_size, {h["id"] for h in e.hubs}); assert not err, err
        t0 = time.process_time(); e = Engine(s, record_replay=False, fleet_draft=d); c = m.SkyFleetController(e.get_init_config()); cpu = mx = 0.0
        log = {z["id"]: {} for z in s["recon_zones"]}; sends = []; seen = {}
        if why:
            o0 = c._send_scouts
            def spy(state, orders, free):
                acts0 = dict(c.scan)
                for zid, z in c.zones.items():
                    base = [o["base_reward"] * PW[o["priority"]] for o in state["orders"]]; worth = 700 * sum(base) / max(1, len(base)); r = []
                    for dr in free:
                        w, t = leg_why(c, dr, z); r.append(w)
                        if w == "ok":
                            near = min(math.hypot(h["x"] - dr["x"], h["y"] - dr["y"]) for h in c.hubs.values()); ex = max(1.0, t[2] - c.now - max(0, near - 24.5) / dr["max_speed"])
                            if .3 * z["hidden_order_count"] * worth <= ex * c.job_rate: r[-1] = "value"
                    seen[zid] = ("sent" if zid in c.scan.values() else "passing" if c._passing(z, state, orders) else "", r)
                x = o0(state, orders, free); 
                for d_, zid in c.scan.items():
                    if d_ not in acts0: sends.append((c.now, d_, zid))
                return x
            c._send_scouts = spy
        pr = {}
        for tick in range(240):
            obs = e.get_observation(); seen.clear(); t0 = time.process_time(); a = c.decide(obs); dt = time.process_time() - t0; cpu += dt; mx = max(mx, dt)
            if why:
                for z in s["recon_zones"]:
                    zid = z["id"]
                    if z["active_tick"] - 40 <= tick <= z["expire_tick"] and zid in c.zones:
                        full = "possible" if any(leg_why(c, dict(dr, x=h["x"], y=h["y"], battery=dr["max_battery"]), z)[0] == "ok" for dr in {q["drone_class"]: q for q in obs["drones"] if not q["crashed"]}.values() for h in c.hubs.values()) else "no"
                        own = [leg_why(c, dr, z)[0] for dr in obs["drones"] if not dr["crashed"] and dr["cargo"]]
                        st, r = seen.get(zid, ("sent" if zid in c.scan.values() else "nofree", [])); log[zid][tick] = (st, r, full, own.count("ok"))
            e.step(a)
        g = e.get_score(); t = g["stats"]; A = e._all_orders; T = sum(o["base_reward"] * PW[o["priority"]] for o in A)
        pts = {}; tm = {}
        for v in e.events:
            if v["type"] == "DELIVERY": pts[v["order_id"]] = v["points"]; tm[v["order_id"]] = v["tick"]
        hid = {o["id"] for o in s["hidden_orders"]}; ok = lambda o: o["status"] == "DELIVERED"; ont = lambda o: ok(o) and o["delivered_tick"] <= o["deadline_tick"]
        Hd = [o for o in A if o["id"] in hid]; Od = [o for o in A if o["id"] not in hid]; Z = []
        for z in e.recon_zones:
            sc_ev = next((v for v in e.events if v["type"] == "RECON_SCAN" and v["zone_id"] == z["id"]), None); h = [o for o in Hd if o["recon_zone_id"] == z["id"]]
            Z.append(dict(id=z["id"], win=(z["active_tick"], z["expire_tick"]), scanned=z["scanned_tick"] if z["scanned"] else None, by=sc_ev and sc_ev["drone_id"], n=len(h), done=sum(map(ok, h)), log=None if z["scanned"] or not why else log[z["id"]], sends=[x for x in sends if x[2] == z["id"]]))
        return dict(tag=label, sc=sc, kind=kind, seed=seed, score=g["total_score"], comp=list(g["components"].values()), zones=Z, hrev=sum(o["status"] != "HIDDEN" for o in Hd), hdel=sum(map(ok, Hd)), hont=sum(map(ont, Hd)), hall=len(Hd),
            hpts=700 * sum(pts.get(o["id"], 0) for o in Hd) / T, opts=700 * sum(pts.get(o["id"], 0) for o in Od) / T, odel=sum(map(ok, Od)), oont=sum(map(ont, Od)), oall=len(Od), crash=t["crashed_drones"], nfz=t["nfz_violations"], inv=t["invalid_actions"], fb=c.fallbacks, cpu=round(cpu, 1), mx=round(mx, 2),
            first=[(o["spawn_tick"], o["first_loaded_tick"], o["delivered_tick"], o["priority"], o["weight"], o["deadline_tick"], o["recon_zone_id"]) for o in Hd if o["status"] != "HIDDEN"])
    finally: m.__dict__.update(old)
def table(R, T, SS):
    for sc in SS:
        print(f"\n== {sc}")
        for t in T:
            r = [x for x in R if x["tag"] == t and x["sc"] == sc]; a = lambda g: q.mean(map(g, r)); S = lambda k: sum(x[k] for x in r); sv = sorted(x["score"] for x in r); D = ""
            if t != T[0]:
                b = {(x["kind"], x["seed"]): x for x in R if x["tag"] == T[0] and x["sc"] == sc}; dd = [x["score"] - b[x["kind"], x["seed"]]["score"] for x in r]; dh = [x["hpts"] - b[x["kind"], x["seed"]]["hpts"] for x in r]
                D = f"  dScore {q.mean(dd):+.1f}±{q.stdev(dd)/len(dd)**.5:.1f} min {min(dd):+.0f} dHid {q.mean(dh):+.1f}±{q.stdev(dh)/len(dh)**.5:.1f} differ {sum(abs(z)>1e-9 for z in dd)}/{len(dd)}"
            zs = [z for x in r for z in x["zones"]]
            print(f"{t:<12} {a(lambda x:x['score']):.1f} w {sv[0]:.0f} w20 {q.mean(sv[:max(1,len(sv)//5)]):.1f} | z {sum(z['scanned'] is not None for z in zs)}/{len(zs)} hid rev/del/ont {S('hrev')}/{S('hdel')}/{S('hont')} of {S('hall')} hpts {a(lambda x:x['hpts']):.1f} | ord {S('odel')}/{S('oall')} ont {100*S('oont')/S('oall'):.1f}% ({100*S('oont')/S('odel'):.1f}% of del) opts {a(lambda x:x['opts']):.1f} | cr/nfz/inv/fb {S('crash')}/{S('nfz')}/{S('inv')}/{S('fb')} cpu {max(x['cpu'] for x in r)}/{max(x['mx'] for x in r)}{D}")
def pool(R, T, SS, name="ALL"):
    b = {(x["sc"], x["kind"], x["seed"]): x for x in R if x["tag"] == T[0] and x["sc"] in SS}
    for t in T[1:]:
        r = [x for x in R if x["tag"] == t and x["sc"] in SS]; dd = [x["score"] - b[x["sc"], x["kind"], x["seed"]]["score"] for x in r]; dh = [x["hpts"] - b[x["sc"], x["kind"], x["seed"]]["hpts"] for x in r]
        print(f"{name} {t} vs {T[0]}: dScore {q.mean(dd):+.2f}±{q.stdev(dd)/len(dd)**.5:.2f} dHid {q.mean(dh):+.2f}±{q.stdev(dh)/len(dh)**.5:.2f} n={len(dd)}")
if __name__ == "__main__":
    A = sys.argv[1:]; why = "--why" in A; A = [x for x in A if x != "--why"]; out = None; ks = None
    if "--json" in A: i = A.index("--json"); out = A[i + 1]; del A[i:i + 2]
    ref = []
    if "--ref" in A: i = A.index("--ref"); ref = [x for f in A[i + 1].split(",") for x in json.loads(Path(f).read_text())]; del A[i:i + 2]
    if "--kinds" in A: i = A.index("--kinds"); ks = A[i + 1].split(","); del A[i:i + 2]
    SS, s0, n = A[0].split(","), int(A[1]), int(A[2]); J, T = [], []
    for a in A[3:]:
        t, _, b = a.partition("="); p, _, c = b.partition("@"); T.append(t); C = {x.split("=")[0]: ast.literal_eval(x.split("=")[1]) for x in c.split(";") if x}
        for sc in SS: J += [(t, p, sc, k, s, C, why and len(T) == 1) for k in (ks or ([k for k in KINDS if "6" not in FLAGS.get(k[0], k[0])] if sc == "other" else RK)) for s in range(s0, s0 + n)]
    with mp.get_context("fork").Pool(W3) as p: R = p.map(go, J, 1)
    want = {(x["sc"], x["kind"], x["seed"]) for x in R}; R = [x for x in ref if (x["sc"], x["kind"], x["seed"]) in want] + R; T = list(dict.fromkeys(x["tag"] for x in R))
    if out: Path(out).write_text(json.dumps(R))
    table(R, T, SS)
    if len(SS) > 1: pool(R, T, SS)
    if why:
        for x in R:
            for z in x["zones"]:
                if z["scanned"] is None and z["log"]:
                    print(f"MISS {x['sc']} {x['kind']} {x['seed']} {z['id']} win {z['win']} n={z['n']} sends {z['sends']}")
                    prev = None
                    for t, (st, r, full, own) in sorted(z["log"].items()):
                        line = (st, " ".join(f"{k}{r.count(k)}" for k in sorted(set(r))), full, f"loaded_ok{own}")
                        if line != prev: print("   ", t, *line)
                        prev = line
