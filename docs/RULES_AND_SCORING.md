# Rules and Scoring (Decode the Storm)

Engine version: `2.1.0` (`Decode the Storm`).

## Tick execution order

Each scenario runs for `240` ticks (`0..239`) on a `1000 x 1000` map. During each `step()`:

1. Returned actions are validated (at most one valid action per drone per tick).
2. Drones execute `MOVE`, `LOAD`, `UNLOAD`, `DELIVER`, `CHARGE`, or `IDLE` in fleet list order (`CRASHED` drones do nothing).
3. Hub charging pads are assigned deterministically among drones requesting `CHARGE` at each hub (hubs in `"OUTAGE"` grant no charge and set requesting drones to `"NO_POWER"`).
4. The replay frame for the current tick is recorded (when replay recording is enabled).
5. `tick` increments by 1, wind updates from the schedule, storms drift with wind coupling, update surge radii, and reflect off map walls, blackout lifecycle events emit, new orders with `spawn_tick <= tick` become `"AVAILABLE"`, and orders past `expire_tick` become `"EXPIRED"`.

## Drone classes and tick-0 drafting

At tick 0, optional `select_fleet(config)` lets you draft between `1` and `max_fleet_size` (`14`) drones within the scenario's `fleet_budget`, assigning each drone a class and starting `home_hub`. Returning `None` uses `config["default_fleet"]`.

| Class | Cost | Max speed | Max payload | Max battery | Base move drain | Sensor radius |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| `SCOUT` | `80` | `42.0` units/tick | `4.0 kg` | `85.0` | `0.9` | `160.0` |
| `RUNNER` | `110` | `32.0` units/tick | `7.5 kg` | `115.0` | `1.1` | `100.0` |
| `HEAVY` | `150` | `22.0` units/tick | `16.0 kg` | `155.0` | `1.5` | `80.0` |

Drafted drones receive deterministic IDs in draft order: `D01_S`, `D02_R`, `D03_H`, ... If `select_fleet()` returns an invalid draft (`DRAFT_INVALID`), the controller scores `0.0` on that scenario.

## Physics and hazards

### Movement and wind

When a drone executes `MOVE(x, y)`:
- Starting inside any storm circle multiplies speed by `0.55`.
- Starting inside any `ACTIVE` NFZ circle multiplies speed by `0.50` (both multipliers stack if inside both).
- The drone steps up to `effective_speed` toward `(x, y)`, then shifts by wind drift `0.35 * (wind.vx, wind.vy)`.
- Final coordinates are clamped to `[0.0, 1000.0]`.
- `state["wind_forecast"]` exposes upcoming wind-schedule entries up to `WIND_FORECAST_HORIZON = 20` ticks ahead.

### Storms (wind-coupled, surging, exact segment-circle check)

- `storm_speed_mult = 0.55` when starting inside a storm circle.
- `storm_battery_mult = 2.4` when the movement **segment** `(start -> end)` analytically intersects any storm circle (using exact `segment_intersects_circle`).
- For stationary actions (`IDLE`/`HOVER` or `DELIVER` outside a hub), `2.4x` applies when the drone's position is inside a storm.
- **Wind coupling (`STORM_WIND_COUPLING = 0.15`):** Each tick, storms drift by `(vx + 0.15 * wind.vx, vy + 0.15 * wind.vy)` and bounce off `[0, 1000]` map boundaries.
- **Storm surges:** Storms can schedule radius surges with a `10`-tick advance warning (`warn_tick = start_tick - 10`). Each storm observation exposes `base_radius`, `surge_status` (`"CALM"`, `"WARNING"`, or `"SURGE"`), and `target_radius`. During a surge (`start_tick..end_tick`), radius expands smoothly from `base_radius` to `surge_radius` over `5` ticks and ramps back down smoothly over the final `5` ticks.

### Dynamic No-Fly Zones (NFZs)

- Every NFZ appears in `state["no_fly_zones"]` starting at `warn_tick = start_tick - 15` with `status: "WARNING"`.
- From `start_tick` through `end_tick`, its status changes to `"ACTIVE"`.
- Crossing an `ACTIVE` NFZ segment (or hovering/delivering inside one, including failed airborne actions) adds `nfz_violations += 1` and `+6.0` extra battery drain for that tick.
- Starting a `MOVE` inside an `ACTIVE` NFZ applies `0.50x` speed.

### Battery drain and strict crash check

- `MOVE` drain:
  `(base_drain + 0.035 * actual_dist + 0.12 * payload_weight) * storm_mult + nfz_extra_drain`
- `IDLE` at a hub (`distance <= 25.0`): `0.0` drain (`status = "DOCKED"`).
- `IDLE` outside a hub: `0.6 * storm_mult + nfz_extra_drain` (`status = "HOVER"`).
- `DELIVER` outside a hub: `0.3 * storm_mult + nfz_extra_drain` (`0.0` if within `25.0` of a hub).
- `LOAD`, `UNLOAD`, and `CHARGE` consume `0.0` battery.
- **Strict consumption & exact-zero crash rule:** Full `drain` is always added to `total_battery_used`. If `battery + 1e-6 < drain`, the drone crashes immediately and permanently (`crashed = True`) — even when aiming into a hub's dock radius. In addition, ending a tick with `battery <= 0.0` while airborne (not docked at a hub) crashes the drone; landing at a hub on exact `0.0` survives. Note that `state["drones"][i]["battery"]` is rounded to 3 decimal places in observations, whereas the engine enforces the `1e-6` crash threshold internally. All cargo aboard a crashed drone becomes `"FAILED"`.

