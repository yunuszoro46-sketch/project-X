# API Reference (Decode the Storm)

Engine version: `2.1.0` (`Decode the Storm`). Your submission must define `class SkyFleetController` in a single `.py` file:

```python
from __future__ import annotations

class SkyFleetController:
    def select_fleet(self, config: dict) -> list[dict] | None:
        """Optional tick-0 fleet draft. Return None to use config['default_fleet']."""
        return None

    def __init__(self, config: dict) -> None:
        """Called once at tick 0 with the finalized fleet inside config['drones']."""
        pass

    def decide(self, state: dict) -> list[dict]:
        """Called once per tick (0..max_ticks - 1). Return at most one action per drone."""
        return []
```

If you define `select_fleet(self, config)`, it runs in a pre-init draft step with the default `config` within the shared `init + select_fleet <= 5,000 ms` CPU budget. Once the draft is validated, `__init__(self, config)` is called on a **fresh** `SkyFleetController` instance with the finalized drafted fleet inside `config["drones"]`. Keep `select_fleet()` pure/stateless — do not store data on `self` inside `select_fleet()` expecting `__init__()` or `decide()` to see it. Returning `None` keeps the scenario's `default_fleet`.

## Tick-0 fleet drafting (`select_fleet`)

Return either `None` or a list of dicts choosing each drone's class and starting hub:

```python
[
    {"drone_class": "SCOUT", "home_hub": "H1"},
    {"drone_class": "RUNNER", "home_hub": "H1"},
    {"drone_class": "HEAVY", "home_hub": "H2"},
]
```

Draft validation constraints:
- Must be a plain `list` of dicts (NOT a `tuple` or other non-`list` sequence; returning a `tuple` or non-`list` causes `DRAFT_INVALID` = `0.0` on that scenario), each with `"drone_class"` and `"home_hub"` keys (or `None` to use `default_fleet`).
- `1 <= len(draft) <= config["max_fleet_size"]` (`14`).
- Every `drone_class` must be one of `"SCOUT"`, `"RUNNER"`, or `"HEAVY"`.
- Every `home_hub` must match an existing `id` in `config["hubs"]`.
- Total cost (`sum(config["drone_specs"][d]["cost"])`) must be `<= config["fleet_budget"]`.
- Drafted drones spawn at their chosen `home_hub` with full battery and deterministic IDs in draft order: `D01_S`, `D02_R`, `D03_H`, ... (`D{index:02d}_{class_initial}`).

## Initialization `config` dictionary

`select_fleet` and `__init__` receive the static scenario configuration at tick 0 (`__init__` receives the finalized `drones` list after drafting):

```python
{
    "scenario_id": "pub_02_gale_corridor",
    "scenario_name": "Gale Corridor",
    "biome": "coastal_gale",          # valley | coastal_gale | urban_night | mountain_frontier | archipelago
    "map_size": 1000.0,
    "max_ticks": 240,
    "hub_dock_radius": 25.0,
    "delivery_radius": 20.0,
    "charge_rate": 9.0,
    "wind_drift_factor": 0.35,
    "wind_forecast_horizon": 20,
    "storm_wind_coupling": 0.15,
    "fleet_budget": 1050,
    "max_fleet_size": 14,
    "drone_specs": {
        "SCOUT":  {"cost": 80,  "max_speed": 42.0, "max_payload": 4.0,  "max_battery": 85.0,  "base_drain": 0.9, "sensor_radius": 160.0},
        "RUNNER": {"cost": 110, "max_speed": 32.0, "max_payload": 7.5,  "max_battery": 115.0, "base_drain": 1.1, "sensor_radius": 100.0},
        "HEAVY":  {"cost": 150, "max_speed": 22.0, "max_payload": 16.0, "max_battery": 155.0, "base_drain": 1.5, "sensor_radius": 80.0},
    },
    "default_fleet": [
        {"drone_class": "SCOUT", "home_hub": "H1"},
        {"drone_class": "RUNNER", "home_hub": "H1"},
        {"drone_class": "HEAVY", "home_hub": "H2"},
    ],
    "hubs": [
        {"id": "H1", "name": "West Depot", "x": 180.0, "y": 500.0, "charge_pads": 3}
    ],
    "drones": [
        {
            "id": "D01_S",
            "drone_class": "SCOUT",
            "max_speed": 42.0,
            "max_payload": 4.0,
            "max_battery": 85.0,
            "sensor_radius": 160.0,
            "x": 180.0,
            "y": 500.0,
        }
    ],
    "initial_storms": [
        {
            "id": "S1",
            "x": 480.0,
            "y": 510.0,
            "vx": 2.5,
            "vy": 1.0,
            "radius": 110.0,
            "base_radius": 110.0,
            "surge_status": "CALM",    # "CALM" | "WARNING" | "SURGE"
            "target_radius": 110.0,
        }
    ],
    "initial_wind_forecast": [
        {"tick": 0, "vx": 3.0, "vy": -1.0}
    ],
    "initial_hub_blackouts": [
        {
            "id": "BO-1",
            "hub_id": "H1",
            "warn_tick": 15,
            "start_tick": 30,
            "end_tick": 70,
        }
    ],
    "initial_recon_zones": [
        {"id": "RZ1", "x": 760.0, "y": 240.0, "radius": 60.0, "active_tick": 20, "expire_tick": 210, "hidden_order_count": 6}
    ],
}
```

