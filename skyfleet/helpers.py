"""Pure planning and physics helper utilities for Decode the Storm."""

from __future__ import annotations

import math
from types import MappingProxyType
from typing import Any

DRONE_SPECS: MappingProxyType[str, MappingProxyType[str, float]] = MappingProxyType(
    {
        "SCOUT": MappingProxyType(
            {
                "cost": 80,
                "max_speed": 42.0,
                "max_payload": 4.0,
                "max_battery": 85.0,
                "base_drain": 0.9,
                "sensor_radius": 160.0,
            }
        ),
        "RUNNER": MappingProxyType(
            {
                "cost": 110,
                "max_speed": 32.0,
                "max_payload": 7.5,
                "max_battery": 115.0,
                "base_drain": 1.1,
                "sensor_radius": 100.0,
            }
        ),
        "HEAVY": MappingProxyType(
            {
                "cost": 150,
                "max_speed": 22.0,
                "max_payload": 16.0,
                "max_battery": 155.0,
                "base_drain": 1.5,
                "sensor_radius": 80.0,
            }
        ),
    }
)

WIND_DRIFT_FACTOR = 0.35
WIND_FORECAST_HORIZON = 20
STORM_SPEED_MULT = 0.55
STORM_BATTERY_MULT = 2.4
STORM_WIND_COUPLING = 0.15
NFZ_SPEED_MULT = 0.50
NFZ_EXTRA_DRAIN = 6.0
PERISHABLE_MIN_FRESHNESS = 0.35
WORK_WEIGHT_FLOOR = 2.0
EFFICIENCY_HALF_SAT = 32.0
EARLY_BONUS_MAX = 60.0
DIST_DRAIN_COEFF = 0.035
WEIGHT_DRAIN_COEFF = 0.12
HOVER_DRAIN = 0.6
HUB_DOCK_RADIUS = 25.0
DELIVERY_RADIUS = 20.0
CHARGE_RATE_PER_TICK = 9.0


def distance(x1: float, y1: float, x2: float, y2: float) -> float:
    """Euclidean distance between two 2D points."""
    return math.hypot(x2 - x1, y2 - y1)


def segment_intersects_circle(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    cx: float,
    cy: float,
    radius: float,
) -> bool:
    """Exact analytical test for whether line segment (x1,y1)->(x2,y2) intersects circle (cx,cy,radius)."""
    dx = x2 - x1
    dy = y2 - y1
    seg_len_sq = dx * dx + dy * dy
    if seg_len_sq <= 1e-12:
        return math.hypot(cx - x1, cy - y1) <= radius
    t = ((cx - x1) * dx + (cy - y1) * dy) / seg_len_sq
    t = max(0.0, min(1.0, t))
    closest_x = x1 + t * dx
    closest_y = y1 + t * dy
    return math.hypot(cx - closest_x, cy - closest_y) <= radius


def in_storm(x: float, y: float, storms: list[dict[str, Any]]) -> bool:
    """Return True if point (x, y) lies inside any active storm circle."""
    for s in storms:
        if math.hypot(x - s["x"], y - s["y"]) <= s["radius"]:
            return True
    return False


def intersects_storm(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    storms: list[dict[str, Any]],
    samples: int = 8,  # retained for API compatibility
) -> bool:
    """Return True if the segment (x1,y1)->(x2,y2) intersects any storm circle (exact)."""
    del samples
    if not storms:
        return False
    for s in storms:
        if segment_intersects_circle(x1, y1, x2, y2, s["x"], s["y"], s["radius"]):
            return True
    return False


def in_nfz(x: float, y: float, no_fly_zones: list[dict[str, Any]]) -> bool:
    """Return True if point (x, y) lies inside any ACTIVE no-fly zone circle."""
    for z in no_fly_zones:
        if z.get("status", "ACTIVE") != "ACTIVE":
            continue
        if math.hypot(x - z["x"], y - z["y"]) <= z["radius"]:
            return True
    return False


