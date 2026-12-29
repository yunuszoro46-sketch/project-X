"""commit_crew starter bot for Decode the Storm (engine 2.1.0, Python 3.9+).

Idea: before a drone commits to anything, fly the whole trip (all drops + return
to a hub) through a copy of the engine's movement/battery rules. Only trips that
finish with battery to spare, on time and without NFZ violations are accepted.
In-flight plans are re-checked every tick; if one stops being safe, divert to a hub.
"""

from __future__ import annotations

import math
import random
from itertools import permutations

from skyfleet.helpers import (
    CHARGE_RATE_PER_TICK,
    DELIVERY_RADIUS,
    DIST_DRAIN_COEFF,
    DRONE_SPECS,
    HOVER_DRAIN,
    HUB_DOCK_RADIUS,
    PERISHABLE_MIN_FRESHNESS,
    STORM_BATTERY_MULT,
    STORM_SPEED_MULT,
    STORM_WIND_COUPLING,
    WEIGHT_DRAIN_COEFF,
    WIND_DRIFT_FACTOR,
    segment_intersects_circle,
)

PRIORITY_WEIGHT = {"STANDARD": 1.0, "URGENT": 2.0, "CRITICAL": 4.0}
FLEET_CORE = (("HEAVY", 1), ("SCOUT", 4))  # chosen by experiments/fleet_sweep.py
TIGHT_BUDGET = 750                         # at or below this a HEAVY costs too many drones
TIGHT_CORE = (("SCOUT", 2),)               # chosen by experiments/tight_fleets.py
HORIZON = 110          # ticks of hazard prediction
MAX_STOPS = 4          # max orders per trip
SEEDS = 8              # bundle seeds tried per (drone, hub)
EXACT_CHECKS = 3       # bundles per (drone, hub) verified by simulation
LAUNCH_RESERVE = 7.0   # battery left at landing when a trip is planned
FLIGHT_RESERVE = 2.5   # battery left at landing before an airborne plan is aborted
TAU = 40.0             # fleet plan: value of a delivery t ticks away is scaled by exp(-t / TAU)
MAX_TRIPS = 3          # fleet plan: trips scheduled ahead per drone
MAX_POOL = 30          # fleet plan: orders considered
LNS_ROUNDS = 10        # fleet plan: remove-and-reinsert improvement rounds
RUIN = 5               # fleet plan: orders removed per round
PAD_ORDER = True       # over-subscribed hub: pads go to the drones closest to launching a job
PAD_QUEUE = True       # plans wait behind the charging already planned by other drones
RECON_GAIN = 0.3       # share of a hidden order's average value credited to revealing it
RECON_LAST = 40        # send a drone only in the last ticks before a zone is lost; flyovers get first chance
TOPUP = 4              # blackout: extra charging ticks considered before a trip that lands at a dark hub
VIA = 5                # blackout: ticks saved that justify charging at a powered hub before a job at a dark one
WARM = 0
REPLAN = 0
REGRET = 0.0
HLIGHT = 1.0
AVOID_PAD = 7.0        # clearance around storms / NFZs
DOCK_R = HUB_DOCK_RADIUS - 0.5
DROP_R = DELIVERY_RADIUS - 0.5


