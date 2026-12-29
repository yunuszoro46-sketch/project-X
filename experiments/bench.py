#!/usr/bin/env python3
"""Parallel A/B benchmark. Development tool only - never submitted.

  python3 experiments/bench.py BOT.py [BOT2.py ...] [--variants N] [--seed0 K]
Public maps give the official composite; variants are jittered copies (hazards, wind,
hubs, order positions/timing/weights) used to separate real gains from noise.
"""
import argparse, json, multiprocessing as mp, random, sys, time, types
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.dont_write_bytecode = True
from skyfleet.engine import SimulationEngine as Engine
from skyfleet.scoring import aggregate_round_scores
from skyfleet.validator import validate_fleet_draft
MAPS = sorted(p.stem for p in (ROOT / "scenarios").glob("*.json"))
_cache = {}

def scenario(name, k):
    s = json.loads((ROOT / "scenarios" / f"{name}.json").read_text())
    if k is None:
        return s
    r = random.Random(f"{name}-{k}")
    clip = lambda v: max(20.0, min(980.0, v))
    for w in s["wind_schedule"]:
        w["vx"] *= r.uniform(-1.3, 1.3); w["vy"] *= r.uniform(-1.3, 1.3)
    for z in s["storms"] + s["no_fly_zones"]:
        z["x"] = clip(z["x"] + r.uniform(-250, 250)); z["y"] = clip(z["y"] + r.uniform(-250, 250))
    for h in s["hubs"]:
        h["x"] = clip(h["x"] + r.uniform(-70, 70)); h["y"] = clip(h["y"] + r.uniform(-70, 70))
    weights = [o["weight"] for o in s["orders"]]; r.shuffle(weights)
    for o, w in zip(s["orders"], weights):
        o["weight"] = w
        o["x"] = clip(o["x"] + r.uniform(-60, 60)); o["y"] = clip(o["y"] + r.uniform(-60, 60))
        d = r.randint(-min(8, o["spawn_tick"]), 8)
        for f in ("spawn_tick", "deadline_tick", "expire_tick"): o[f] += d
    s["fleet_budget"] += r.choice([-100, -50, 0, 0, 50])
    if isinstance(k, str):  # "p7": private-like, per the guide: tight budget, heavy cargo, few pads, rotating blackouts, more orders
        s["fleet_budget"] = r.choice([750, 800, 850, 900])
        for o in s["orders"]: o["weight"] = round(min(15.5, o["weight"] * r.uniform(1.0, 1.6)), 1)
        for h in s["hubs"]: h["charge_pads"] = max(1, h["charge_pads"] - 1)
        t = r.randint(30, 50); s["hub_blackouts"] = []
        for i, h in enumerate(r.sample(s["hubs"], 2)):
            s["hub_blackouts"].append(dict(id=f"B{i}", hub_id=h["id"], warn_tick=t, start_tick=t + 15, end_tick=t + 55)); t += r.randint(60, 80)
        for i, o in enumerate(r.sample(s["orders"], r.randint(5, 45))):
            s["orders"].append({**o, "id": f"X{i:03d}", "x": clip(o["x"] + r.uniform(-120, 120)), "y": clip(o["y"] + r.uniform(-120, 120))})
    return s

def load(path):
    if path not in _cache:
        m = types.ModuleType("bot"); sys.modules["bot"] = m
        exec(compile(Path(path).read_text(), path, "exec"), m.__dict__); _cache[path] = m
    return _cache[path]

def run(job):
    """job: (tag, bot path, map, variant, fleet [(class, hub)] or None, {module constant: value})"""
    tag, path, name, k, fleet, consts = job
    m = load(path); old = {c: m.__dict__[c] for c in consts}; m.__dict__.update(consts)
    try:
        s = scenario(name, k); e = Engine(s, record_replay=False)
        cfg = e.get_init_config()
        d = fleet(cfg) if callable(fleet) else m.SkyFleetController(cfg).select_fleet(cfg)
        d, err = validate_fleet_draft(d, e.fleet_budget, e.max_fleet_size, {h["id"] for h in e.hubs})
        assert not err, err
        e = Engine(s, record_replay=False, fleet_draft=d); c = m.SkyFleetController(e.get_init_config())
        st = {}; cpu = tmax = 0.0
        for _ in range(e.max_ticks):
            obs = e.get_observation(); t0 = time.process_time(); acts = c.decide(obs); dt = time.process_time() - t0
            cpu += dt; tmax = max(tmax, dt); e.step(acts)
            for q in e.drones: st[q["status"]] = st.get(q["status"], 0) + 1
    finally:
        m.__dict__.update(old)
    r = e.get_score(); t = r["stats"]; n = sum(st.values())
    f = lambda *a: round(100 * sum(st.get(x, 0) for x in a) / n, 1)
    return dict(tag=tag, map=name, k=k, score=r["total_score"], comp=r["components"], deliv=t["delivered_orders"],
        ontime=t["ontime_orders"], heavy=sum(o["status"] == "DELIVERED" and o["weight"] > 7.5 for o in e._all_orders),
        heavy_all=sum(o["weight"] > 7.5 for o in e._all_orders), crash=t["crashed_drones"], nfz=t["nfz_violations"], cpu=cpu, tickmax=tmax,
        inv=t["invalid_actions"], fallback=c.fallbacks, recon=t["recon_scanned"], fly=f("MOVING", "DELIVERING"), charge=f("CHARGING"),
        pad=f("WAITING_PAD", "NO_POWER"), idle=f("DOCKED", "IDLE", "HOVER"), fleet="".join(q["drone_class"][0] for q in e.drones))

def run_all(jobs, workers=7):
    with mp.get_context("fork").Pool(workers) as p:
        return p.map(run, jobs, chunksize=1)

def jobs_for(tag, path, variants=0, seed0=0, fleet=None, consts=None, private=False):
    if private:
        return [(tag, path, n, f"p{k}", fleet, consts or {}) for n in MAPS for k in range(seed0, seed0 + variants)]
    return [(tag, path, n, k, fleet, consts or {}) for n in MAPS for k in [None, *range(seed0, seed0 + variants)]]

def summary(rows):
    print(f"{'version':<30}" + "".join(f"{n[:6]:>8}" for n in MAPS) + "  PUBLIC |  var.avg var.min  VAR.COMP | cr nfz inv fb")
    for tag in dict.fromkeys(r["tag"] for r in rows):
        R = [r for r in rows if r["tag"] == tag]
        pub = [next((r["score"] for r in R if r["map"] == n and r["k"] is None), 0.0) for n in MAPS]
        ks = sorted({r["k"] for r in R if r["k"] is not None})
        v = [[r["score"] for r in R if r["k"] == k] for k in ks]
        comp = [aggregate_round_scores(x)["final_score"] for x in v] or [0]
        allv = [x for y in v for x in y] or [0]
        bad = [sum(r[f] for r in R) for f in ("crash", "nfz", "inv", "fallback")]
        print(f"{tag:<30}" + "".join(f"{x:8.2f}" for x in pub) + f"  {aggregate_round_scores(pub)['final_score']:6.2f} | {sum(allv)/len(allv):7.2f} {min(allv):7.2f} {sum(comp)/len(comp):9.2f} | " + " ".join(f"{b:>2}" for b in bad))

if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("bots", nargs="+"); a.add_argument("--variants", type=int, default=6)
    a.add_argument("--seed0", type=int, default=0); a = a.parse_args()
    summary(run_all([j for b in a.bots for j in jobs_for(Path(b).stem[:30], b, a.variants, a.seed0)]))