## Per-tick `state` dictionary

`decide(state)` runs once per tick from `0` to `max_ticks - 1`. Only orders that have spawned (`spawn_tick <= tick`) and have status `"AVAILABLE"` or `"LOADED"` appear in `state["orders"]`. Hidden orders inside unscanned recon zones are excluded until unlocked.

```python
{
    "tick": 14,
    "max_ticks": 240,
    "map_size": 1000.0,
    "wind": {"vx": 3.5, "vy": -1.5},
    "wind_forecast": [
        {"tick": 25, "vx": -4.0, "vy": 2.0}
    ],
    "storms": [
        {
            "id": "S1",
            "x": 480.0,
            "y": 510.0,
            "vx": 2.5,
            "vy": 1.0,
            "radius": 110.0,
            "base_radius": 110.0,
            "surge_status": "WARNING",  # "CALM" | "WARNING" | "SURGE"
            "target_radius": 140.0,
        }
    ],
    "no_fly_zones": [
        {
            "id": "NFZ1",
            "x": 520.0,
            "y": 460.0,
            "radius": 95.0,
            "warn_tick": 45,
            "start_tick": 60,
            "end_tick": 120,
            "status": "WARNING",   # "WARNING" (warn_tick..start_tick-1) or "ACTIVE" (start_tick..end_tick)
        }
    ],
    "hub_blackouts": [
        {
            "id": "BO-1",
            "hub_id": "H1",
            "warn_tick": 75,
            "start_tick": 90,
            "end_tick": 135,
            "status": "WARNING",   # "WARNING" (warn_tick..start_tick-1) or "OUTAGE" (start_tick..end_tick)
        }
    ],
    "recon_zones": [
        {
            "id": "RZ1",
            "x": 760.0,
            "y": 240.0,
            "radius": 60.0,
            "active_tick": 20,
            "expire_tick": 210,
            "scanned": False,
            "hidden_order_count": 6,
        }
    ],
    "hubs": [
        {
            "id": "H1",
            "name": "West Depot",
            "x": 180.0,
            "y": 500.0,
            "charge_pads": 3,
            "occupied_pads": 1,
            "waiting_orders": 4,
            "power_status": "ONLINE",  # "ONLINE" | "WARNING" | "OUTAGE"
            "blackout_in": None,       # int countdown during WARNING, 0 during OUTAGE, None if ONLINE
            "blackout_end": None,      # end_tick during WARNING/OUTAGE, None if ONLINE
        }
    ],
    "drones": [
        {
            "id": "D01_S",
            "drone_class": "SCOUT",
            "x": 312.4,
            "y": 295.0,
            "battery": 64.2,
            "max_battery": 85.0,
            "max_speed": 42.0,
            "max_payload": 4.0,
            "sensor_radius": 160.0,
            "payload_weight": 2.0,
            "cargo": ["O004"],
            "status": "MOVING",
            "crashed": False,
        }
    ],
    "orders": [
        {
            "id": "O004",
            "x": 610.0,
            "y": 420.0,
            "hub_id": "H1",
            "origin_hub_id": "H1",
            "weight": 2.0,
            "priority": "URGENT",
            "spawn_tick": 10,
            "deadline_tick": 42,
            "expire_tick": 68,
            "base_reward": 110.0,
            "perishable": True,
            "decay_rate": 0.025,
            "first_loaded_tick": 12,
            "status": "LOADED",
            "assigned_drone": "D01_S",
        }
    ],
}
```

