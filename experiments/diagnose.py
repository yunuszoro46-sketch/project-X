"""Where does each public map lose value? Usage: diagnose.py BOT.py"""
import sys, math
from bench import *
PW = {"STANDARD": 1, "URGENT": 2, "CRITICAL": 4}
m = load(sys.argv[1])
for name in MAPS:
    s = scenario(name, None); e = Engine(s, record_replay=False); cfg = e.get_init_config()
    e = Engine(s, record_replay=False, fleet_draft=m.SkyFleetController(cfg).select_fleet(cfg)); c = m.SkyFleetController(e.get_init_config())
    empty = loaded = 0; low = 0
    for _ in range(240):
        e.step(c.decide(e.get_observation()))
        for d in e.drones:
            if d["status"] == "MOVING":
                if d["cargo"]: loaded += 1
                else: empty += 1
    H = {h["id"]: h for h in e.hubs}; tot = sum(o["base_reward"] * PW[o["priority"]] for o in e._all_orders)
    print(f"\n== {name} score={e.get_score()['total_score']} fly loaded={loaded} empty={empty}")
    def row(label, key):
        g = {}
        for o in e._all_orders:
            v = o["base_reward"] * PW[o["priority"]]; a = g.setdefault(key(o), [0, 0, 0., 0.]); a[0] += 1; a[2] += v
            if o["status"] == "DELIVERED":
                a[1] += 1; a[3] += v * o["delivered_freshness"] * (1 if o["delivered_tick"] <= o["deadline_tick"] else .32)
        print(f" {label:<9}" + "  ".join(f"{k}:{a[1]}/{a[0]} share={100*a[2]/tot:.0f}% lost={100*(a[2]-a[3])/tot:.0f}%" for k, a in sorted(g.items())))
    dist = lambda o: math.hypot(o["x"] - H[o["origin_hub_id"]]["x"], o["y"] - H[o["origin_hub_id"]]["y"])
    row("weight", lambda o: "a<=4" if o["weight"] <= 4 else "b<=7.5" if o["weight"] <= 7.5 else "c>7.5")
    row("distance", lambda o: "a<250" if dist(o) < 250 else "b<450" if dist(o) < 450 else "c<650" if dist(o) < 650 else "d>650")
    row("priority", lambda o: o["priority"][:4]); row("hub", lambda o: o["origin_hub_id"]); row("perish", lambda o: str(o["perishable"]))
