"""Proof of the engine's hand-off rules on tiny scenarios: python3 experiments/relay_engine_test.py"""
import private_suite as ps
from bench import *

def world(perish=True, classes=("RUNNER", "RUNNER"), homes=("A", "A")):
    s = ps.generate("5_spoke", 1); h = s["hubs"][:2]
    h[0].update(id="A", x=200.0, y=500.0, charge_pads=2); h[1].update(id="B", x=300.0, y=500.0, charge_pads=2)
    s.update(hubs=h, storms=[], no_fly_zones=[], hub_blackouts=[], recon_zones=[], hidden_orders=[], wind_schedule=[dict(tick=0, vx=0.0, vy=0.0)])
    o = {**s["orders"][0], "id": "O1", "x": 500.0, "y": 500.0, "hub_id": "A", "origin_hub_id": "A", "weight": 2.0, "spawn_tick": 0,
         "deadline_tick": 200, "expire_tick": 230, "perishable": perish, "decay_rate": 0.02, "priority": "STANDARD", "base_reward": 100}
    s["orders"] = [o]
    return Engine(s, record_replay=False, fleet_draft=[dict(drone_class=c, home_hub=x) for c, x in zip(classes, homes)])

def A(t, d, **k): return dict(type=t, drone_id=d["id"], **k)
def show(e, msg):
    o = e._order_map["O1"]
    print(f"  tick {e.tick - 1}: {msg:<46} status={o['status']:<10} hub={o['hub_id']} origin={o['origin_hub_id']} first_loaded={o['first_loaded_tick']} carrier={o['assigned_drone']} invalid={e.invalid_actions}")

for donor, name in ((0, "donor BEFORE receiver in fleet order"), (1, "receiver BEFORE donor in fleet order")):
    e = world(); d, r = e.drones[donor], e.drones[1 - donor]; load = dict(hub_id="A", order_ids=["O1"]); print(name)
    e.step([A("LOAD", d, **load)]); show(e, "donor LOAD")
    e.step([A("LOAD", r, **load), A("UNLOAD", d, **load)]); show(e, "UNLOAD + LOAD, list order receiver first")
    same = r["cargo"] == ["O1"]
    if not same: e.step([A("LOAD", r, **load)]); show(e, "receiver LOAD one tick later")
    assert same == (donor == 0) and r["cargo"] == ["O1"] and e.invalid_actions == (0 if same else 1)

print("drop away from a hub / at another hub / pick-up at the old hub")
e = world(); d, r = e.drones
e.step([A("LOAD", d, hub_id="A", order_ids=["O1"])])
e.step([A("MOVE", d, x=250.0, y=500.0)]); e.step([A("MOVE", d, x=250.0, y=500.0)])
e.step([A("UNLOAD", d, hub_id="B", order_ids=["O1"])]); show(e, "UNLOAD 50 units from B"); assert d["cargo"] and e.invalid_actions == 1
e.step([A("MOVE", d, x=300.0, y=500.0)]); e.step([A("MOVE", d, x=300.0, y=500.0)])
e.step([A("UNLOAD", d, hub_id="B", order_ids=["O1"])]); show(e, "UNLOAD at B"); o = e._order_map["O1"]
assert not d["cargo"] and o["hub_id"] == "B" and o["origin_hub_id"] == "A" and o["first_loaded_tick"] == 0
e.step([A("LOAD", r, hub_id="A", order_ids=["O1"])]); show(e, "other drone LOAD at A"); assert e.invalid_actions == 2
for _ in range(5): e.step([])
e.step([A("LOAD", d, hub_id="B", order_ids=["O1"])]); show(e, "same drone re-LOAD at B after waiting"); assert o["first_loaded_tick"] == 0
while abs(d["x"] - 500) > 19: e.step([A("MOVE", d, x=500.0, y=500.0)])
t = e.tick; b = e._all_orders[0]; e.step([A("DELIVER", d, order_id="O1")]); show(e, "DELIVER")
print(f"  freshness {o['delivered_freshness']:.3f}, expected 1 - 0.02 * {t} = {1 - 0.02 * t:.3f} (counted from the FIRST load)"); assert abs(o["delivered_freshness"] - (1 - .02 * t)) < 1e-6
g = e.get_score(); work = (2 + 2) * 300.0; print(f"  efficiency component {g['components']['energy_efficiency']} == based on origin distance 300: {175 * (work / e.total_battery_used) / (work / e.total_battery_used + 32) * 1.0:.2f}")

print("crash of the carrier"); e = world(); d = e.drones[0]
e.step([A("LOAD", d, hub_id="A", order_ids=["O1"])]); d["battery"] = 1.0; e.step([A("MOVE", d, x=900.0, y=900.0)]); show(e, "carrier out of battery"); assert e._order_map["O1"]["status"] == "FAILED"
print("ALL OK")