Field notes:
- `config["initial_hub_blackouts"]` lists any hub power blackouts with `warn_tick <= 20` (`WIND_FORECAST_HORIZON`).
- `wind_forecast` lists upcoming wind-schedule entries in `(tick, tick + 20]`.
- `storms` entries report `base_radius`, `surge_status` (`"CALM"`, `"WARNING"`, or `"SURGE"`), and `target_radius` (with a 10-tick warning before expanding smoothly over 5 ticks to `surge_radius`).
- `no_fly_zones` lists zones with `warn_tick <= tick <= end_tick`, with `status` set to `"WARNING"` before `start_tick` and `"ACTIVE"` from `start_tick` through `end_tick`.
- `hub_blackouts` lists visible blackout windows with `warn_tick <= tick <= end_tick` (15-tick advance warning), with `status` set to `"WARNING"` before `start_tick` and `"OUTAGE"` from `start_tick` through `end_tick`.
- `hubs` entries include `power_status` (`"ONLINE"`, `"WARNING"`, or `"OUTAGE"`), `blackout_in` (`int | None`), and `blackout_end` (`int | None`).
- `hubs[i]["occupied_pads"]` reflects the **previous** tick's charging-pad usage (it is always `0` at tick `0`).
- `recon_zones` lists only unscanned zones with `active_tick <= tick <= expire_tick`.
- Drone `status` values: `"IDLE"`, `"DOCKED"`, `"HOVER"`, `"MOVING"`, `"LOADING"`, `"UNLOADING"`, `"DELIVERING"`, `"CHARGING"`, `"WAITING_PAD"`, `"NO_POWER"`, or `"CRASHED"`.
- Visible order `status` values: `"AVAILABLE"` (waiting at `hub_id`) or `"LOADED"` (inside a drone's `cargo`).
- `origin_hub_id` and `first_loaded_tick` are immutable once set (even after an `UNLOAD` relay transfer); `hub_id` updates to the new hub when unloaded.

## Action formats (6 actions)

Return a plain `list` of action dicts (NOT a `tuple` or other non-`list` type; returning a non-`list` raises a fatal `RUNTIME` error = `0.0` on that scenario, not just `+1` invalid), at most one per drone per tick. Omitted drones behave as `"IDLE"`. Any action dict may include `"debug_label": str` (trimmed and capped at 32 characters) to annotate the drone in Viewer v2 without affecting scoring.

```python
# 1. Fly toward (x, y) inside [0.0, 1000.0]
{"type": "MOVE", "drone_id": "D01_S", "x": 610.0, "y": 420.0, "debug_label": "to_O004"}

# 2. Load one or more AVAILABLE orders at hub_id (within 25.0 units and max_payload)
{"type": "LOAD", "drone_id": "D03_H", "hub_id": "H1", "order_ids": ["O005", "O007"]}

# 3. Unload carried order(s) at hub_id for relay transfer (within 25.0 units)
# Sets status="AVAILABLE" and hub_id=hub_id; preserves origin_hub_id & first_loaded_tick
{"type": "UNLOAD", "drone_id": "D03_H", "hub_id": "H2", "order_ids": ["O005"]}

# 4. Deliver a loaded order when within 20.0 units of its (x, y)
{"type": "DELIVER", "drone_id": "D01_S", "order_id": "O004"}

# 5. Request a charging pad when within 25.0 units of hub_id (+9.0 battery/tick if ONLINE/WARNING; +0.0 & status="NO_POWER" if OUTAGE)
{"type": "CHARGE", "drone_id": "D01_S", "hub_id": "H1"}

# 6. Stay parked at a hub (0.0 drain) or hover in place (0.6 * storm_mult drain)
{"type": "IDLE", "drone_id": "D01_S"}
```

## Helper library (`skyfleet.helpers`)

Import constants and utilities using `from skyfleet.helpers import ...` or `import skyfleet.helpers as h`:

```python
from skyfleet.helpers import (
    CHARGE_RATE_PER_TICK,       # 9.0
    DELIVERY_RADIUS,            # 20.0
    DIST_DRAIN_COEFF,           # 0.035
    DRONE_SPECS,                # {"SCOUT": {...}, "RUNNER": {...}, "HEAVY": {...}}
    EARLY_BONUS_MAX,            # 60.0
    EFFICIENCY_HALF_SAT,        # 32.0
    HOVER_DRAIN,                # 0.6
    HUB_DOCK_RADIUS,            # 25.0
    NFZ_EXTRA_DRAIN,            # 6.0
    NFZ_SPEED_MULT,             # 0.50
    PERISHABLE_MIN_FRESHNESS,   # 0.35
    STORM_BATTERY_MULT,         # 2.4
    STORM_SPEED_MULT,           # 0.55
    STORM_WIND_COUPLING,        # 0.15
    WEIGHT_DRAIN_COEFF,         # 0.12
    WIND_DRIFT_FACTOR,          # 0.35
    WIND_FORECAST_HORIZON,      # 20
    WORK_WEIGHT_FLOOR,          # 2.0
    distance,                   # distance(x1, y1, x2, y2) -> float
    segment_intersects_circle,  # segment_intersects_circle(x1, y1, x2, y2, cx, cy, radius) -> bool
    in_storm,                   # in_storm(x, y, storms) -> bool
    intersects_storm,           # intersects_storm(x1, y1, x2, y2, storms, samples=8) -> bool  (exact)
    in_nfz,                     # in_nfz(x, y, no_fly_zones) -> bool  (ACTIVE zones only)
    intersects_nfz,             # intersects_nfz(x1, y1, x2, y2, no_fly_zones) -> bool  (ACTIVE zones only)
    eta_ticks,                  # eta_ticks(drone, target_x, target_y, wind=None, storms=None, no_fly_zones=None) -> int
    estimate_battery,           # estimate_battery(drone_class, dist, payload_weight=0.0, through_storm=False, through_nfz=False) -> float
    nearest_hub,                # nearest_hub(x, y, hubs) -> dict
    reachable_hubs,             # reachable_hubs(drone, hubs, storms=None, safety_margin=5.0, no_fly_zones=None, require_power=False) -> list[dict]
)
```

Helper notes:
- `intersects_storm` and `intersects_nfz` use exact analytical `segment_intersects_circle` tests (`samples` is kept on `intersects_storm` only for compatibility).
- `in_nfz` and `intersects_nfz` consider only zones with `status == "ACTIVE"` (defaulting to `"ACTIVE"` if `"status"` is omitted).
- `estimate_battery` returns `0.0` when `dist <= 1e-6`.
- `estimate_battery()` and `reachable_hubs()` do **not** account for wind drift or NFZ speed slowdown — include your own margin when wind or NFZs affect a route.
- `DRONE_SPECS` is immutable (read-only); do not mutate it in place.
- `reachable_hubs` returns hubs sorted by distance. When `require_power=True`, hubs with `power_status == "OUTAGE"` are filtered out (otherwise any hub the drone is already docked at is always included).

## Allowed imports and sandbox rules

Before execution, submissions undergo AST inspection and run with restricted builtins:

- **Allowed imports:** `__future__`, `math`, `heapq`, `collections`, `itertools`, `statistics`, `random`, `dataclasses`, `typing`, `functools`, `bisect`, `copy`, `enum`, `json`, `numpy` (excluding `numpy.ctypeslib`, `numpy.f2py`, `numpy.distutils`, `numpy.testing`, `numpy.lib.npyio`, `numpy.lib._npyio_impl`), and `skyfleet.helpers` (use `from skyfleet.helpers import ...` or `import skyfleet.helpers as h`; bare `import skyfleet.helpers` is rejected). Wildcard imports from `numpy` (`from numpy import *`) and `np.<io/blocked attr>` accesses (such as `np.load`, `np.save`, `np.savez`, `np.savez_compressed`, `np.loadtxt`, `np.savetxt`, `np.genfromtxt`, `np.fromfile`, `np.memmap`, `np.tofile`, `np.ctypeslib`, `np.f2py`, `np.distutils`, `np.testing`) are also blocked.
- **Relative imports** are disallowed.
- **Blocked builtins:** `eval`, `exec`, `compile`, `open`, `__import__`, `breakpoint`, `input`, `globals`, `locals`, `vars`, `dir`, `memoryview`, `help`, `exit`, `quit`, `setattr`, `delattr`.
- **Blocked alias names (`BLOCKED_ALIAS_NAMES`):** `open`, `eval`, `exec`, `compile`, `__import__`, `breakpoint`, `globals`, `locals`, `memoryview`, `setattr`, `delattr`, `SystemExit`, `KeyboardInterrupt`, `BaseException` are checked on `ast.Load` (whenever read or referenced — e.g. reading a variable, aliasing, or referencing in `except`). Avoid using or referencing these names anywhere in expressions (for example, using an A* frontier list named `open` in `while open:` or `open.append(...)` is rejected).
- **Numeric types & exceptions:** `numpy` scalar types such as `np.float32` and `np.int64` are supported in action coordinates/inputs. Referencing `SystemExit`, `KeyboardInterrupt`, or `BaseException` is blocked by AST validation, and raising `BaseException` subclasses is treated as a fatal scenario error (`0.0` on that scenario).
- **`getattr` policy:** Safe constant calls like `getattr(obj, "normal_attr")` are allowed. Dynamic attribute names (`getattr(obj, key)`), dunder names (`getattr(obj, "__class__")`), private blocked names (`_sys`, `_os`, `bltns`), single-argument calls, and aliasing (`g = getattr`) are blocked.
- **Blocked attributes:** `BLOCKED_PRIVATE_ATTRS` (`_sys`, `_os`, `bltns`), plus dunder and frame attributes including `__subclasses__`, `__bases__`, `__mro__`, `__class__`, `__getattribute__`, `__setattr__`, `__delattr__`, `__reduce__`, `__reduce_ex__`, `__globals__`, `__code__`, `__closure__`, `__builtins__`, `__import__`, `__loader__`, `__spec__`, `__dict__`, `__func__`, `__self__`, `__module__`, `__wrapped__`, `gi_frame`, `cr_frame`, `ag_frame`, `tb_frame`, `f_globals`, `f_builtins`, `f_locals`, `f_back`, `f_code`.
- **Runtime limits:** `init + select_fleet <= 5,000 ms` CPU time; total `decide()` per scenario `<= 30,000 ms` CPU time (`125 ms/tick` average across 240 ticks); single-tick wall-clock cap `<= 2,000 ms`.

## What counts as an invalid action

Invalid actions are dropped for that tick and increment `invalid_actions`, reducing `fleet_safety` (note: returning a non-`list` from `decide()` is a fatal `RUNTIME` error = `0.0` on that scenario, not just `+1` invalid):

| Mistake | Result |
| :--- | :--- |
| `decide()` returns a non-`list` (including `tuple`) | Fatal `RUNTIME` error (`0.0` on that scenario) |
| Non-dict item, unknown `type`, or unknown `drone_id` | Action dropped, `+1` invalid |
| Duplicate action for the same `drone_id` in one tick | Extra action dropped, `+1` invalid |
| `MOVE` with `NaN`, `inf`, bool, non-number, or coords outside `[0, 1000]` | Action dropped, `+1` invalid |
| `LOAD`, `UNLOAD`, or `CHARGE` outside `25.0` units of `hub_id`, or unknown `hub_id` | Action dropped, `+1` invalid; airborne drone hovers |
| `LOAD` with empty `order_ids`, non-visible/unavailable order, wrong `hub_id`, or overweight item | Unknown/unseen order ID drops the entire `LOAD` action; visible but overweight, unavailable, or wrong-hub ID skips only that order (`+1` invalid per error) |
| `UNLOAD` with empty `order_ids` or order not currently carried in `cargo` | Unknown/unseen order ID drops the entire `UNLOAD` action; visible order not in `cargo` skips only that order (`+1` invalid per error) |
| `DELIVER` for an order not in `cargo` or farther than `20.0` units from target | Action dropped, `+1` invalid; airborne drone hovers |

For saving replay files locally without launching the viewer, `run.py` supports `--save-replay <path>` (e.g., `py run.py --scenario pub_01_valley_ops --save-replay v1.json`).