### Charging pads and hub power blackouts

- `CHARGE(hub_id)` restores `+9.0` battery per tick (capped at `max_battery`) when within `25.0` units of `hub_id`, the hub is not in `"OUTAGE"`, and the drone is assigned a pad.
- When more drones request `CHARGE` than `hub["charge_pads"]`, pads are assigned deterministically by lowest `battery / max_battery` first (tie-broken by `drone_id`).
- Drones that do not receive a pad enter `"WAITING_PAD"` with `0.0` gain and `0.0` drain.
- **Hub power blackouts:** Each hub in `state["hubs"]` exposes `power_status` (`"ONLINE"`, `"WARNING"`, or `"OUTAGE"`), `blackout_in` (`int | None`), and `blackout_end` (`int | None`). Blackouts give a `15`-tick advance warning (`warn_tick = start_tick - 15`) and appear in `state["hub_blackouts"]` (and in `config["initial_hub_blackouts"]` when `warn_tick <= 20`).
- During `"OUTAGE"`, `CHARGE` yields `+0.0` battery and sets the drone's `status = "NO_POWER"` (not an invalid action). `LOAD`, `UNLOAD`, and docked `IDLE` continue working normally.

### Hub-to-hub relays (`UNLOAD`)

- `UNLOAD(hub_id, order_ids)` transfers carried orders back to `"AVAILABLE"` at `hub_id` when within `25.0` units.
- `order["hub_id"]` updates to the new hub so another drone can `LOAD` it there.
- `order["origin_hub_id"]` and `order["first_loaded_tick"]` are **immutable** and never reset on `UNLOAD`, so relay transfers do not inflate `useful_work` or reset perishable decay.
- **Execution-order caveat:** Actions execute in fleet list order. A same-tick `UNLOAD` followed by `LOAD` from a later drone (`D01` → `D02`) succeeds in `0` ticks; the reverse order (`D02` → `D01`) fails the `LOAD` and incurs `+1 invalid_actions`.

## Orders, priorities, and perishables

| Priority | Weight multiplier |
| :--- | :---: |
| `STANDARD` | `1.0x` |
| `URGENT` | `2.0x` |
| `CRITICAL` | `4.0x` |

- On-time delivery (`delivered_tick <= deadline_tick`): `100%` of `base_reward * priority_weight * freshness` and `100%` SLA credit.
- Grace-window delivery (`deadline_tick < delivered_tick <= expire_tick`): `50%` of `base_reward * priority_weight * freshness` and `0` SLA credit.
- Past `expire_tick`, orders become `"EXPIRED"` and are removed from any drone's cargo.

### Perishable cold-chain orders

Orders carry `perishable: bool` and `decay_rate: float` (typically `0.020–0.035` per tick on perishable cargo):

```text
freshness = max(0.35, 1.0 - decay_rate * max(0, delivered_tick - first_loaded_tick))
```

Decay begins at `first_loaded_tick` (the first time the order is ever loaded) and continues until delivery, including any waiting time after an `UNLOAD` relay transfer. Non-perishable orders always have `freshness = 1.0`.

## Passive reconnaissance zones (`recon_zones`)

- All recon zones are visible from tick `0` in `config["initial_recon_zones"]`. Active, unscanned zones (`active_tick <= tick <= expire_tick`) also appear in `state["recon_zones"]` with `x`, `y`, `radius`, `active_tick`, `expire_tick`, and `hidden_order_count`.
- `recon_zone["radius"]` is **visual-only**. Scanning checks `segment_intersects_circle(start, end, zone.x, zone.y, drone.sensor_radius)` against the zone **center** (stationary actions also scan if the drone is already within `drone.sensor_radius` of the center).
- Their hidden orders are **excluded** from `state["orders"]` until unlocked by a scan.
- Upon scanning, hidden orders immediately switch to `"AVAILABLE"` at their `origin_hub_id` with relative deadlines anchored to the scan tick (`deadline_tick = scan_tick + rel_deadline`, `expire_tick = scan_tick + rel_expire`).
- **Scoring impact:** All hidden orders count in `total_possible_weighted` (and `total_orders`) whether scanned or not.

## Scoring breakdown (1000 base + up to +60 bonus, uncapped)

| Component | Max points | Formula |
| :--- | :---: | :--- |
| `delivery_value` | `450` | `450 * clamp01(delivered_weighted_fresh / total_possible_weighted)` |
| `ontime_sla` | `250` | `250 * clamp01(ontime_weighted / total_possible_weighted)` |
| `energy_efficiency` | `175` | `175 * (eff_raw / (eff_raw + 32.0)) * coverage_factor` |
| `fleet_safety` | `125` | `125 * clamp01(1.0 - 0.20 * crashed - 0.05 * nfz_violations - 0.004 * invalid)` (`0.0` if 0 deliveries) |
| `early_bonus` | `+60` | `60.0 * clamp01(sum(fresh_val * slack_frac) / total_possible_weighted)` |

