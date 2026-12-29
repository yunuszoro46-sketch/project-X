"""Pure Python deterministic simulation engine for Decode the Storm."""

from __future__ import annotations

import copy
import math
import random
from types import MappingProxyType
from typing import Any

from .helpers import (
    CHARGE_RATE_PER_TICK,
    DELIVERY_RADIUS,
    DIST_DRAIN_COEFF,
    DRONE_SPECS,
    HOVER_DRAIN,
    HUB_DOCK_RADIUS,
    NFZ_EXTRA_DRAIN,
    NFZ_SPEED_MULT,
    PERISHABLE_MIN_FRESHNESS,
    STORM_BATTERY_MULT,
    STORM_SPEED_MULT,
    STORM_WIND_COUPLING,
    WEIGHT_DRAIN_COEFF,
    WIND_DRIFT_FACTOR,
    WIND_FORECAST_HORIZON,
    WORK_WEIGHT_FLOOR,
    distance,
    in_nfz,
    in_storm,
    intersects_storm,
    segment_intersects_circle,
)
from .scoring import PRIORITY_WEIGHTS, compute_scenario_score
from .validator import MAP_SIZE, validate_tick_actions

# Private immutable snapshot of DRONE_SPECS captured at import time for defense in depth.
_DRONE_SPECS_SNAPSHOT: MappingProxyType[str, MappingProxyType[str, float]] = MappingProxyType(
    {k: MappingProxyType(copy.deepcopy(dict(v))) for k, v in DRONE_SPECS.items()}
)