def intersects_nfz(
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    no_fly_zones: list[dict[str, Any]],
) -> bool:
    """Return True if the segment (x1,y1)->(x2,y2) intersects any ACTIVE no-fly zone."""
    if not no_fly_zones:
        return False
    for z in no_fly_zones:
        if z.get("status", "ACTIVE") != "ACTIVE":
            continue
        if segment_intersects_circle(x1, y1, x2, y2, z["x"], z["y"], z["radius"]):
            return True
    return False


def eta_ticks(
    drone: dict[str, Any],
    target_x: float,
    target_y: float,
    wind: dict[str, float] | None = None,
    storms: list[dict[str, Any]] | None = None,
    no_fly_zones: list[dict[str, Any]] | None = None,
) -> int:
    """Estimate ticks required for a drone to fly from current position to target."""
    d = distance(drone["x"], drone["y"], target_x, target_y)
    if d <= 1e-6:
        return 0
    speed = float(drone.get("max_speed", DRONE_SPECS[drone["drone_class"]]["max_speed"]))
    if storms and intersects_storm(drone["x"], drone["y"], target_x, target_y, storms):
        speed *= STORM_SPEED_MULT
    if no_fly_zones and in_nfz(drone["x"], drone["y"], no_fly_zones):
        speed *= NFZ_SPEED_MULT
    if wind:
        dx = (target_x - drone["x"]) / d
        dy = (target_y - drone["y"]) / d
        wind_along = WIND_DRIFT_FACTOR * (wind.get("vx", 0.0) * dx + wind.get("vy", 0.0) * dy)
        speed = max(4.0, speed + wind_along)
    return max(1, math.ceil(d / speed))


def estimate_battery(
    drone_class: str,
    dist: float,
    payload_weight: float = 0.0,
    through_storm: bool = False,
    through_nfz: bool = False,
) -> float:
    """Estimate total battery consumed to cover `dist` units carrying `payload_weight`."""
    if dist <= 1e-6:
        return 0.0
    spec = DRONE_SPECS[drone_class]
    ticks = max(
        1,
        math.ceil(dist / (spec["max_speed"] * (STORM_SPEED_MULT if through_storm else 1.0))),
    )
    step_dist = dist / ticks
    per_tick = (
        spec["base_drain"]
        + DIST_DRAIN_COEFF * step_dist
        + WEIGHT_DRAIN_COEFF * payload_weight
    ) * (STORM_BATTERY_MULT if through_storm else 1.0)
    total = ticks * per_tick
    if through_nfz:
        total += NFZ_EXTRA_DRAIN
    return total


def nearest_hub(x: float, y: float, hubs: list[dict[str, Any]]) -> dict[str, Any]:
    """Return the hub dictionary closest to (x, y)."""
    return min(hubs, key=lambda h: distance(x, y, h["x"], h["y"]))


def reachable_hubs(
    drone: dict[str, Any],
    hubs: list[dict[str, Any]],
    storms: list[dict[str, Any]] | None = None,
    safety_margin: float = 5.0,
    no_fly_zones: list[dict[str, Any]] | None = None,
    require_power: bool = False,
) -> list[dict[str, Any]]:
    """Return hubs reachable with the drone's current battery plus safety margin."""
    out: list[dict[str, Any]] = []
    payload_w = float(drone.get("payload_weight", 0.0))
    for h in hubs:
        if require_power and h.get("power_status") == "OUTAGE":
            continue
        d = max(0.0, distance(drone["x"], drone["y"], h["x"], h["y"]) - HUB_DOCK_RADIUS)
        if d <= 1e-6:
            out.append(h)
            continue
        storm = bool(storms and intersects_storm(drone["x"], drone["y"], h["x"], h["y"], storms))
        nfz = bool(
            no_fly_zones
            and intersects_nfz(drone["x"], drone["y"], h["x"], h["y"], no_fly_zones)
        )
        cost = estimate_battery(
            drone["drone_class"], d, payload_w, through_storm=storm, through_nfz=nfz
        )
        if drone["battery"] >= cost + safety_margin:
            out.append(h)
    return sorted(out, key=lambda h: distance(drone["x"], drone["y"], h["x"], h["y"]))
