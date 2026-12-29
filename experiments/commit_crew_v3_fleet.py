"""commit_crew starter bot for Decode the Storm (engine 2.1.0, Python 3.9+).

Idea: before a drone commits to anything, fly the whole trip (all drops + return
to a hub) through a copy of the engine's movement/battery rules. Only trips that
finish with battery to spare, on time and without NFZ violations are accepted.
In-flight plans are re-checked every tick; if one stops being safe, divert to a hub.
"""

from __future__ import annotations

import math
from itertools import permutations

from skyfleet.helpers import (
    CHARGE_RATE_PER_TICK,
    DELIVERY_RADIUS,
    DIST_DRAIN_COEFF,
    DRONE_SPECS,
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
HORIZON = 110          # ticks of hazard prediction
MAX_STOPS = 4          # max orders per trip
SEEDS = 8              # bundle seeds tried per (drone, hub)
EXACT_CHECKS = 3       # bundles per (drone, hub) verified by simulation
LAUNCH_RESERVE = 7.0   # battery left at landing when a trip is planned
FLIGHT_RESERVE = 2.5   # battery left at landing before an airborne plan is aborted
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
        self.fallbacks = 0  # ticks answered by the emergency policy (should stay 0)

    # ------------------------------------------------------------------ fleet
    def select_fleet(self, config: dict) -> list[dict] | None:
        """FLEET_CORE first, then RUNNERs, leftover budget on SCOUTs; classes spread over hubs."""
        budget, slots = int(config["fleet_budget"]), int(config["max_fleet_size"])
        count = {"HEAVY": 0, "SCOUT": 0, "RUNNER": 0}
        for cls, want in FLEET_CORE + (("RUNNER", slots), ("SCOUT", slots)):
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
        self.outage = {b["hub_id"]: (b["start_tick"], b["end_tick"]) for b in reversed(s["hub_blackouts"])}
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

    def _hub_rank(self, x: float, y: float, t: int, speed: float) -> list[dict]:
        """Hubs by travel time plus expected wait for power."""
        def cost(h: dict) -> tuple:
            eta = math.hypot(h["x"] - x, h["y"] - y) / speed
            lo, hi = self.outage.get(h["id"], (1, 0))
            return (eta + (min(30.0, hi - t - eta) if lo <= t + eta <= hi else 0.0), h["id"])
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
            if not pool:
                continue
            hub = self.hubs[hid]
            leg = self._fly(dr, dr["x"], dr["y"], 0.0, self.now, hub["x"], hub["y"], DOCK_R)
            if leg is None or leg[4] or leg[2] >= self.max_ticks or leg[3] + LAUNCH_RESERVE > dr["battery"]:
                continue
            x, y, t = leg[0], leg[1], leg[2]
            battery = dr["battery"] - leg[3]
            lo, hi = self.outage.get(hid, (1, 0))
            for seq in self._bundles(dr, hub, t, pool):
                wait, trip = 0, None
                for _ in range(3):  # charging delays departure, which changes the trip
                    trip = self._trip(dr, x, y, t + wait + 1, seq, dr["max_battery"] - LAUNCH_RESERVE)
                    if trip is None:
                        break
                    need = trip["energy"] + LAUNCH_RESERVE - battery
                    ticks = math.ceil(need / CHARGE_RATE_PER_TICK) if need > 0 else 0
                    if ticks and t <= hi and t + ticks > lo:
                        ticks += hi + 1 - max(t, lo)
                    if ticks <= wait:
                        break
                    wait, trip = ticks, None
                if trip is None:
                    continue
                r = trip["value"] / (trip["end"] - self.now + 1.0)
                if best is None or r > best[0]:
                    best = (r, hid, seq, wait)
        return best

    # ---------------------------------------------------------------- decide
    def decide(self, state: dict) -> list[dict]:
        try:
            return self._decide(state)
        except Exception:  # an uncaught error would zero the whole scenario
            self.fallbacks += 1
            return self._emergency(state)

    def _decide(self, state: dict) -> list[dict]:
        self._forecast(state)
        orders = {o["id"]: o for o in state["orders"]}
        acts: dict[str, dict] = {}
        free: list[dict] = []

        for dr in state["drones"]:
            did = dr["id"]
            if dr["crashed"]:
                self.dest.pop(did, None)
                continue
            dock = self._dock(dr)
            if dr["cargo"]:
                self.dest.pop(did, None)
                acts[did] = self._loaded_action(dr, dock, [orders[c] for c in dr["cargo"] if c in orders])
                continue
            plan = self.dest.get(did)
            if plan and dock != plan["hub"]:
                h = self.hubs[plan["hub"]]
                leg = self._fly(dr, dr["x"], dr["y"], 0.0, self.now, h["x"], h["y"], DOCK_R)
                if leg and not leg[4] and leg[3] + FLIGHT_RESERVE <= dr["battery"]:
                    acts[did] = self._move(dr, h, "to_" + h["id"])
                    continue
            self.dest.pop(did, None)
            free.append(dr)

        # Orders already promised to a drone flying in are not offered to others.
        taken = {oid for p in self.dest.values() for oid in p["orders"]}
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
                ids = {o["id"] for o in job[2]}
                taken |= ids
                # Only drones that wanted one of these orders must re-plan.
                jobs = {k: j for k, j in jobs.items() if not j or not ids & {o["id"] for o in j[2]}}
        return [acts[d["id"]] for d in state["drones"] if d["id"] in acts]

    def _start(self, dr: dict, job: tuple | None) -> dict:
        did, dock = dr["id"], self._dock(dr)
        if job is None:
            if dock:
                return self._charge_or_idle(dr, dock)
            return self._go_home(dr, 0.0)
        _, hid, seq, wait = job
        ids = [o["id"] for o in seq]
        if dock != hid:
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
        lo, hi = self.outage.get(hub_id, (1, 0))
        if dr["battery"] < dr["max_battery"] - 0.01 and not lo <= self.now <= hi:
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
        _, h, direct = cheapest or (0.0, next(iter(self.hubs.values())), True)
        return self._move(dr, h, "limp_" + h["id"], direct)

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