class SkyFleetController:
    def __init__(self, config: dict) -> None:
        self.hubs = {h["id"]: h for h in config["hubs"]}
        self.map = float(config["map_size"])
        self.max_ticks = int(config["max_ticks"])
        # drone_id -> {"hub": id, "orders": [ids reserved there]} while flying empty
        self.dest: dict[str, dict] = {}
        self.route: dict[str, list[str]] = {}  # planned drop sequence of loaded cargo
        self.surge_start: dict[str, int] = {}  # storm_id -> tick its announced surge begins
        self.rng = random.Random(20261228)  # fixed seed: runs must be deterministic
        self.busy: dict[str, dict[str, list]] = {h: {} for h in self.hubs}  # hub -> drone -> [(from, to)] on a pad
        self.zones = {z["id"]: z for z in config["initial_recon_zones"]}  # not scanned yet
        self.scan: dict[str, str] = {}  # drone -> recon zone it is flying to
        self.last_plan: dict[str, list] = {}  # drone -> planned trips of the previous tick
        self.had_cargo: set = set()
        self.job_rate = 0.0  # running average value per tick of accepted jobs
        self.fallbacks = 0  # ticks answered by the emergency policy (should stay 0)

    # ------------------------------------------------------------------ fleet
    def select_fleet(self, config: dict) -> list[dict] | None:
        """Core classes first, then RUNNERs, leftover budget on SCOUTs; classes spread over hubs."""
        budget, slots = int(config["fleet_budget"]), int(config["max_fleet_size"])
        count = {"HEAVY": 0, "SCOUT": 0, "RUNNER": 0}
        core = TIGHT_CORE if budget <= TIGHT_BUDGET else FLEET_CORE
        for cls, want in core + (("RUNNER", slots), ("SCOUT", slots)):
            n = min(want, slots - sum(count.values()), budget // int(DRONE_SPECS[cls]["cost"]))
            count[cls] += n
            budget -= n * int(DRONE_SPECS[cls]["cost"])
        total, order = dict(count), []
        while any(count.values()):
            cls = max(sorted(count), key=lambda c: count[c] / max(1, total[c]))
            count[cls] -= 1
            order.append(cls)
        hub_ids = [h["id"] for h in config["hubs"]]
        return [{"drone_class": c, "home_hub": hub_ids[i % len(hub_ids)]} for i, c in enumerate(order)] or None

    # --------------------------------------------------------------- forecast
    def _forecast(self, s: dict) -> None:
        """Predict drift, storms and NFZs for ticks now .. now + HORIZON."""
        self.now = now = s["tick"]
        self.nfz = s["no_fly_zones"]
        self.outage: dict[str, list] = {}  # hub -> announced outages (from, to) in time order, both ends dark
        for b in sorted(s["hub_blackouts"], key=lambda q: (q["start_tick"], q["end_tick"])):
            spans, lo, hi = self.outage.setdefault(b["hub_id"], []), b["start_tick"], b["end_tick"]
            if spans and lo <= spans[-1][1]:  # overlapping: one long outage
                spans[-1] = (spans[-1][0], max(hi, spans[-1][1]))
            else:
                spans.append((lo, hi))
        changes = {w["tick"]: w for w in s["wind_forecast"]}
        wx, wy = s["wind"]["vx"], s["wind"]["vy"]
        # Warnings come 10 ticks before a surge, which ramps up over 5 ticks and back down over
        # its last 5. The end tick is never announced: assume it lasts until we see it shrink.
        st, surge = [], []
        for z in s["storms"]:
            base, peak, end = z["base_radius"], z["target_radius"], now + 10 * HORIZON
            if z["surge_status"] == "CALM":
                self.surge_start.pop(z["id"], None)
                start = end
            else:
                warned = z["surge_status"] == "WARNING"
                start = self.surge_start.setdefault(z["id"], now + 10 if warned else now - 5)
                if now > start + 5 and z["radius"] < peak - 0.1:
                    end = now + round(5.0 * (z["radius"] - base) / max(1.0, peak - base))
            st.append([z["x"], z["y"], z["vx"], z["vy"], z["radius"]])
            surge.append((start, end, base, peak))
        self.drift = [(WIND_DRIFT_FACTOR * wx, WIND_DRIFT_FACTOR * wy)]
        self.storm = [[(z[0], z[1], z[4]) for z in st]]
        for k in range(1, HORIZON + 1):
            if now + k in changes:
                wx, wy = changes[now + k]["vx"], changes[now + k]["vy"]
            for z, (start, end, base, peak) in zip(st, surge):
                z[4] = base + (peak - base) * max(0.0, min(1.0, (now + k - start) / 5.0, (end - now - k) / 5.0))
                for i, w in ((0, wx), (1, wy)):
                    p = z[i] + z[i + 2] + STORM_WIND_COUPLING * w
                    if p < 0.0:
                        p, z[i + 2] = -p, abs(z[i + 2])
                    elif p > self.map:
                        p, z[i + 2] = 2.0 * self.map - p, -abs(z[i + 2])
                    z[i] = max(0.0, min(self.map, p))
            self.drift.append((WIND_DRIFT_FACTOR * wx, WIND_DRIFT_FACTOR * wy))
            self.storm.append([(z[0], z[1], z[4]) for z in st])

    # --------------------------------------------------------------- steering
    def _steer(self, x: float, y: float, gx: float, gy: float, speed: float, t: int,
               direct: bool = False) -> tuple[float, float]:
        """MOVE target at tick t for (gx, gy), around hazards unless direct, cancelling wind."""
        tx, ty = gx, gy
        for _ in range(0 if direct else 2):
            d = math.hypot(tx - x, ty - y)
            if d < 1e-6:
                break
            ux, uy = (tx - x) / d, (ty - y) / d
            hit = None
            circles = [(z["x"], z["y"], z["radius"], z) for z in self.nfz]
            for i in range(len(self.storm[0])):
                c = self.storm[min(HORIZON, t - self.now)][i]
                eta = max(0.0, min(d, (c[0] - x) * ux + (c[1] - y) * uy)) / speed
                circles.append(self.storm[min(HORIZON, t - self.now + int(eta))][i] + (None,))
            for cx, cy, r, zone in circles:
                along = (cx - x) * ux + (cy - y) * uy
                if zone is not None and not (
                    zone["start_tick"] <= t + (along + r) / speed + 2
                    and zone["end_tick"] >= t + (along - r) / speed - 2
                ):
                    continue
                goal_d = math.hypot(gx - cx, gy - cy)
                if goal_d <= r + 0.5:
                    continue  # goal is inside: no way around
                pad = min(r + AVOID_PAD, goal_d - 0.25)
                if along < 0.0 and math.hypot(cx - x, cy - y) > r:
                    continue  # already moving away
                if segment_intersects_circle(x, y, tx, ty, cx, cy, pad) and (hit is None or along < hit[0]):
                    hit = (along, cx, cy, r, pad)
            if hit is None:
                break
            _, cx, cy, r, pad = hit
            dc = math.hypot(cx - x, cy - y)
            if dc <= r:  # inside the hazard: leave radially
                if dc < 1e-6:
                    break
                tx, ty = x + (x - cx) / dc * pad, y + (y - cy) / dc * pad
                break
            rad = min(pad, dc - 0.01)
            base, a = math.atan2(cy - y, cx - x), math.asin(rad / dc)
            reach = max(speed, math.sqrt(max(0.0, dc * dc - rad * rad)))
            best = None
            for ang in (base - a, base + a):
                px, py = x + math.cos(ang) * reach, y + math.sin(ang) * reach
                dev = 1.0 - (math.cos(ang) * ux + math.sin(ang) * uy)
                if not (0.0 <= px <= self.map and 0.0 <= py <= self.map):
                    dev += 5.0
                if best is None or dev < best[0]:
                    best = (dev, px, py)
            tx, ty = best[1], best[2]

        # The engine adds wind drift after the step; pick a heading that cancels it.
        wx, wy = self.drift[min(HORIZON, t - self.now)]
        dx, dy = tx - x, ty - y
        d = math.hypot(dx, dy)
        if math.hypot(dx - wx, dy - wy) > speed and d > 1e-6:
            ux, uy = dx / d, dy / d
            par = wx * ux + wy * uy
            perp2 = wx * wx + wy * wy - par * par
            gain = par + math.sqrt(max(0.0, speed * speed - perp2))
            if gain > 0.0:
                dx, dy = ux * gain, uy * gain
        ax, ay = x + dx - wx, y + dy - wy
        return max(0.0, min(self.map, ax)), max(0.0, min(self.map, ay))

    # -------------------------------------------------------------- simulation
    def _storm_at(self, t: int) -> list:
        return self.storm[min(HORIZON, t - self.now)]

    def _fly(self, dr: dict, x: float, y: float, load: float, t: int, gx: float, gy: float, radius: float,
             direct: bool = False):
        """Fly until within radius of goal. Returns (x, y, tick, energy, nfz_hits) or None."""
        spec = DRONE_SPECS[dr["drone_class"]]
        fixed = spec["base_drain"] + WEIGHT_DRAIN_COEFF * load
        energy, hits = 0.0, 0
        for _ in range(100):
            if t >= self.max_ticks or math.hypot(gx - x, gy - y) <= radius:
                return x, y, t, energy, hits
            storms = self._storm_at(t)
            speed = spec["max_speed"]
            if any(math.hypot(x - c[0], y - c[1]) <= c[2] for c in storms):
                speed *= STORM_SPEED_MULT
            active = [z for z in self.nfz if z["start_tick"] <= t <= z["end_tick"]]
            if any(math.hypot(x - z["x"], y - z["y"]) <= z["radius"] for z in active):
                speed *= 0.5
            ax, ay = self._steer(x, y, gx, gy, speed, t, direct)
            dx, dy = ax - x, ay - y
            d = math.hypot(dx, dy)
            k = min(1.0, speed / d) if d > 1e-6 else 0.0
            wx, wy = self.drift[min(HORIZON, t - self.now)]
            nx = max(0.0, min(self.map, x + dx * k + wx))
            ny = max(0.0, min(self.map, y + dy * k + wy))
            drain = fixed + DIST_DRAIN_COEFF * math.hypot(nx - x, ny - y)
            if any(segment_intersects_circle(x, y, nx, ny, *c) for c in storms):
                drain *= STORM_BATTERY_MULT
            if any(segment_intersects_circle(x, y, nx, ny, z["x"], z["y"], z["radius"]) for z in active):
                drain += 6.0
                hits += 1
            energy += drain
            x, y, t = nx, ny, t + 1
        return None

    def _with_outages(self, hid: str, t: int, ticks: int) -> int:
        """Ticks needed from tick t to get this many powered ticks at a hub, skipping announced outages."""
        for lo, hi in self.outage.get(hid, ()) if ticks else ():
            if t <= hi and t + ticks > lo:
                ticks += hi + 1 - max(t, lo)
        return ticks

    def _hub_rank(self, x: float, y: float, t: int, speed: float) -> list[dict]:
        """Hubs by travel time plus expected wait for power."""
        def cost(h: dict) -> tuple:
            eta = math.hypot(h["x"] - x, h["y"] - y) / speed
            dark = max((hi - t - eta for lo, hi in self.outage.get(h["id"], ()) if lo <= t + eta <= hi), default=0.0)
            return (eta + min(30.0, dark), h["id"])
        return sorted(self.hubs.values(), key=cost)

    def _trip(self, dr: dict, x: float, y: float, t: int, stops: list[dict], budget: float):
        """Simulate drops then landing. Returns dict(energy, value, end) or None if unsafe."""
        load = sum(o["weight"] for o in stops)
        energy, value = 0.0, 0.0
        load_tick = t - 1  # LOAD takes the tick before departure; decay counts from there
        for o in stops:
            leg = self._fly(dr, x, y, load, t, o["x"], o["y"], DROP_R)
            if leg is None or leg[4]:
                return None
            x, y, t = leg[0], leg[1], leg[2]
            if t >= self.max_ticks or t > o["expire_tick"]:
                return None
            if any(z["start_tick"] <= t <= z["end_tick"]
                   and math.hypot(x - z["x"], y - z["y"]) <= z["radius"] for z in self.nfz):
                return None
            stormy = any(math.hypot(x - c[0], y - c[1]) <= c[2] for c in self._storm_at(t))
            energy += leg[3] + 0.3 * (STORM_BATTERY_MULT if stormy else 1.0)
            if energy > budget:
                return None
            value += self._value(o, t, load_tick if o["first_loaded_tick"] is None else o["first_loaded_tick"])
            load -= o["weight"]
            t += 1
        speed = DRONE_SPECS[dr["drone_class"]]["max_speed"]
        for h in self._hub_rank(x, y, t, speed)[:3]:
            leg = self._fly(dr, x, y, max(0.0, load), t, h["x"], h["y"], DOCK_R)
            if leg and not leg[4] and energy + leg[3] <= budget:
                return {"energy": energy + leg[3], "value": value, "end": leg[2], "hub": h["id"]}
        return None

    @staticmethod
    def _value(o: dict, t: int, loaded: int) -> float:
        """Order's score contribution if dropped at tick t (common denominator omitted)."""
        fresh = max(PERISHABLE_MIN_FRESHNESS, 1.0 - o["decay_rate"] * max(0, t - loaded)) if o["perishable"] else 1.0
        base = o["base_reward"] * PRIORITY_WEIGHT.get(o["priority"], 1.0) * fresh
        if t > o["deadline_tick"]:
            return 225.0 * base if t <= o["expire_tick"] else 0.0
        early = 0.0
        if o["priority"] != "STANDARD":
            early = 60.0 * (o["deadline_tick"] - t) / max(1, o["deadline_tick"] - o["spawn_tick"])
        return (700.0 + early) * base

    # ---------------------------------------------------------------- bundles
    def _bundles(self, dr: dict, hub: dict, t: int, pool: list[dict]) -> list[list[dict]]:
        """Greedy order bundles from hub, ranked by straight-line value per tick."""
        speed = DRONE_SPECS[dr["drone_class"]]["max_speed"]
        hubs = list(self.hubs.values())

        def rate(seq: list[dict]) -> float:
            x, y, clock, val = hub["x"], hub["y"], t + 1.0, 0.0
            for o in seq:
                clock += math.ceil(max(0.0, math.hypot(o["x"] - x, o["y"] - y) - 15.0) / speed)
                if clock > min(o["expire_tick"], self.max_ticks - 1):
                    return 0.0
                loaded = o["first_loaded_tick"]
                val += self._value(o, int(clock), t if loaded is None else loaded)
                clock += 1.0
                x, y = o["x"], o["y"]
            back = min(math.hypot(h["x"] - x, h["y"] - y) for h in hubs)
            return val / (clock - t + back / speed + 1.0)

        singles = sorted(((rate([o]), o["id"], o) for o in pool), key=lambda r: (-r[0], r[1]))
        singles = [r for r in singles if r[0] > 0.0]
        found: dict[tuple, tuple] = {}
        for r0, oid, seed in singles[:SEEDS]:
            seq, best = [seed], r0
            found[(oid,)] = (r0, seq)
            while len(seq) < MAX_STOPS:
                room = dr["max_payload"] - sum(o["weight"] for o in seq)
                pick = None
                for _, _, o in singles[:30]:
                    if o["weight"] > room or o in seq:
                        continue
                    for i in range(len(seq) + 1):
                        cand = seq[:i] + [o] + seq[i:]
                        r = rate(cand)
                        if r > best:
                            best, pick = r, cand
                if pick is None:
                    break
                seq = pick
                found[tuple(o["id"] for o in seq)] = (best, seq)
        ranked = sorted(found.items(), key=lambda kv: (-kv[1][0], kv[0]))
        return [v[1] for _, v in ranked[:EXACT_CHECKS]]

    def _best_job(self, dr: dict, pool_by_hub: dict[str, list[dict]]):
        """Best (rate, hub, orders, wait) for an empty drone, over all hubs."""
        best = None
        for hid in sorted(self.hubs):
            pool = [o for o in pool_by_hub.get(hid, []) if o["weight"] <= dr["max_payload"]]
            leg = self._reach(dr, hid) if pool else None
            if leg is None:
                continue
            for seq in self._bundles(dr, self.hubs[hid], leg[2], pool):
                job = self._check_job(dr, hid, leg, seq)
                if job and (best is None or job[0] > best[0]):
                    best = job
        return best

    def _reach(self, dr: dict, hid: str):
        """Exact flight of an empty drone to a hub, or None if it is not safe."""
        hub = self.hubs[hid]
        leg = self._fly(dr, dr["x"], dr["y"], 0.0, self.now, hub["x"], hub["y"], DOCK_R)
        if leg is None or leg[4] or leg[2] >= self.max_ticks or leg[3] + LAUNCH_RESERVE > dr["battery"]:
            return None
        return leg

    def _check_job(self, dr: dict, hid: str, leg: tuple, seq: list[dict]):
        """Exact simulation of charging + trip. Returns (rate, hub, orders, wait) or None."""
        x, y, t = leg[0], leg[1], leg[2]
        battery = dr["battery"] - leg[3]
        plain = self._charged_trip(dr, hid, x, y, t, battery, seq, 0)
        if plain is None:
            return None
        job, dead, span = plain
        rate = job[0] * span / (span + dead)  # landing empty at a dark hub costs the dark time as well
        if dead > TOPUP:
            more = self._charged_trip(dr, hid, x, y, t, battery, seq, TOPUP)
            if more and more[0][0] > rate:
                return more[0]
        return (rate,) + job[1:]

    def _charged_trip(self, dr: dict, hid: str, x: float, y: float, t: int, battery: float, seq: list, extra: int):
        """(job, dark ticks met after landing, duration) for a trip with extra charging ticks beforehand."""
        wait = 0
        for _ in range(3):  # charging delays departure, which changes the trip
            trip = self._trip(dr, x, y, t + wait + 1, seq, dr["max_battery"] - LAUNCH_RESERVE)
            if trip is None:
                return None
            need = min(dr["max_battery"], trip["energy"] + LAUNCH_RESERVE + extra * CHARGE_RATE_PER_TICK) - battery
            ticks = math.ceil(need / CHARGE_RATE_PER_TICK) if need > 0 else 0
            if ticks:
                ticks += self._pad_free(hid, dr["id"], t) - t
            ticks = self._with_outages(hid, t, ticks)
            if ticks <= wait:
                span = trip["end"] - self.now + 1.0
                dead = self._with_outages(trip["hub"], trip["end"], 4) - 4  # delay before 4 ticks of charge
                return (trip["value"] / span, hid, seq, wait, need), dead, span
            wait = ticks
        return None

    # ----------------------------------------------------------- charging pads
    def _pad_free(self, hid: str, did: str, t: int) -> int:
        """Earliest tick >= t with a free pad, given the other drones' planned charging."""
        if not PAD_QUEUE:
            return t
        spans = [p for d, ps in self.busy[hid].items() if d != did for p in ps if p[1] > t]
        pads = self.hubs[hid]["charge_pads"]
        if len(spans) < pads:
            return t
        for at in sorted({t} | {e for _, e in spans}):
            if sum(a <= at < e for a, e in spans) < pads:
                return at
        return t

    def _book(self, did: str, charges: list) -> None:
        """Replace a drone's planned charging with charges = [(hub, from, to)]."""
        for spans in self.busy.values():
            spans.pop(did, None)
        for hid, a, b in charges:
            self.busy[hid].setdefault(did, []).append((a, b))

    def _share_pads(self, acts: dict[str, dict], state: dict, waits: dict[str, int]) -> None:
        """At over-subscribed hubs keep CHARGE only for the drones that can launch soonest."""
        asking: dict[str, list] = {}
        for dr in state["drones"]:
            act = acts.get(dr["id"])
            if act and act["type"] == "CHARGE":
                key = (waits.get(dr["id"], 999), dr["battery"] / dr["max_battery"], dr["id"])
                asking.setdefault(act["hub_id"], []).append(key)
        for hid, keys in asking.items():
            for _, _, did in sorted(keys)[self.hubs[hid]["charge_pads"]:]:
                acts[did] = {"type": "IDLE", "drone_id": did, "debug_label": "yield_pad"}

    # ------------------------------------------------------------------- recon
    def _scan_leg(self, dr: dict, zone: dict):
        """Exact flight until the zone centre is inside sensor range while active, then home.
        Returns (arrival leg, total energy, tick home) or None if unsafe or outside the window."""
        out = self._fly(dr, dr["x"], dr["y"], 0.0, self.now, zone["x"], zone["y"], dr["sensor_radius"] - 5.0)
        # The sweep runs during the move that ends at tick out[2], i.e. at engine tick out[2] - 1.
        if out is None or out[4] or not zone["active_tick"] < out[2] <= zone["expire_tick"] or out[2] >= self.max_ticks:
            return None
        for h in self._hub_rank(out[0], out[1], out[2], dr["max_speed"])[:2]:
            back = self._fly(dr, out[0], out[1], 0.0, out[2], h["x"], h["y"], DOCK_R)
            if back and not back[4]:
                return out, out[3] + back[3], back[2]
        return None

    def _passing(self, zone: dict, state: dict, orders: dict) -> bool:
        """True if a drone's committed route already sweeps the zone during its active window."""
        for dr in state["drones"]:
            plan = self.dest.get(dr["id"])
            if dr["crashed"] or not (dr["cargo"] or plan):
                continue
            ids = dr["cargo"] + (plan["orders"] if plan else [])
            rank = {oid: i for i, oid in enumerate(self.route.get(dr["id"], []))} if dr["cargo"] else {}
            path = [self.hubs[plan["hub"]]] if plan else []
            path += sorted((orders[i] for i in ids if i in orders), key=lambda o: rank.get(o["id"], 99))
            path.append(min(self.hubs.values(), key=lambda h: math.hypot(h["x"] - path[-1]["x"], h["y"] - path[-1]["y"]) if path else 0.0))
            x, y, t = dr["x"], dr["y"], float(self.now)
            for p in path:
                end = t + math.hypot(p["x"] - x, p["y"] - y) / dr["max_speed"]
                if (t >= zone["active_tick"] and end < zone["expire_tick"] and segment_intersects_circle(
                        x, y, p["x"], p["y"], zone["x"], zone["y"], dr["sensor_radius"] - 10.0)):
                    return True
                x, y, t = p["x"], p["y"], end + 1.0
        return False

    def _send_scouts(self, state: dict, orders: dict, free: list[dict]) -> dict[str, dict]:
        """Send at most one free drone per zone when the hidden orders are worth the detour."""
        moves: dict[str, dict] = {}
        base = [o["base_reward"] * PRIORITY_WEIGHT.get(o["priority"], 1.0) for o in state["orders"]]
        worth = 700.0 * sum(base) / len(base) if base else 0.0
        for zid in sorted(self.zones):
            zone = self.zones[zid]
            # Hidden deadlines start at the scan, so waiting is free until the window (or the game) runs out.
            last = min(zone["expire_tick"], self.max_ticks - 50) - RECON_LAST
            if zid in self.scan.values() or self.now < max(last, zone["active_tick"] - 30) or self._passing(zone, state, orders):
                continue
            best = None
            for dr in free:
                trip = self._scan_leg(dr, zone) if dr["id"] not in moves else None
                if trip is None or trip[1] + LAUNCH_RESERVE > dr["battery"]:
                    continue
                near = min(math.hypot(h["x"] - dr["x"], h["y"] - dr["y"]) for h in self.hubs.values())
                extra = max(1.0, trip[2] - self.now - max(0.0, near - DOCK_R) / dr["max_speed"])
                if best is None or (extra, dr["id"]) < (best[0], best[1]["id"]):
                    best = (extra, dr)
            if best and RECON_GAIN * zone["hidden_order_count"] * worth > best[0] * self.job_rate:
                self.scan[best[1]["id"]] = zid
                moves[best[1]["id"]] = self._move(best[1], zone, "scan_" + zid)
        return moves

    # -------------------------------------------------------------- fleet plan
    def _leg(self, cls: str, x: float, y: float, gx: float, gy: float, radius: float) -> tuple[int, float]:
        """Straight-line (ticks, distance per tick) including current wind."""
        dx, dy = gx - x, gy - y
        d = math.hypot(dx, dy)
        if d <= radius:
            return 0, 0.0
        sp = DRONE_SPECS[cls]["max_speed"]
        wx, wy = self.drift[0]
        par = (wx * dx + wy * dy) / d
        gain = max(5.0, par + math.sqrt(max(0.0, sp * sp - wx * wx - wy * wy + par * par)))
        return math.ceil((d - radius) / gain), gain

    def _route_value(self, start: tuple, route: list, did: str, charges: list | None = None) -> float:
        """Discounted value of a drone's trip list from start=(class, x, y, tick, battery); -1 if infeasible."""
        cls, x, y, t, battery = start
        spec = DRONE_SPECS[cls]
        base, full = spec["base_drain"], spec["max_battery"] - LAUNCH_RESERVE
        total, memo = 0.0, self.legs
        for hid, seq in route:
            hub = self.hubs[hid]
            key = (cls, x, y, hid)
            leg = memo.get(key)
            if leg is None:
                leg = memo[key] = self._leg(cls, x, y, hub["x"], hub["y"], DOCK_R)
            t += leg[0]
            battery -= leg[0] * (base + DIST_DRAIN_COEFF * leg[1])
            if battery < 0.0:
                return -1.0
            load = 0.0
            for o in seq:
                load += o["weight"]
            x, y, need, times, clock = hub["x"], hub["y"], LAUNCH_RESERVE, [], 1
            for o in seq:
                key = (cls, x, y, o["id"])
                leg = memo.get(key)
                if leg is None:
                    leg = memo[key] = self._leg(cls, x, y, o["x"], o["y"], DROP_R)
                clock += leg[0]
                times.append(clock)
                clock += 1
                need += leg[0] * (base + DIST_DRAIN_COEFF * leg[1] + WEIGHT_DRAIN_COEFF * load) + 0.3
                load -= o["weight"]
                x, y = o["x"], o["y"]
            key = (cls, x, y, None)
            leg = memo.get(key)
            if leg is None:
                leg = memo[key] = min(self._leg(cls, x, y, h["x"], h["y"], DOCK_R) for h in self.hubs.values())
            back = leg[0] * (base + DIST_DRAIN_COEFF * leg[1])
            if need + back > full + LAUNCH_RESERVE:
                return -1.0
            if need + back > battery:
                ticks = math.ceil((need + back - battery) / CHARGE_RATE_PER_TICK)
                ticks = self._with_outages(hid, t, ticks)
                battery += math.ceil((need + back - battery) / CHARGE_RATE_PER_TICK) * CHARGE_RATE_PER_TICK
                queue = self._pad_free(hid, did, t) - t
                if charges is not None:
                    charges.append((hid, t + queue, t + queue + ticks))
                t += ticks + queue
            for o, dt in zip(seq, times):
                at = t + dt
                if at > o["expire_tick"] or at >= self.max_ticks:
                    return -1.0
                loaded = o["first_loaded_tick"]
                total += self._value(o, at, t if loaded is None else loaded) * self.discount[min(at - self.now, 299)]
            t += clock
            battery -= need - LAUNCH_RESERVE
        return total

    def _best_insert(self, start: tuple, route: list, value: float, cap: float, o: dict, did: str):
        """Best (gain, new route, new value) for adding order o to one drone's route."""
        best, hid = (0.0, None, 0.0), o["hub_id"]
        if o["weight"] > cap:
            return best
        cands = []
        for i, (h, seq) in enumerate(route):
            if h == hid and len(seq) < MAX_STOPS and sum(q["weight"] for q in seq) + o["weight"] <= cap:
                for j in range(len(seq) + 1):
                    cands.append(route[:i] + [(h, seq[:j] + [o] + seq[j:])] + route[i + 1:])
        if len(route) < MAX_TRIPS:
            for i in range(len(route) + 1):
                cands.append(route[:i] + [(hid, [o])] + route[i:])
        for cand in cands:
            v = self._route_value(start, cand, did)
            if v - value > best[0]:
                best = (v - value, cand, v)
        return best

    def _fill(self, starts: dict, caps: dict, routes: dict, values: dict, pool: list[dict]) -> None:
        """Insert orders one at a time, always the most valuable insertion in the fleet."""
        table = {o["id"]: {d: self._best_insert(starts[d], routes[d], values[d], caps[d], o, d) for d in starts} for o in pool}
        left = {o["id"]: o for o in pool}
        while left:
            if REGRET or HLIGHT != 1.0:
                pick = (0.0, "", "")
                for oid in left:
                    g = sorted(((ins[0] * (HLIGHT if caps[d] > 7.5 >= left[oid]["weight"] else 1.0), d)
                                for d, ins in table[oid].items()), reverse=True)
                    if g and g[0][0] > 0.0:
                        pick = max(pick, (g[0][0] + REGRET * (g[0][0] - (g[1][0] if len(g) > 1 else 0.0)), oid, g[0][1]))
                gain, oid, did = pick
            else:
                gain, oid, did = max(((ins[0], oid, d) for oid in left for d, ins in table[oid].items()), default=(0.0, "", ""))
            if gain <= 0.0:
                return
            _, routes[did], values[did] = table[oid][did]
            self._rebook(starts, routes, did)
            del left[oid]
            for q in left.values():
                table[q["id"]][did] = self._best_insert(starts[did], routes[did], values[did], caps[did], q, did)

    def _rebook(self, starts: dict, routes: dict, did: str) -> None:
        if PAD_QUEUE:
            charges = list(self.committed.get(did, []))
            self._route_value(starts[did], routes[did], did, charges)
            self._book(did, charges)

    def _plan(self, starts: dict, caps: dict, orders: list[dict]) -> dict[str, list]:
        """Fleet schedule: greedy insertion, then seeded remove-and-reinsert improvement."""
        self.legs: dict[tuple, tuple] = {}
        self.discount = [math.exp(-k / TAU) for k in range(300)]
        pool = sorted(orders, key=lambda o: (-o["base_reward"] * PRIORITY_WEIGHT.get(o["priority"], 1.0), o["id"]))[:MAX_POOL]
        routes: dict[str, list] = {d: [] for d in starts}
        values = {d: 0.0 for d in starts}
        self._fill(starts, caps, routes, values, pool)
        if WARM and self.last_plan:
            booked = self.busy
            self.busy = {h: {} for h in self.hubs}
            for d, spans in self.committed.items():
                self._book(d, spans)
            left, r2, v2 = {o["id"]: o for o in pool}, {}, {}
            for d in starts:
                kept = []
                for hid, ids in self.last_plan.get(d, []):
                    seq = [left.pop(i) for i in ids if i in left]
                    if seq:
                        kept.append((hid, seq))
                kept = kept[:MAX_TRIPS]
                v = self._route_value(starts[d], kept, d)
                if v < 0.0:
                    kept, v = [], 0.0
                r2[d], v2[d] = kept, v
                self._rebook(starts, r2, d)
            used = {o["id"] for d in starts for _, seq in r2[d] for o in seq}
            self._fill(starts, caps, r2, v2, [o for o in pool if o["id"] not in used])
            if sum(v2.values()) > sum(values.values()) + 1e-6:
                routes, values = r2, v2
            else:
                self.busy = booked
        rng = self.rng
        for _ in range(LNS_ROUNDS):
            placed = [o["id"] for d in starts for _, seq in routes[d] for o in seq]
            if len(placed) < 2:
                break
            booked = {h: dict(spans) for h, spans in self.busy.items()}
            out = set(rng.sample(placed, min(RUIN, len(placed))))
            r2, v2 = dict(routes), dict(values)
            for d in starts:
                if any(o["id"] in out for _, seq in routes[d] for o in seq):
                    kept = [(h, [o for o in seq if o["id"] not in out]) for h, seq in routes[d]]
                    r2[d] = [(h, seq) for h, seq in kept if seq]
                    v2[d] = self._route_value(starts[d], r2[d], d)
                    if v2[d] < 0.0:
                        r2[d], v2[d] = [], 0.0
                    self._rebook(starts, r2, d)
            used = {o["id"] for d in starts for _, seq in r2[d] for o in seq}
            self._fill(starts, caps, r2, v2, [o for o in pool if o["id"] not in used])
            if sum(v2.values()) > sum(values.values()) + 1e-6:
                routes, values = r2, v2
            else:
                self.busy = booked
        self.last_plan = {d: [(h, [o["id"] for o in seq]) for h, seq in v] for d, v in routes.items()}
        return routes

    def _after(self, dr: dict, stops: list[dict], hub: dict | None) -> tuple:
        """Estimated (class, x, y, tick, battery) once a busy drone has finished its committed job."""
        cls, x, y, t, battery = dr["drone_class"], dr["x"], dr["y"], self.now, dr["battery"]
        spec, load = DRONE_SPECS[cls], sum(o["weight"] for o in stops)
        legs = [(o["x"], o["y"], DROP_R, o["weight"]) for o in stops]
        if hub:
            n, g = self._leg(cls, x, y, hub["x"], hub["y"], DOCK_R)
            t, battery = t + n + 1, battery - n * (spec["base_drain"] + DIST_DRAIN_COEFF * g)
            x, y = hub["x"], hub["y"]
        arrive, need = t - 1, 0.0
        for gx, gy, rad, w in legs:
            n, g = self._leg(cls, x, y, gx, gy, rad)
            need += n * (spec["base_drain"] + DIST_DRAIN_COEFF * g + WEIGHT_DRAIN_COEFF * load) + 0.3
            t, load, x, y = t + n + 1, load - w, gx, gy
        back = min(self._leg(cls, x, y, h["x"], h["y"], DOCK_R) for h in self.hubs.values())
        need_back = back[0] * (spec["base_drain"] + DIST_DRAIN_COEFF * back[1])
        if hub and battery < need + need_back + LAUNCH_RESERVE:
            ticks = math.ceil((need + need_back + LAUNCH_RESERVE - battery) / CHARGE_RATE_PER_TICK)
            if PAD_QUEUE:
                self.committed[dr["id"]] = [(hub["id"], arrive, arrive + ticks)]
                self._book(dr["id"], self.committed[dr["id"]])
            t, battery = t + ticks, battery + ticks * CHARGE_RATE_PER_TICK
        return cls, x, y, t, max(battery - need, need_back + 0.1)

    def _planned_jobs(self, state: dict, orders: dict, free: list[dict], taken: set) -> dict[str, tuple | None]:
        """First trip of every free drone in the fleet plan, verified by exact simulation."""
        starts, caps = {}, {}
        self.committed: dict[str, list] = {}  # charging of drones flying in to a reserved job
        self.busy = {h: {} for h in self.hubs}
        for dr in state["drones"]:
            did = dr["id"]
            if dr["crashed"]:
                continue
            caps[did] = dr["max_payload"]
            plan = self.dest.get(did)
            if dr["cargo"]:
                rank = {oid: i for i, oid in enumerate(self.route.get(did, []))}
                stops = sorted((orders[c] for c in dr["cargo"] if c in orders), key=lambda o: rank.get(o["id"], 99))
                starts[did] = self._after(dr, stops, None)
            elif did in self.scan:
                out, _, _ = self._scan_leg(dr, self.zones[self.scan[did]]) or ((dr["x"], dr["y"], self.now, 0.0),) * 3
                starts[did] = (dr["drone_class"], out[0], out[1], out[2], dr["battery"] - out[3])
            elif plan:
                starts[did] = self._after(dr, [orders[i] for i in plan["orders"] if i in orders], self.hubs[plan["hub"]])
            else:
                starts[did] = (dr["drone_class"], dr["x"], dr["y"], self.now, dr["battery"])
        waiting = [o for o in state["orders"] if o["status"] == "AVAILABLE" and o["id"] not in taken]
        routes = self._plan(starts, caps, waiting)
        jobs: dict[str, tuple | None] = {}
        for dr in free:
            if routes[dr["id"]]:
                hid, seq = routes[dr["id"]][0]
                leg = self._reach(dr, hid)
                job = self._check_job(dr, hid, leg, seq) if leg else None
                if job:
                    jobs[dr["id"]] = job
        return jobs

    # ---------------------------------------------------------------- decide
    def decide(self, state: dict) -> list[dict]:
        try:
            return self._decide(state)
        except Exception:  # an uncaught error would zero the whole scenario
            self.fallbacks += 1
            return self._emergency(state)

    def _decide(self, state: dict) -> list[dict]:
        self._forecast(state)
        live = {z["id"] for z in state["recon_zones"]}
        self.zones = {i: z for i, z in self.zones.items()
                      if self.now <= z["expire_tick"] and (i in live or self.now < z["active_tick"])}
        waits: dict[str, int] = {}  # drones charging for a job -> ticks until launch
        orders = {o["id"]: o for o in state["orders"]}
        # A new order can change the best plan: drones still flying in empty may then switch jobs.
        replan = any(o["spawn_tick"] == self.now for o in state["orders"])
        loaded = {d["id"] for d in state["drones"] if d["cargo"]}
        if REPLAN == 2 or REPLAN == 1 and self.had_cargo - loaded:
            replan = True
        self.had_cargo = loaded
        acts: dict[str, dict] = {}
        free: list[dict] = []

        for dr in state["drones"]:
            did = dr["id"]
            if dr["crashed"]:
                self.dest.pop(did, None)
                self.scan.pop(did, None)
                continue
            dock = self._dock(dr)
            if dr["cargo"]:
                self.dest.pop(did, None)
                acts[did] = self._loaded_action(dr, dock, [orders[c] for c in dr["cargo"] if c in orders])
                waits[did] = 0  # cargo is already aboard: highest pad priority
                continue
            if did in self.scan:
                zone = self.zones.get(self.scan[did])
                trip = self._scan_leg(dr, zone) if zone else None
                if trip and trip[1] + FLIGHT_RESERVE <= dr["battery"]:
                    acts[did] = self._move(dr, zone, "scan_" + zone["id"])
                    continue
                del self.scan[did]  # scanned, expired or no longer safe: back to normal planning
            plan = self.dest.get(did)
            if plan and dock != plan["hub"] and not replan:
                h = self.hubs[plan["hub"]]
                leg = self._fly(dr, dr["x"], dr["y"], 0.0, self.now, h["x"], h["y"], DOCK_R)
                if leg and not leg[4] and leg[3] + FLIGHT_RESERVE <= dr["battery"]:
                    acts[did] = self._move(dr, h, "to_" + h["id"])
                    continue
            plan = self.dest.pop(did, None)
            if plan and plan["orders"] and plan["orders"][0] in orders:
                self.last_plan[did] = [(orders[plan["orders"][0]]["hub_id"], plan["orders"])] + self.last_plan.get(did, [])
            free.append(dr)

        # Orders already promised to a drone flying in are not offered to others.
        taken = {oid for p in self.dest.values() for oid in p["orders"]}
        if free and self.zones:
            sent = self._send_scouts(state, orders, free)
            acts.update(sent)
            free = [d for d in free if d["id"] not in sent]
        if free:
            for did, job in self._planned_jobs(state, orders, free, taken).items():
                dr = next(d for d in free if d["id"] == did)
                free.remove(dr)
                acts[did] = self._start(dr, job)
                waits[did] = self._charge_left(dr, job)
                taken |= {o["id"] for o in job[2]}
        # Drones without a verified planned trip use the single-trip greedy choice.
        jobs: dict[str, tuple | None] = {}
        while free:
            pool: dict[str, list[dict]] = {}
            for o in state["orders"]:
                if o["status"] == "AVAILABLE" and o["id"] not in taken:
                    pool.setdefault(o["hub_id"], []).append(o)
            for dr in free:
                if dr["id"] not in jobs:
                    jobs[dr["id"]] = self._best_job(dr, pool)
            dr = max(free, key=lambda d: (jobs[d["id"]][0] if jobs[d["id"]] else -1.0, d["id"]))
            free.remove(dr)
            job = jobs.pop(dr["id"])
            acts[dr["id"]] = self._start(dr, job)
            if job:
                waits[dr["id"]] = self._charge_left(dr, job)
                ids = {o["id"] for o in job[2]}
                taken |= ids
                # Only drones that wanted one of these orders must re-plan.
                jobs = {k: j for k, j in jobs.items() if not j or not ids & {o["id"] for o in j[2]}}
        if PAD_ORDER:
            self._share_pads(acts, state, waits)
        return [acts[d["id"]] for d in state["drones"] if d["id"] in acts]

    @staticmethod
    def _charge_left(dr: dict, job: tuple) -> int:
        """Pad ticks this drone still needs before its job, ignoring queues."""
        return max(0, math.ceil(job[4] / CHARGE_RATE_PER_TICK))

    def _charge_first(self, dr: dict, dock: str | None, job: tuple) -> str | None:
        """Powered hub to charge at before flying to a job at a dark hub, if that launches the job sooner."""
        _, hid, _, wait, need = job
        if wait <= max(0, math.ceil(need / CHARGE_RATE_PER_TICK)) or not self.outage.get(hid):
            return None
        direct = self._reach(dr, hid)
        if direct is None:
            return None
        want, goal, spec = need + dr["battery"] - direct[3], self.hubs[hid], DRONE_SPECS[dr["drone_class"]]
        best = (direct[2] + wait - VIA, "")
        for g in sorted(self.hubs):
            leg = None if g == hid else (dr["x"], dr["y"], self.now, 0.0) if g == dock else self._reach(dr, g)
            if leg is None:
                continue
            n, gain = self._leg(dr["drone_class"], self.hubs[g]["x"], self.hubs[g]["y"], goal["x"], goal["y"], DOCK_R)
            full = want + n * (spec["base_drain"] + DIST_DRAIN_COEFF * gain) + 1.0
            if full > dr["max_battery"]:
                continue
            ticks = max(0, math.ceil((full - dr["battery"] + leg[3]) / CHARGE_RATE_PER_TICK))
            if ticks:
                at = self._pad_free(g, dr["id"], leg[2])
                ticks = at - leg[2] + self._with_outages(g, at, ticks)
            if ticks or g != dock:
                best = min(best, (leg[2] + ticks + n, g))
        return best[1] or None

    def _start(self, dr: dict, job: tuple | None) -> dict:
        did, dock = dr["id"], self._dock(dr)
        if job is None:
            if dock:
                return self._charge_or_idle(dr, dock)
            return self._go_home(dr, 0.0)
        rate, hid, seq, wait, _ = job
        self.job_rate = 0.9 * self.job_rate + 0.1 * rate if self.job_rate else rate
        ids = [o["id"] for o in seq]
        if dock != hid:
            via = self._charge_first(dr, dock, job)
            if via and via == dock:
                return self._charge_or_idle(dr, dock)
            hid = via or hid
            self.dest[did] = {"hub": hid, "orders": ids}
            return self._move(dr, self.hubs[hid], "fetch_" + hid)
        if wait > 0:
            return self._charge_or_idle(dr, dock)
        self.route[did] = ids
        return {"type": "LOAD", "drone_id": did, "hub_id": hid, "order_ids": ids, "debug_label": "load_%d" % len(ids)}

    def _loaded_action(self, dr: dict, dock: str | None, cargo: list[dict]) -> dict:
        did = dr["id"]
        for o in cargo:
            if math.hypot(dr["x"] - o["x"], dr["y"] - o["y"]) <= DELIVERY_RADIUS - 0.01:
                return {"type": "DELIVER", "drone_id": did, "order_id": o["id"], "debug_label": "drop"}
        rank = {oid: i for i, oid in enumerate(self.route.get(did, []))}
        cargo = sorted(cargo, key=lambda o: (rank.get(o["id"], 99), o["id"]))
        reserve = LAUNCH_RESERVE - 1.0 if dock else FLIGHT_RESERVE
        seq = self._feasible(dr, cargo, dr["battery"] - reserve)
        if seq:
            self.route[did] = [o["id"] for o in seq] + [o["id"] for o in cargo if o not in seq]
            return self._move(dr, seq[0], "to_" + seq[0]["id"])
        if dock is None:
            return self._go_home(dr, dr["payload_weight"])
        # Docked but cannot fly it now: charge if a fuller battery helps, else hand it back.
        if dr["battery"] < dr["max_battery"] - 0.5 and self._feasible(dr, cargo, dr["max_battery"] - reserve):
            return self._charge_or_idle(dr, dock)
        return {"type": "UNLOAD", "drone_id": did, "hub_id": dock, "order_ids": [o["id"] for o in cargo],
                "debug_label": "unload"}

    def _feasible(self, dr: dict, cargo: list[dict], budget: float) -> list[dict] | None:
        """Planned sequence if still safe, otherwise the best safe re-ordering / subset."""
        extra = dr["payload_weight"]
        if self._trip(dr, dr["x"], dr["y"], self.now, cargo, budget):
            return cargo
        for n in range(len(cargo), 0, -1):
            best = None
            for seq in permutations(cargo, n):
                # Skipped orders stay aboard; charge their weight as extra drain (~40 ticks).
                skipped = max(0.0, extra - sum(o["weight"] for o in seq))
                trip = self._trip(dr, dr["x"], dr["y"], self.now, list(seq), budget - skipped * WEIGHT_DRAIN_COEFF * 40)
                if trip and (best is None or trip["value"] > best[0]):
                    best = (trip["value"], list(seq))
            if best:
                return best[1]
        return None

    # ---------------------------------------------------------------- helpers
    def _dock(self, dr: dict) -> str | None:
        for h in self.hubs.values():
            if math.hypot(dr["x"] - h["x"], dr["y"] - h["y"]) <= HUB_DOCK_RADIUS - 0.01:
                return h["id"]
        return None

    def _charge_or_idle(self, dr: dict, hub_id: str) -> dict:
        dark = any(lo <= self.now <= hi for lo, hi in self.outage.get(hub_id, ()))
        if dr["battery"] < dr["max_battery"] - 0.01 and not dark:
            return {"type": "CHARGE", "drone_id": dr["id"], "hub_id": hub_id, "debug_label": "charge"}
        return {"type": "IDLE", "drone_id": dr["id"], "debug_label": "wait"}

    def _go_home(self, dr: dict, load: float) -> dict:
        """Head for the best safely reachable hub; if none is safe, the cheapest one."""
        cheapest = None
        for h in self._hub_rank(dr["x"], dr["y"], self.now, dr["max_speed"]):
            for direct in (False, True):  # cutting through a storm can beat the detour
                leg = self._fly(dr, dr["x"], dr["y"], load, self.now, h["x"], h["y"], DOCK_R, direct)
                if leg is None:
                    continue
                if not leg[4] and leg[3] + FLIGHT_RESERVE <= dr["battery"]:
                    return self._move(dr, h, "home_" + h["id"], direct)
                if cheapest is None or leg[3] < cheapest[0]:
                    cheapest = (leg[3], h, direct)
        if self._hold(dr, load):  # every hub is blocked now, but one opens up while we can still hover
            return {"type": "IDLE", "drone_id": dr["id"], "debug_label": "hold"}
        _, h, direct = cheapest or (0.0, next(iter(self.hubs.values())), True)
        return self._move(dr, h, "limp_" + h["id"], direct)

    def _hold(self, dr: dict, load: float) -> bool:
        """True if hovering here for a while leads to a safe flight home."""
        x, y, energy = dr["x"], dr["y"], 0.0
        for k in range(1, 61):
            t = self.now + k - 1
            if t >= self.max_ticks:
                return True
            if any(z["start_tick"] <= t <= z["end_tick"] and math.hypot(x - z["x"], y - z["y"]) <= z["radius"]
                   for z in self.nfz):
                return False
            stormy = any(math.hypot(x - c[0], y - c[1]) <= c[2] for c in self._storm_at(t))
            energy += HOVER_DRAIN * (STORM_BATTERY_MULT if stormy else 1.0)
            if energy + FLIGHT_RESERVE >= dr["battery"]:
                return False
            if k % 4 == 1:
                for h in self.hubs.values():
                    leg = self._fly(dr, x, y, load, t + 1, h["x"], h["y"], DOCK_R)
                    if leg and not leg[4] and energy + leg[3] + 2 * FLIGHT_RESERVE <= dr["battery"]:
                        return True
        return False

    def _move(self, dr: dict, goal: dict, label: str, direct: bool = False) -> dict:
        x, y, speed = dr["x"], dr["y"], dr["max_speed"]
        if any(math.hypot(x - c[0], y - c[1]) <= c[2] for c in self._storm_at(self.now)):
            speed *= STORM_SPEED_MULT
        if any(z["status"] == "ACTIVE" and math.hypot(x - z["x"], y - z["y"]) <= z["radius"] for z in self.nfz):
            speed *= 0.5
        ax, ay = self._steer(x, y, goal["x"], goal["y"], speed, self.now, direct)
        return {"type": "MOVE", "drone_id": dr["id"], "x": ax, "y": ay, "debug_label": label}

    def _emergency(self, state: dict) -> list[dict]:
        """Dependency-free policy: docked drones charge, airborne drones fly to the nearest hub."""
        self.dest.clear()
        self.scan.clear()
        acts = []
        for dr in state["drones"]:
            if dr["crashed"]:
                continue
            h = min(state["hubs"], key=lambda q: math.hypot(q["x"] - dr["x"], q["y"] - dr["y"]))
            if math.hypot(h["x"] - dr["x"], h["y"] - dr["y"]) <= HUB_DOCK_RADIUS - 0.01:
                acts.append({"type": "CHARGE", "drone_id": dr["id"], "hub_id": h["id"]})
            else:
                acts.append({"type": "MOVE", "drone_id": dr["id"], "x": h["x"], "y": h["y"]})
        return acts
