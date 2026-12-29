"""Runs one match for the browser demo with the real engine and the submitted controller, both unmodified."""
import json, math, random, sys, types
from skyfleet.engine import SimulationEngine
from skyfleet.helpers import DRONE_SPECS
from skyfleet.validator import validate_fleet_draft


def shuffled(s: dict, seed: int) -> dict:
    """A new variant of a public map: hubs, orders, weather and no-fly zones move."""
    r = random.Random(f"demo-{s['id']}-{seed}")
    clip = lambda v: max(25.0, min(975.0, v))
    for h in s["hubs"]:
        h["x"], h["y"] = clip(h["x"] + r.uniform(-70, 70)), clip(h["y"] + r.uniform(-70, 70))
    for z in s["storms"] + s["no_fly_zones"]:
        z["x"], z["y"] = clip(z["x"] + r.uniform(-250, 250)), clip(z["y"] + r.uniform(-250, 250))
    for w in s["wind_schedule"]:
        w["vx"] *= r.uniform(-1.3, 1.3); w["vy"] *= r.uniform(-1.3, 1.3)
    for o in s["orders"]:
        o["x"], o["y"] = clip(o["x"] + r.uniform(-60, 60)), clip(o["y"] + r.uniform(-60, 60))
    s["name"] = f"{s['name']} (shuffle {seed})"
    return s


def draft(counts: dict, hubs: list) -> list:
    """Spread the classes over the hubs the same way the controller does."""
    left, order = dict(counts), []
    while any(left.values()):
        cls = max(sorted(left), key=lambda c: left[c] / max(1, counts[c]))
        left[cls] -= 1
        order.append(cls)
    return [{"drone_class": c, "home_hub": hubs[i % len(hubs)]["id"]} for i, c in enumerate(order)]


def play(scenario_json: str, bot_source: str, seed: int, counts, team: str, progress=lambda t: None) -> str:
    s = json.loads(scenario_json)
    if seed:
        s = shuffled(s, seed)
    bot = types.ModuleType("bot"); sys.modules["bot"] = bot
    exec(compile(bot_source, "bot.py", "exec"), bot.__dict__)
    meta = SimulationEngine(s, record_replay=False)
    cfg = meta.get_init_config()
    fleet = draft(counts, cfg["hubs"]) if counts else bot.SkyFleetController(cfg).select_fleet(cfg)
    fleet, errors = validate_fleet_draft(fleet, fleet_budget=meta.fleet_budget, max_fleet_size=meta.max_fleet_size,
                                         known_hub_ids={h["id"] for h in meta.hubs})
    if errors:
        raise ValueError("; ".join(errors))
    engine = SimulationEngine(s, record_replay=True, fleet_draft=fleet)
    ctrl = bot.SkyFleetController(engine.get_init_config())
    for t in range(engine.max_ticks):
        engine.step(ctrl.decide(engine.get_observation()))
        if t % 4 == 3:
            progress(t + 1)
    return json.dumps(engine.get_replay_data(team_name=team), separators=(",", ":"))