class SimulationEngine:
    """Deterministic discrete-tick Decode the Storm simulation engine."""

    ENGINE_VERSION = "2.1.0"

    def __init__(
        self,
        scenario: dict[str, Any],
        record_replay: bool = True,
        fleet_draft: list[dict[str, str]] | None = None,
    ) -> None:
        self.scenario = copy.deepcopy(scenario)
        self.scenario_id: str = scenario["id"]
        self.scenario_name: str = scenario.get("name", self.scenario_id)
        self.biome: str = str(scenario.get("biome", "valley"))
        self.seed: int = int(scenario.get("seed", 42))
        self.max_ticks: int = int(scenario.get("max_ticks", 240))
        self.fleet_budget: int = int(scenario.get("fleet_budget", 1000))
        self.max_fleet_size: int = int(scenario.get("max_fleet_size", 14))
        self.rng = random.Random(self.seed)
        self.record_replay = record_replay

        self.tick: int = 0
        self.invalid_actions: int = 0
        self.nfz_violations: int = 0
        self.total_battery_used: float = 0.0
        self.useful_work: float = 0.0
        self.events: list[dict[str, Any]] = []
        self.frames: list[dict[str, Any]] = []

        self.hubs: list[dict[str, Any]] = []
        self._hub_map: dict[str, dict[str, Any]] = {}
        for h in scenario["hubs"]:
            hub = {
                "id": h["id"],
                "name": h.get("name", h["id"]),
                "x": float(h["x"]),
                "y": float(h["y"]),
                "charge_pads": int(h["charge_pads"]),
                "occupied_pads": 0,
            }
            self.hubs.append(hub)
            self._hub_map[hub["id"]] = hub

        # Default fleet specification (for fallback & init_config)
        if "default_fleet" in scenario and scenario["default_fleet"]:
            self.default_fleet: list[dict[str, str]] = [
                {"drone_class": d["drone_class"], "home_hub": d["home_hub"]}
                for d in scenario["default_fleet"]
            ]
        else:
            self.default_fleet = [
                {"drone_class": d["drone_class"], "home_hub": d["home_hub"]}
                for d in scenario.get("drones", [])
            ]

        self.drones: list[dict[str, Any]] = []
        self._drone_map: dict[str, dict[str, Any]] = {}
        self.fleet_summary: dict[str, Any] = {
            "SCOUT": 0,
            "RUNNER": 0,
            "HEAVY": 0,
            "total_cost": 0,
            "budget": self.fleet_budget,
            "custom_draft": fleet_draft is not None,
        }

        if fleet_draft is not None:
            for idx, entry in enumerate(fleet_draft, start=1):
                d_class = entry["drone_class"]
                home_id = entry["home_hub"]
                spec = _DRONE_SPECS_SNAPSHOT[d_class]
                hub = self._hub_map[home_id]
                did = f"D{idx:02d}_{d_class[0]}"
                drone = {
                    "id": did,
                    "drone_class": d_class,
                    "x": float(hub["x"]),
                    "y": float(hub["y"]),
                    "max_speed": spec["max_speed"],
                    "max_payload": spec["max_payload"],
                    "max_battery": spec["max_battery"],
                    "base_drain": spec["base_drain"],
                    "sensor_radius": spec["sensor_radius"],
                    "battery": spec["max_battery"],
                    "cargo": [],
                    "payload_weight": 0.0,
                    "status": "IDLE",
                    "crashed": False,
                    "debug_label": None,
                    "last_action": "IDLE",
                }
                self.drones.append(drone)
                self._drone_map[did] = drone
                self.fleet_summary[d_class] = self.fleet_summary.get(d_class, 0) + 1
                self.fleet_summary["total_cost"] += int(spec["cost"])
        else:
            spawn_source = scenario.get("drones") or self.default_fleet
            for idx, d in enumerate(spawn_source, start=1):
                d_class = d["drone_class"]
                spec = _DRONE_SPECS_SNAPSHOT[d_class]
                hub = self._hub_map[d["home_hub"]]
                did = d.get("id") or f"D{idx:02d}_{d_class[0]}"
                drone = {
                    "id": did,
                    "drone_class": d_class,
                    "x": float(d.get("x", hub["x"])),
                    "y": float(d.get("y", hub["y"])),
                    "max_speed": spec["max_speed"],
                    "max_payload": spec["max_payload"],
                    "max_battery": spec["max_battery"],
                    "base_drain": spec["base_drain"],
                    "sensor_radius": spec["sensor_radius"],
                    "battery": float(d.get("battery", spec["max_battery"])),
                    "cargo": [],
                    "payload_weight": 0.0,
                    "status": "IDLE",
                    "crashed": False,
                    "debug_label": None,
                    "last_action": "IDLE",
                }
                self.drones.append(drone)
                self._drone_map[did] = drone
                self.fleet_summary[d_class] = self.fleet_summary.get(d_class, 0) + 1
                self.fleet_summary["total_cost"] += int(spec["cost"])

        self.storms: list[dict[str, Any]] = []
        for s in scenario.get("storms", []):
            base_r = float(s.get("base_radius", s["radius"]))
            self.storms.append(
                {
                    "id": s["id"],
                    "x": float(s["x"]),
                    "y": float(s["y"]),
                    "vx": float(s.get("vx", 0.0)),
                    "vy": float(s.get("vy", 0.0)),
                    "radius": base_r,
                    "base_radius": base_r,
                    "surges": [
                        {
                            "warn_tick": int(sg["warn_tick"]),
                            "start_tick": int(sg["start_tick"]),
                            "end_tick": int(sg["end_tick"]),
                            "surge_radius": float(sg["surge_radius"]),
                        }
                        for sg in s.get("surges", [])
                    ],
                }
            )

        self.hub_blackouts: list[dict[str, Any]] = []
        for b in scenario.get("hub_blackouts", []):
            self.hub_blackouts.append(
                {
                    "id": str(b["id"]),
                    "hub_id": str(b["hub_id"]),
                    "warn_tick": int(b["warn_tick"]),
                    "start_tick": int(b["start_tick"]),
                    "end_tick": int(b["end_tick"]),
                }
            )

        self.no_fly_zones: list[dict[str, Any]] = []
        for z in scenario.get("no_fly_zones", []):
            self.no_fly_zones.append(
                {
                    "id": z["id"],
                    "x": float(z["x"]),
                    "y": float(z["y"]),
                    "radius": float(z["radius"]),
                    "warn_tick": int(z["warn_tick"]),
                    "start_tick": int(z["start_tick"]),
                    "end_tick": int(z["end_tick"]),
                }
            )

        self.wind_schedule: list[dict[str, Any]] = sorted(
            scenario.get("wind_schedule", [{"tick": 0, "vx": 0.0, "vy": 0.0}]),
            key=lambda w: w["tick"],
        )
        self.wind: dict[str, float] = {
            "vx": float(self.wind_schedule[0]["vx"]),
            "vy": float(self.wind_schedule[0]["vy"]),
        }

        self._all_orders: list[dict[str, Any]] = []
        self._order_map: dict[str, dict[str, Any]] = {}
        self._hidden_by_zone: dict[str, list[dict[str, Any]]] = {}

        for o in scenario.get("orders", []):
            origin_hub_id = o.get("origin_hub_id") or o.get("hub_id")
            if not origin_hub_id:
                origin_hub_id = min(
                    self.hubs,
                    key=lambda h: distance(h["x"], h["y"], float(o["x"]), float(o["y"])),
                )["id"]
            order = {
                "id": o["id"],
                "x": float(o["x"]),
                "y": float(o["y"]),
                "hub_id": origin_hub_id,
                "origin_hub_id": origin_hub_id,
                "weight": float(o["weight"]),
                "priority": o["priority"],
                "spawn_tick": int(o["spawn_tick"]),
                "deadline_tick": int(o["deadline_tick"]),
                "expire_tick": int(o["expire_tick"]),
                "base_reward": float(o["base_reward"]),
                "perishable": bool(o.get("perishable", False)),
                "decay_rate": float(o.get("decay_rate", 0.0)),
                "first_loaded_tick": None,
                "delivered_freshness": None,
                "status": "PENDING",
                "assigned_drone": None,
                "delivered_tick": None,
                "recon_zone_id": None,
            }
            self._all_orders.append(order)
            self._order_map[order["id"]] = order

        for ho in scenario.get("hidden_orders", []):
            zone_id = str(ho["recon_zone_id"])
            origin_hub_id = ho.get("origin_hub_id") or ho.get("hub_id")
            if not origin_hub_id:
                origin_hub_id = min(
                    self.hubs,
                    key=lambda h: distance(h["x"], h["y"], float(ho["x"]), float(ho["y"])),
                )["id"]
            order = {
                "id": ho["id"],
                "x": float(ho["x"]),
                "y": float(ho["y"]),
                "hub_id": origin_hub_id,
                "origin_hub_id": origin_hub_id,
                "weight": float(ho["weight"]),
                "priority": ho["priority"],
                "spawn_tick": None,
                "deadline_tick": None,
                "expire_tick": None,
                "rel_deadline": int(ho.get("rel_deadline", 30)),
                "rel_expire": int(ho.get("rel_expire", 60)),
                "base_reward": float(ho["base_reward"]),
                "perishable": bool(ho.get("perishable", False)),
                "decay_rate": float(ho.get("decay_rate", 0.0)),
                "first_loaded_tick": None,
                "delivered_freshness": None,
                "status": "HIDDEN",
                "assigned_drone": None,
                "delivered_tick": None,
                "recon_zone_id": zone_id,
            }
            self._all_orders.append(order)
            self._order_map[order["id"]] = order
            self._hidden_by_zone.setdefault(zone_id, []).append(order)

        self.recon_zones: list[dict[str, Any]] = []
        self._recon_map: dict[str, dict[str, Any]] = {}
        for rz in scenario.get("recon_zones", []):
            zid = str(rz["id"])
            zone = {
                "id": zid,
                "x": float(rz["x"]),
                "y": float(rz["y"]),
                "radius": float(rz["radius"]),
                "active_tick": int(rz["active_tick"]),
                "expire_tick": int(rz["expire_tick"]),
                "scanned": False,
                "scanned_tick": None,
                "hidden_order_count": len(self._hidden_by_zone.get(zid, [])),
            }
            self.recon_zones.append(zone)
            self._recon_map[zid] = zone

        self._activate_arrivals()

    def _active_nfzs(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for z in self.no_fly_zones:
            if z["start_tick"] <= self.tick <= z["end_tick"]:
                out.append({**z, "status": "ACTIVE"})
        return out

    def _visible_nfzs(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for z in self.no_fly_zones:
            if z["warn_tick"] <= self.tick <= z["end_tick"]:
                status = "ACTIVE" if self.tick >= z["start_tick"] else "WARNING"
                out.append(
                    {
                        "id": z["id"],
                        "x": z["x"],
                        "y": z["y"],
                        "radius": z["radius"],
                        "warn_tick": z["warn_tick"],
                        "start_tick": z["start_tick"],
                        "end_tick": z["end_tick"],
                        "status": status,
                    }
                )
        return out

    def _visible_recon_zones(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for rz in self.recon_zones:
            if not rz["scanned"] and rz["active_tick"] <= self.tick <= rz["expire_tick"]:
                out.append(
                    {
                        "id": rz["id"],
                        "x": rz["x"],
                        "y": rz["y"],
                        "radius": rz["radius"],
                        "active_tick": rz["active_tick"],
                        "expire_tick": rz["expire_tick"],
                        "scanned": False,
                        "hidden_order_count": rz["hidden_order_count"],
                    }
                )
        return out

    def _wind_forecast(self) -> list[dict[str, Any]]:
        cutoff = self.tick + WIND_FORECAST_HORIZON
        return [
            {
                "tick": int(w["tick"]),
                "vx": float(w["vx"]),
                "vy": float(w["vy"]),
            }
            for w in self.wind_schedule
            if self.tick < w["tick"] <= cutoff
        ]

    def _live_freshness(self, order: dict[str, Any]) -> float:
        if not order["perishable"] or order["decay_rate"] <= 0.0:
            return 1.0
        if order["first_loaded_tick"] is None:
            return 1.0
        end_t = order["delivered_tick"] if order["delivered_tick"] is not None else self.tick
        transit = max(0, end_t - order["first_loaded_tick"])
        return max(PERISHABLE_MIN_FRESHNESS, min(1.0, 1.0 - order["decay_rate"] * transit))

    def _activate_arrivals(self) -> None:
        """Reveal orders whose spawn_tick <= current tick and expire overdue orders."""
        for order in self._all_orders:
            if order["status"] == "PENDING" and order["spawn_tick"] is not None and order["spawn_tick"] <= self.tick:
                order["status"] = "AVAILABLE"
            if (
                order["status"] in ("AVAILABLE", "LOADED")
                and order["expire_tick"] is not None
                and self.tick > order["expire_tick"]
            ):
                if order["status"] == "LOADED" and order["assigned_drone"]:
                    drone = self._drone_map.get(order["assigned_drone"])
                    if drone and order["id"] in drone["cargo"]:
                        drone["cargo"].remove(order["id"])
                        drone["payload_weight"] = max(
                            0.0, round(drone["payload_weight"] - order["weight"], 4)
                        )
                order["status"] = "EXPIRED"
                order["assigned_drone"] = None

    def _hub_power_info(self, hub_id: str) -> dict[str, Any]:
        for b in self.hub_blackouts:
            if b["hub_id"] != hub_id:
                continue
            if b["start_tick"] <= self.tick <= b["end_tick"]:
                return {
                    "power_status": "OUTAGE",
                    "blackout_in": 0,
                    "blackout_end": b["end_tick"],
                }
        for b in self.hub_blackouts:
            if b["hub_id"] != hub_id:
                continue
            if b["warn_tick"] <= self.tick < b["start_tick"]:
                return {
                    "power_status": "WARNING",
                    "blackout_in": b["start_tick"] - self.tick,
                    "blackout_end": b["end_tick"],
                }
        return {"power_status": "ONLINE", "blackout_in": None, "blackout_end": None}

    def _visible_blackouts(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for b in self.hub_blackouts:
            if b["warn_tick"] <= self.tick <= b["end_tick"]:
                status = "OUTAGE" if self.tick >= b["start_tick"] else "WARNING"
                out.append(
                    {
                        "id": b["id"],
                        "hub_id": b["hub_id"],
                        "warn_tick": b["warn_tick"],
                        "start_tick": b["start_tick"],
                        "end_tick": b["end_tick"],
                        "status": status,
                    }
                )
        return out

    def _storm_surge_info(self, s: dict[str, Any]) -> tuple[str, float]:
        for sg in s["surges"]:
            if sg["start_tick"] <= self.tick <= sg["end_tick"]:
                return "SURGE", sg["surge_radius"]
        for sg in s["surges"]:
            if sg["warn_tick"] <= self.tick < sg["start_tick"]:
                return "WARNING", sg["surge_radius"]
        return "CALM", s["base_radius"]

    def _storm_obs(self, s: dict[str, Any], precision: int = 3) -> dict[str, Any]:
        surge_status, target_r = self._storm_surge_info(s)
        return {
            "id": s["id"],
            "x": round(s["x"], precision),
            "y": round(s["y"], precision),
            "vx": round(s["vx"], precision),
            "vy": round(s["vy"], precision),
            "radius": round(s["radius"], 2),
            "base_radius": round(s["base_radius"], 2),
            "surge_status": surge_status,
            "target_radius": round(target_r, 2),
        }

    def _update_environment(self) -> None:
        """Advance wind schedule, wind-coupled storm motion, surge radii, and blackout events."""
        current_wind = self.wind_schedule[0]
        for entry in self.wind_schedule:
            if entry["tick"] <= self.tick:
                current_wind = entry
            else:
                break
        self.wind = {"vx": float(current_wind["vx"]), "vy": float(current_wind["vy"])}

        for s in self.storms:
            nx = s["x"] + s["vx"] + STORM_WIND_COUPLING * self.wind["vx"]
            ny = s["y"] + s["vy"] + STORM_WIND_COUPLING * self.wind["vy"]
            if nx < 0.0:
                nx = -nx
                if s["vx"] < 0.0:
                    s["vx"] = -s["vx"]
            elif nx > MAP_SIZE:
                nx = 2.0 * MAP_SIZE - nx
                if s["vx"] > 0.0:
                    s["vx"] = -s["vx"]
            if ny < 0.0:
                ny = -ny
                if s["vy"] < 0.0:
                    s["vy"] = -s["vy"]
            elif ny > MAP_SIZE:
                ny = 2.0 * MAP_SIZE - ny
                if s["vy"] > 0.0:
                    s["vy"] = -s["vy"]
            s["x"] = max(0.0, min(MAP_SIZE, nx))
            s["y"] = max(0.0, min(MAP_SIZE, ny))

            # Smooth 5-tick ramp for surging storm radii
            rad = s["base_radius"]
            for sg in s["surges"]:
                st, en, sr = sg["start_tick"], sg["end_tick"], sg["surge_radius"]
                if st <= self.tick <= en:
                    ramp_up = min(1.0, (self.tick - st) / 5.0)
                    ramp_dn = min(1.0, (en - self.tick) / 5.0)
                    rad = max(rad, s["base_radius"] + (sr - s["base_radius"]) * min(ramp_up, ramp_dn))
            s["radius"] = rad

        # Emit hub blackout lifecycle events
        for b in self.hub_blackouts:
            hub = self._hub_map.get(b["hub_id"])
            if not hub:
                continue
            if self.tick == b["start_tick"]:
                self.events.append(
                    {
                        "tick": self.tick,
                        "type": "HUB_BLACKOUT",
                        "hub_id": hub["id"],
                        "x": round(hub["x"], 1),
                        "y": round(hub["y"], 1),
                        "end_tick": b["end_tick"],
                    }
                )
            elif self.tick == b["end_tick"] + 1:
                self.events.append(
                    {
                        "tick": self.tick,
                        "type": "HUB_RESTORED",
                        "hub_id": hub["id"],
                        "x": round(hub["x"], 1),
                        "y": round(hub["y"], 1),
                    }
                )

    def _sweep_recon_zones(self, drone: dict[str, Any], sx: float, sy: float, ex: float, ey: float) -> None:
        """Passively scan any active unscanned recon zone within drone's sensor_radius."""
        if drone["crashed"]:
            return
        sr = float(drone["sensor_radius"])
        for rz in self.recon_zones:
            if rz["scanned"]:
                continue
            if not (rz["active_tick"] <= self.tick <= rz["expire_tick"]):
                continue
            if segment_intersects_circle(sx, sy, ex, ey, rz["x"], rz["y"], sr):
                rz["scanned"] = True
                rz["scanned_tick"] = self.tick
                revealed = self._hidden_by_zone.get(rz["id"], [])
                for ho in revealed:
                    if ho["status"] == "HIDDEN":
                        ho["status"] = "AVAILABLE"
                        ho["spawn_tick"] = self.tick
                        ho["deadline_tick"] = self.tick + ho["rel_deadline"]
                        ho["expire_tick"] = self.tick + ho["rel_expire"]
                self.events.append(
                    {
                        "tick": self.tick,
                        "type": "RECON_SCAN",
                        "drone_id": drone["id"],
                        "zone_id": rz["id"],
                        "x": round(rz["x"], 1),
                        "y": round(rz["y"], 1),
                        "revealed_count": len(revealed),
                    }
                )

    def get_init_config(self) -> dict[str, Any]:
        """Return static tick-0 configuration passed to __init__ and select_fleet."""
        return {
            "scenario_id": self.scenario_id,
            "scenario_name": self.scenario_name,
            "biome": self.biome,
            "map_size": MAP_SIZE,
            "max_ticks": self.max_ticks,
            "hub_dock_radius": HUB_DOCK_RADIUS,
            "delivery_radius": DELIVERY_RADIUS,
            "charge_rate": CHARGE_RATE_PER_TICK,
            "wind_drift_factor": WIND_DRIFT_FACTOR,
            "wind_forecast_horizon": WIND_FORECAST_HORIZON,
            "storm_wind_coupling": STORM_WIND_COUPLING,
            "fleet_budget": self.fleet_budget,
            "max_fleet_size": self.max_fleet_size,
            "drone_specs": {k: dict(v) for k, v in _DRONE_SPECS_SNAPSHOT.items()},
            "default_fleet": copy.deepcopy(self.default_fleet),
            "hubs": [
                {
                    "id": h["id"],
                    "name": h["name"],
                    "x": h["x"],
                    "y": h["y"],
                    "charge_pads": h["charge_pads"],
                }
                for h in self.hubs
            ],
            "drones": [
                {
                    "id": d["id"],
                    "drone_class": d["drone_class"],
                    "max_speed": d["max_speed"],
                    "max_payload": d["max_payload"],
                    "max_battery": d["max_battery"],
                    "sensor_radius": d["sensor_radius"],
                    "x": d["x"],
                    "y": d["y"],
                }
                for d in self.drones
            ],
            "initial_storms": [self._storm_obs(s, precision=3) for s in self.storms],
            "initial_wind_forecast": [
                {"tick": int(w["tick"]), "vx": float(w["vx"]), "vy": float(w["vy"])}
                for w in self.wind_schedule
                if w["tick"] <= WIND_FORECAST_HORIZON
            ],
            "initial_hub_blackouts": [
                {
                    "id": b["id"],
                    "hub_id": b["hub_id"],
                    "warn_tick": b["warn_tick"],
                    "start_tick": b["start_tick"],
                    "end_tick": b["end_tick"],
                }
                for b in self.hub_blackouts
                if b["warn_tick"] <= WIND_FORECAST_HORIZON
            ],
            "initial_recon_zones": [
                {
                    "id": rz["id"],
                    "x": rz["x"],
                    "y": rz["y"],
                    "radius": rz["radius"],
                    "active_tick": rz["active_tick"],
                    "expire_tick": rz["expire_tick"],
                    "hidden_order_count": rz["hidden_order_count"],
                }
                for rz in self.recon_zones
            ],
        }

    def get_observation(self) -> dict[str, Any]:
        """Return pure online WorldState visible to the controller at current tick."""
        waiting_counts: dict[str, int] = {h["id"]: 0 for h in self.hubs}
        visible_orders: list[dict[str, Any]] = []
        for o in self._all_orders:
            if o["status"] in ("AVAILABLE", "LOADED") and o["spawn_tick"] is not None and o["spawn_tick"] <= self.tick:
                if o["status"] == "AVAILABLE":
                    waiting_counts[o["hub_id"]] = waiting_counts.get(o["hub_id"], 0) + 1
                visible_orders.append(
                    {
                        "id": o["id"],
                        "x": o["x"],
                        "y": o["y"],
                        "hub_id": o["hub_id"],
                        "origin_hub_id": o["origin_hub_id"],
                        "weight": o["weight"],
                        "priority": o["priority"],
                        "spawn_tick": o["spawn_tick"],
                        "deadline_tick": o["deadline_tick"],
                        "expire_tick": o["expire_tick"],
                        "base_reward": o["base_reward"],
                        "perishable": o["perishable"],
                        "decay_rate": o["decay_rate"],
                        "first_loaded_tick": o["first_loaded_tick"],
                        "status": o["status"],
                        "assigned_drone": o["assigned_drone"],
                    }
                )

        return {
            "tick": self.tick,
            "max_ticks": self.max_ticks,
            "map_size": MAP_SIZE,
            "wind": {"vx": self.wind["vx"], "vy": self.wind["vy"]},
            "wind_forecast": self._wind_forecast(),
            "storms": [self._storm_obs(s, precision=3) for s in self.storms],
            "no_fly_zones": self._visible_nfzs(),
            "hub_blackouts": self._visible_blackouts(),
            "recon_zones": self._visible_recon_zones(),
            "hubs": [
                {
                    "id": h["id"],
                    "name": h["name"],
                    "x": h["x"],
                    "y": h["y"],
                    "charge_pads": h["charge_pads"],
                    "occupied_pads": h["occupied_pads"],
                    "waiting_orders": waiting_counts.get(h["id"], 0),
                    **self._hub_power_info(h["id"]),
                }
                for h in self.hubs
            ],
            "drones": [
                {
                    "id": d["id"],
                    "drone_class": d["drone_class"],
                    "x": round(d["x"], 3),
                    "y": round(d["y"], 3),
                    "battery": round(d["battery"], 3),
                    "max_battery": d["max_battery"],
                    "max_speed": d["max_speed"],
                    "max_payload": d["max_payload"],
                    "sensor_radius": d["sensor_radius"],
                    "payload_weight": round(d["payload_weight"], 3),
                    "cargo": list(d["cargo"]),
                    "status": d["status"],
                    "crashed": d["crashed"],
                }
                for d in self.drones
            ],
            "orders": visible_orders,
        }

    def _is_at_hub(self, drone: dict[str, Any], hub_id: str | None = None) -> dict[str, Any] | None:
        if hub_id is not None:
            hub = self._hub_map.get(hub_id)
            if hub and distance(drone["x"], drone["y"], hub["x"], hub["y"]) <= HUB_DOCK_RADIUS:
                return hub
            return None
        for hub in self.hubs:
            if distance(drone["x"], drone["y"], hub["x"], hub["y"]) <= HUB_DOCK_RADIUS:
                return hub
        return None

    def step(self, raw_actions: Any) -> list[str]:
        """Advance simulation by 1 tick using controller's actions. Returns tick errors."""
        if self.tick >= self.max_ticks:
            return []

        known_drone_ids = {d["id"] for d in self.drones}
        known_hub_ids = {h["id"] for h in self.hubs}
        visible_order_ids = {
            o["id"]
            for o in self._all_orders
            if o["status"] in ("AVAILABLE", "LOADED")
            and o["spawn_tick"] is not None
            and o["spawn_tick"] <= self.tick
        }

        actions, tick_errors = validate_tick_actions(
            raw_actions,
            known_drone_ids=known_drone_ids,
            known_hub_ids=known_hub_ids,
            visible_order_ids=visible_order_ids,
        )
        self.invalid_actions += len(tick_errors)

        action_by_drone: dict[str, dict[str, Any]] = {}
        for act in actions:
            action_by_drone[act["drone_id"]] = act

        for h in self.hubs:
            h["occupied_pads"] = 0

        active_nfzs = self._active_nfzs()
        charge_requests: dict[str, list[dict[str, Any]]] = {h["id"]: [] for h in self.hubs}

        for drone in self.drones:
            if drone["crashed"]:
                drone["status"] = "CRASHED"
                drone["last_action"] = "CRASHED"
                continue

            act = action_by_drone.get(drone["id"])
            if act is not None and act.get("debug_label") is not None:
                drone["debug_label"] = act["debug_label"]

            if act is None or act["type"] == "IDLE":
                drone["last_action"] = "IDLE"
                self._apply_idle_if_airborne(drone, active_nfzs)
                continue

            atype = act["type"]
            drone["last_action"] = atype

            if atype == "MOVE":
                tx = act["x"]
                ty = act["y"]
                start_x, start_y = drone["x"], drone["y"]
                storm_start = in_storm(start_x, start_y, self.storms)
                nfz_start = in_nfz(start_x, start_y, active_nfzs)
                eff_speed = (
                    drone["max_speed"]
                    * (STORM_SPEED_MULT if storm_start else 1.0)
                    * (NFZ_SPEED_MULT if nfz_start else 1.0)
                )
                dx = tx - start_x
                dy = ty - start_y
                dist_to_target = math.hypot(dx, dy)
                if dist_to_target > 1e-6:
                    step_len = min(dist_to_target, eff_speed)
                    ux = dx / dist_to_target
                    uy = dy / dist_to_target
                    move_dx = ux * step_len + WIND_DRIFT_FACTOR * self.wind["vx"]
                    move_dy = uy * step_len + WIND_DRIFT_FACTOR * self.wind["vy"]
                else:
                    move_dx = WIND_DRIFT_FACTOR * self.wind["vx"]
                    move_dy = WIND_DRIFT_FACTOR * self.wind["vy"]

                nx = max(0.0, min(MAP_SIZE, start_x + move_dx))
                ny = max(0.0, min(MAP_SIZE, start_y + move_dy))
                actual_dist = math.hypot(nx - start_x, ny - start_y)

                # Exact analytical segment-circle intersection checks
                storm_hit = intersects_storm(start_x, start_y, nx, ny, self.storms)
                hit_nfz = next(
                    (
                        z
                        for z in active_nfzs
                        if segment_intersects_circle(
                            start_x, start_y, nx, ny, z["x"], z["y"], z["radius"]
                        )
                    ),
                    None,
                )

                mult = STORM_BATTERY_MULT if storm_hit else 1.0
                drain = (
                    drone["base_drain"]
                    + DIST_DRAIN_COEFF * actual_dist
                    + WEIGHT_DRAIN_COEFF * drone["payload_weight"]
                ) * mult
                if hit_nfz is not None:
                    drain += NFZ_EXTRA_DRAIN
                    self.nfz_violations += 1
                    self.events.append(
                        {
                            "tick": self.tick,
                            "type": "NFZ_VIOLATION",
                            "drone_id": drone["id"],
                            "nfz_id": hit_nfz["id"],
                            "x": round(nx, 1),
                            "y": round(ny, 1),
                        }
                    )

                drone["x"] = nx
                drone["y"] = ny
                drone["status"] = "MOVING"
                # Strict battery check: cannot glide into a hub on insufficient battery
                self._consume_battery(drone, drain)
                if not drone["crashed"]:
                    self._sweep_recon_zones(drone, start_x, start_y, nx, ny)

            elif atype == "LOAD":
                hub = self._is_at_hub(drone, act["hub_id"])
                if hub is None:
                    self.invalid_actions += 1
                    tick_errors.append(
                        f"Drone '{drone['id']}' not within dock radius of hub '{act['hub_id']}'."
                    )
                    self._apply_idle_if_airborne(drone, active_nfzs)
                    continue

                loaded_any = False
                for oid in act["order_ids"]:
                    order = self._order_map.get(oid)
                    if order is None or order["status"] != "AVAILABLE":
                        self.invalid_actions += 1
                        tick_errors.append(f"Order '{oid}' is not available to load.")
                        continue
                    if order["hub_id"] != hub["id"]:
                        self.invalid_actions += 1
                        tick_errors.append(
                            f"Order '{oid}' belongs to hub '{order['hub_id']}', not '{hub['id']}'."
                        )
                        continue
                    if drone["payload_weight"] + order["weight"] > drone["max_payload"] + 1e-6:
                        self.invalid_actions += 1
                        tick_errors.append(
                            f"Drone '{drone['id']}' payload limit exceeded loading '{oid}'."
                        )
                        continue
                    order["status"] = "LOADED"
                    order["assigned_drone"] = drone["id"]
                    if order["first_loaded_tick"] is None:
                        order["first_loaded_tick"] = self.tick
                    drone["cargo"].append(oid)
                    drone["payload_weight"] = round(drone["payload_weight"] + order["weight"], 4)
                    loaded_any = True
                drone["status"] = "LOADING" if loaded_any else "DOCKED"
                self._sweep_recon_zones(drone, drone["x"], drone["y"], drone["x"], drone["y"])

            elif atype == "UNLOAD":
                hub = self._is_at_hub(drone, act["hub_id"])
                if hub is None:
                    self.invalid_actions += 1
                    tick_errors.append(
                        f"Drone '{drone['id']}' not within dock radius of hub '{act['hub_id']}' to UNLOAD."
                    )
                    self._apply_idle_if_airborne(drone, active_nfzs)
                    continue

                unloaded_ids: list[str] = []
                for oid in act["order_ids"]:
                    order = self._order_map.get(oid)
                    if order is None or oid not in drone["cargo"] or order["status"] != "LOADED":
                        self.invalid_actions += 1
                        tick_errors.append(
                            f"Drone '{drone['id']}' is not carrying '{oid}' to UNLOAD."
                        )
                        continue
                    drone["cargo"].remove(oid)
                    drone["payload_weight"] = max(
                        0.0, round(drone["payload_weight"] - order["weight"], 4)
                    )
                    order["status"] = "AVAILABLE"
                    order["hub_id"] = hub["id"]
                    order["assigned_drone"] = None
                    # Preserve immutable origin_hub_id and first_loaded_tick
                    unloaded_ids.append(oid)

                if unloaded_ids:
                    drone["status"] = "UNLOADING"
                    self.events.append(
                        {
                            "tick": self.tick,
                            "type": "UNLOAD",
                            "drone_id": drone["id"],
                            "hub_id": hub["id"],
                            "x": round(hub["x"], 1),
                            "y": round(hub["y"], 1),
                            "order_ids": unloaded_ids,
                            "count": len(unloaded_ids),
                        }
                    )
                else:
                    drone["status"] = "DOCKED"
                self._sweep_recon_zones(drone, drone["x"], drone["y"], drone["x"], drone["y"])

            elif atype == "DELIVER":
                oid = act["order_id"]
                order = self._order_map.get(oid)
                if order is None or oid not in drone["cargo"] or order["status"] != "LOADED":
                    self.invalid_actions += 1
                    tick_errors.append(f"Drone '{drone['id']}' is not carrying '{oid}'.")
                    self._apply_idle_if_airborne(drone, active_nfzs)
                    continue
                d_to_order = distance(drone["x"], drone["y"], order["x"], order["y"])
                if d_to_order > DELIVERY_RADIUS:
                    self.invalid_actions += 1
                    tick_errors.append(
                        f"Drone '{drone['id']}' too far ({d_to_order:.1f}) to deliver '{oid}'."
                    )
                    self._apply_idle_if_airborne(drone, active_nfzs)
                    continue

                at_hub = self._is_at_hub(drone) is not None
                drain = 0.0
                if not at_hub:
                    mult = STORM_BATTERY_MULT if in_storm(drone["x"], drone["y"], self.storms) else 1.0
                    drain = 0.3 * mult
                    if in_nfz(drone["x"], drone["y"], active_nfzs):
                        drain += NFZ_EXTRA_DRAIN
                        self.nfz_violations += 1
                        self.events.append(
                            {
                                "tick": self.tick,
                                "type": "NFZ_VIOLATION",
                                "drone_id": drone["id"],
                                "x": round(drone["x"], 1),
                                "y": round(drone["y"], 1),
                            }
                        )
                    # Prevent kamikaze delivery: must have enough battery BEFORE marking delivered.
                    if drone["battery"] + 1e-6 < drain:
                        self._consume_battery(drone, drain)
                        continue

                drone["cargo"].remove(oid)
                drone["payload_weight"] = max(
                    0.0, round(drone["payload_weight"] - order["weight"], 4)
                )
                order["status"] = "DELIVERED"
                order["delivered_tick"] = self.tick
                order["assigned_drone"] = None

                freshness = self._live_freshness(order)
                order["delivered_freshness"] = round(freshness, 4)

                # Always use immutable origin_hub_id (prevents relay distance farming)
                origin_hub = self._hub_map[order["origin_hub_id"]]
                trip_dist = distance(origin_hub["x"], origin_hub["y"], order["x"], order["y"])
                self.useful_work += (order["weight"] + WORK_WEIGHT_FLOOR) * trip_dist

                ontime = self.tick <= order["deadline_tick"]
                pw = PRIORITY_WEIGHTS.get(order["priority"], 1.0)
                est_pts = round(order["base_reward"] * pw * freshness * (1.0 if ontime else 0.5), 1)

                drone["status"] = "DELIVERING"
                self.events.append(
                    {
                        "tick": self.tick,
                        "type": "DELIVERY",
                        "drone_id": drone["id"],
                        "order_id": oid,
                        "priority": order["priority"],
                        "perishable": order["perishable"],
                        "freshness": round(freshness, 3),
                        "ontime": ontime,
                        "points": est_pts,
                        "x": round(order["x"], 1),
                        "y": round(order["y"], 1),
                    }
                )
                if not at_hub:
                    self._consume_battery(drone, drain)
                if not drone["crashed"]:
                    self._sweep_recon_zones(drone, drone["x"], drone["y"], drone["x"], drone["y"])

            elif atype == "CHARGE":
                hub = self._is_at_hub(drone, act["hub_id"])
                if hub is None:
                    self.invalid_actions += 1
                    tick_errors.append(
                        f"Drone '{drone['id']}' cannot CHARGE; not docked at '{act['hub_id']}'."
                    )
                    self._apply_idle_if_airborne(drone, active_nfzs)
                    continue
                charge_requests[hub["id"]].append(drone)
                self._sweep_recon_zones(drone, drone["x"], drone["y"], drone["x"], drone["y"])

        # Resolve hub charging pad contention deterministically (lowest battery ratio first)
        for hub_id, req_drones in charge_requests.items():
            hub = self._hub_map[hub_id]
            pinfo = self._hub_power_info(hub_id)
            if pinfo["power_status"] == "OUTAGE":
                for drone in req_drones:
                    drone["status"] = "NO_POWER"
                continue
            req_drones.sort(key=lambda d: (d["battery"] / d["max_battery"], d["id"]))
            pads = hub["charge_pads"]
            for idx, drone in enumerate(req_drones):
                if idx < pads:
                    hub["occupied_pads"] += 1
                    drone["battery"] = min(
                        drone["max_battery"], drone["battery"] + CHARGE_RATE_PER_TICK
                    )
                    drone["status"] = "CHARGING"
                else:
                    drone["status"] = "WAITING_PAD"

        if self.record_replay:
            self._record_frame()

        self.tick += 1
        self._update_environment()
        self._activate_arrivals()
        return tick_errors

    def _apply_idle_if_airborne(
        self,
        drone: dict[str, Any],
        active_nfzs: list[dict[str, Any]] | None = None,
    ) -> None:
        if self._is_at_hub(drone) is not None:
            drone["status"] = "DOCKED"
        else:
            drone["status"] = "HOVER"
            nfzs = active_nfzs if active_nfzs is not None else self._active_nfzs()
            mult = STORM_BATTERY_MULT if in_storm(drone["x"], drone["y"], self.storms) else 1.0
            drain = HOVER_DRAIN * mult
            if in_nfz(drone["x"], drone["y"], nfzs):
                drain += NFZ_EXTRA_DRAIN
                self.nfz_violations += 1
                self.events.append(
                    {
                        "tick": self.tick,
                        "type": "NFZ_VIOLATION",
                        "drone_id": drone["id"],
                        "x": round(drone["x"], 1),
                        "y": round(drone["y"], 1),
                    }
                )
            self._consume_battery(drone, drain)
        if not drone["crashed"]:
            self._sweep_recon_zones(drone, drone["x"], drone["y"], drone["x"], drone["y"])

    def _consume_battery(self, drone: dict[str, Any], drain: float) -> None:
        """Consume full drain from battery. Crashes strictly when insufficient energy."""
        self.total_battery_used += drain
        insufficient = (drone["battery"] + 1e-6) < drain
        drone["battery"] = max(0.0, drone["battery"] - drain)
        should_crash = insufficient or (
            drone["battery"] <= 0.0 and self._is_at_hub(drone) is None
        )

        if should_crash:
            drone["battery"] = 0.0
            drone["crashed"] = True
            drone["status"] = "CRASHED"
            for oid in list(drone["cargo"]):
                o = self._order_map.get(oid)
                if o and o["status"] == "LOADED":
                    o["status"] = "FAILED"
                    o["assigned_drone"] = None
            drone["cargo"].clear()
            drone["payload_weight"] = 0.0
            self.events.append(
                {
                    "tick": self.tick,
                    "type": "CRASH",
                    "drone_id": drone["id"],
                    "x": round(drone["x"], 1),
                    "y": round(drone["y"], 1),
                }
            )

    def _record_frame(self) -> None:
        score_now = self.get_score()
        waiting_counts: dict[str, int] = {h["id"]: 0 for h in self.hubs}
        visible_orders: list[dict[str, Any]] = []
        for o in self._all_orders:
            if (
                o["spawn_tick"] is not None
                and o["spawn_tick"] <= self.tick
                and o["status"] in ("AVAILABLE", "LOADED")
            ):
                if o["status"] == "AVAILABLE":
                    waiting_counts[o["hub_id"]] = waiting_counts.get(o["hub_id"], 0) + 1
                visible_orders.append(
                    {
                        "id": o["id"],
                        "x": round(o["x"], 1),
                        "y": round(o["y"], 1),
                        "hub_id": o["hub_id"],
                        "origin_hub_id": o["origin_hub_id"],
                        "weight": o["weight"],
                        "priority": o["priority"],
                        "spawn_tick": o["spawn_tick"],
                        "deadline_tick": o["deadline_tick"],
                        "expire_tick": o["expire_tick"],
                        "perishable": o["perishable"],
                        "decay_rate": o["decay_rate"],
                        "freshness": round(self._live_freshness(o), 3),
                        "status": o["status"],
                        "assigned_drone": o["assigned_drone"],
                    }
                )

        self.frames.append(
            {
                "tick": self.tick,
                "score": score_now["total_score"],
                "components": score_now["components"],
                "wind": {"vx": round(self.wind["vx"], 2), "vy": round(self.wind["vy"], 2)},
                "wind_forecast": self._wind_forecast(),
                "storms": [self._storm_obs(s, precision=1) for s in self.storms],
                "no_fly_zones": self._visible_nfzs(),
                "hub_blackouts": self._visible_blackouts(),
                "recon_zones": self._visible_recon_zones(),
                "hubs": [
                    {
                        "id": h["id"],
                        "occupied_pads": h["occupied_pads"],
                        "waiting_orders": waiting_counts.get(h["id"], 0),
                        **self._hub_power_info(h["id"]),
                    }
                    for h in self.hubs
                ],
                "drones": [
                    {
                        "id": d["id"],
                        "drone_class": d["drone_class"],
                        "x": round(d["x"], 1),
                        "y": round(d["y"], 1),
                        "battery": round(d["battery"], 1),
                        "max_battery": d["max_battery"],
                        "sensor_radius": d["sensor_radius"],
                        "payload_weight": round(d["payload_weight"], 1),
                        "max_payload": d["max_payload"],
                        "cargo": list(d["cargo"]),
                        "status": d["status"],
                        "crashed": d["crashed"],
                        "debug_label": d["debug_label"],
                    }
                    for d in self.drones
                ],
                "orders": visible_orders,
                "stats": score_now["stats"],
            }
        )

    def get_score(self, as_of_tick: int | None = None) -> dict[str, Any]:
        crashed_count = sum(1 for d in self.drones if d["crashed"])
        recon_scanned = sum(1 for rz in self.recon_zones if rz["scanned"])
        recon_total = len(self.recon_zones)

        target_tick = self.tick if as_of_tick is None else as_of_tick
        scored_orders: list[dict[str, Any]] = []
        for o in self._all_orders:
            if o["status"] == "HIDDEN":
                rz = self._recon_map.get(o["recon_zone_id"]) if o["recon_zone_id"] else None
                if rz and rz["active_tick"] <= target_tick:
                    scored_orders.append(o)
            elif o["spawn_tick"] is not None and o["spawn_tick"] <= target_tick:
                scored_orders.append(o)

        return compute_scenario_score(
            orders=scored_orders,
            crashed_drones=crashed_count,
            invalid_actions=self.invalid_actions,
            useful_work=self.useful_work,
            total_battery_used=self.total_battery_used,
            nfz_violations=self.nfz_violations,
            total_orders_override=len(self._all_orders),
            recon_scanned=recon_scanned,
            recon_total=recon_total,
        )

    def get_replay_data(self, team_name: str = "Local Bot") -> dict[str, Any]:
        final_score = self.get_score()
        return {
            "engine_version": self.ENGINE_VERSION,
            "team_name": team_name,
            "scenario_id": self.scenario_id,
            "scenario_name": self.scenario_name,
            "biome": self.biome,
            "seed": self.seed,
            "map_size": MAP_SIZE,
            "max_ticks": self.max_ticks,
            "fleet_budget": self.fleet_budget,
            "fleet_cost": self.fleet_summary["total_cost"],
            "fleet_summary": copy.deepcopy(self.fleet_summary),
            "hubs": [
                {
                    "id": h["id"],
                    "name": h["name"],
                    "x": h["x"],
                    "y": h["y"],
                    "charge_pads": h["charge_pads"],
                }
                for h in self.hubs
            ],
            "final_score": final_score,
            "events": self.events,
            "frames": self.frames,
        }
