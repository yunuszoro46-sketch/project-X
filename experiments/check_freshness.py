"""Compare the freshness predicted when a perishable is loaded with what the engine awards."""
import sys
from bench import MAPS, load, scenario, Engine
for path in sys.argv[1:]:
    m = load(path); err = []
    for name in MAPS:
        s = scenario(name, None); e = Engine(s, record_replay=False); cfg = e.get_init_config()
        e = Engine(s, record_replay=False, fleet_draft=m.SkyFleetController(cfg).select_fleet(cfg))
        c = m.SkyFleetController(e.get_init_config()); calls = {}; pred = {}
        orig = c._value
        def spy(o, t, loaded, orig=orig, calls=calls): calls[o["id"]] = (t, loaded); return orig(o, t, loaded)
        c._value = spy
        for _ in range(240):
            obs = e.get_observation(); acts = c.decide(obs); od = {o["id"]: o for o in obs["orders"]}; dr = {d["id"]: d for d in obs["drones"]}
            for a in acts:
                if a["type"] == "LOAD":
                    seq = [od[i] for i in a["order_ids"]]; d = dr[a["drone_id"]]
                    if all(o["first_loaded_tick"] is None for o in seq) and c._trip(d, d["x"], d["y"], obs["tick"] + 1, seq, 1e9):
                        for o in seq:
                            if o["perishable"]: t, l = calls[o["id"]]; pred[o["id"]] = max(.35, 1 - o["decay_rate"] * (t - l))
            e.step(acts)
        err += [pred[o["id"]] - o["delivered_freshness"] for o in e._all_orders if o["status"] == "DELIVERED" and o["id"] in pred]
    print(f"{path}: n={len(err)} mean over-estimate={sum(err)/len(err):+.4f} max={max(err):+.4f} within 0.05: {sum(abs(x)<.05 for x in err)}")