Where:
- `useful_work = sum((order.weight + 2.0) * distance(origin_hub, order))` across delivered orders.
- `eff_raw = useful_work / total_battery_used`. Efficiency uses an asymptotic half-saturation curve (`EFFICIENCY_HALF_SAT = 32.0`) so higher efficiency always yields additional credit without hitting a hard wall.
- `coverage_factor = clamp01(delivered_count / max(1, 0.30 * total_orders))`.
- `early_bonus` (`EARLY_BONUS_MAX = 60.0`) applies only to on-time `CRITICAL` and `URGENT` deliveries (`delivered_tick <= deadline_tick`), where:
  `slack_frac = clamp01((deadline_tick - delivered_tick) / max(1, deadline_tick - spawn_tick))`
  and `fresh_val = base_reward * priority_weight * freshness`.
- **Total scenario score:** `delivery_value + ontime_sla + energy_efficiency + fleet_safety + early_bonus` — there is **no hard `1000` cap**.
- If `delivered_count == 0`, both `energy_efficiency` and `fleet_safety` are `0.0`.

### Worked scenario example

Suppose a scenario has `total_orders = 160` and `total_possible_weighted = 20,000` (including hidden orders):
- Delivered `56` orders (`coverage_factor = clamp01(56 / 48) = 1.0`).
- On-time freshness-adjusted reward: `15,000`.
- Grace-window freshness-adjusted reward: `2,000` (`50%` credit = `1,000` toward `delivery_value`, `0` toward `ontime_sla`, `0` toward `early_bonus`).
- Early-turnaround weighted sum across on-time `CRITICAL` and `URGENT` deliveries (`sum(fresh_val * slack_frac)`): `4,000`.
- `eff_raw = useful_work / total_battery_used = 32.0`.
- `1` crashed drone, `1` active NFZ violation, `5` invalid actions.

Calculation:
- `delivery_value`: `450 * ((15000 + 1000) / 20000) = 360.00`
- `ontime_sla`: `250 * (15000 / 20000) = 187.50`
- `energy_efficiency`: `175 * (32.0 / (32.0 + 32.0)) * 1.0 = 87.50`
- `fleet_safety`: `125 * (1.0 - 0.20 * 1 - 0.05 * 1 - 0.004 * 5) = 125 * 0.73 = 91.25`
- `early_bonus`: `60.0 * (4000 / 20000) = 12.00`
- **Total scenario score:** `738.25` (`1000` base + up to `+60.00` `early_bonus`, uncapped)

### Multi-scenario and Final Round aggregation

Within each scenario set:

```text
Round Score = 0.70 * Avg + 0.30 * Min
```

Across the Final Round (uncapped passthrough above `1000`):

```text
Composite = 0.60 * Private Final + 0.10 * Public Final + 0.30 * (video_score_100 * 10.0)
```

Video rubric (`100%` of video score = `30%` of Final Round):
- Strategy & Trade-offs: `35%` (`10.5%` of Final Round)
- Replay Walkthrough: `30%` (`9.0%` of Final Round)
- Generalization & Edge Cases: `20%` (`6.0%` of Final Round)
- Clarity & Honest Limitations: `15%` (`4.5%` of Final Round)

**No AI-generated voiceovers:** Narrate your video with your own voice or use clear written captions.

Tie-breaking order: composite score (descending), `private_final` (descending), worst private scenario score (descending), total crashes (ascending), total NFZ violations (ascending), total invalid actions (ascending), average CPU time (ascending), team code (alphabetical).

## Scenario suite

All 11 scenarios (4 public + 7 private) are genuinely over-subscribed with `145–205` orders per scenario.

### Public scenarios (4 maps, `10%` of Final Round)

| ID | Biome | Budget | Hubs (pads) | Storms (surges) | NFZs | Blackouts | Recon zones | Orders (perishable / hidden) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `pub_01_valley_ops` | `valley` | `1000` | `3` (`3/3/3`) | `1` (`1`) | `1` | `0` | `0` | `145` (`36` / `0`) |
| `pub_02_gale_corridor` | `coastal_gale` | `1050` | `4` (`3/3/2/2`) | `2` (`1`) | `2` | `0` | `1` | `155` (`58` / `6`) |
| `pub_03_cold_chain_surge` | `urban_night` | `1000` | `3` (`2/2/1`) | `1` (`0`) | `1` | `1` | `1` | `160` (`79` / `6`) |
| `pub_04_frontier_relay` | `mountain_frontier` | `1100` | `3` (`3/2/2`) | `1` (`1`) | `1` | `1` | `1` | `145` (`31` / `8`) |

### Private hidden scenarios (7 maps, `60%` of Final Round)

Evaluated strictly during official judging on 7 unseen hidden scenarios with `145–205` orders each, covering tighter budgets, heavy cargo, pad contention, blackouts, relays, and hidden recon zones.
