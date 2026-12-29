"""Plan vs reality: predicted last-drop tick at LOAD vs actual, landing batteries, relays, freshness after relays."""
import sys
from private_suite import *
def one(job):
    path, kind, seed = job; m = load(path); s = generate(kind, seed); e = Engine(s, record_replay=False); cfg = e.get_init_config()
    e = Engine(s, record_replay=False, fleet_draft=m.SkyFleetController(cfg).select_fleet(cfg)); c = m.SkyFleetController(e.get_init_config())
    err, land, pend, undone, air = [], [], {}, 0, {}
    for t in range(240):
        obs = e.get_observation(); A = {a["drone_id"]: a for a in c.decide(obs)}; dr = {d["id"]: d for d in obs["drones"]}; od = {o["id"]: o for o in obs["orders"]}
        for did, a in A.items():
            if a["type"] == "LOAD":
                seen = []; v = c._value; c._value = lambda o, at, l: (seen.append(at), v(o, at, l))[1]
                if c._trip(dr[did], dr[did]["x"], dr[did]["y"], t + 1, [od[i] for i in a["order_ids"]], 1e9): pend[did] = (seen[-1], a["order_ids"][-1])
                c._value = v
        e.step(list(A.values()))
        for d in e.drones:
            if d["id"] in pend:
                o = e._order_map[pend[d["id"]][1]]
                if o["status"] == "DELIVERED": err.append(o["delivered_tick"] - pend.pop(d["id"])[0])
                elif o["status"] != "LOADED": undone += 1; pend.pop(d["id"])
            up = e._is_at_hub(d) is None
            if air.get(d["id"]) and not up: land.append(d["battery"])
            air[d["id"]] = up
    un = [x for v in e.events if v["type"] == "UNLOAD" for x in v["order_ids"]]
    return err, land, undone, len(un), sum(e._order_map[i]["status"] == "DELIVERED" for i in set(un)), sum(o["origin_hub_id"] != o["hub_id"] and o["status"] == "DELIVERED" for o in e._all_orders)
if __name__ == "__main__":
    with mp.get_context("fork").Pool(7) as p: R = p.map(one, [(sys.argv[1], k, s) for k in KINDS for s in range(200, 202)], 1)
    E = sorted(x for r in R for x in r[0]); L = sorted(x for r in R for x in r[1]); n = len(E)
    print(f"trips {n}: exact tick {100*sum(x==0 for x in E)/n:.0f}%, within 2 ticks {100*sum(abs(x)<=2 for x in E)/n:.0f}%, worst late {E[-1]}; not completed as planned {sum(r[2] for r in R)}")
    print(f"landings {len(L)}: battery min {L[0]:.1f}, 1st percentile {L[len(L)//100]:.1f}, below 2.5: {sum(x<2.5 for x in L)}")
    print(f"orders unloaded {sum(r[3] for r in R)}, later delivered {sum(r[4] for r in R)}, delivered from a different hub than origin (relay) {sum(r[5] for r in R)}")
