"""Deterministic uncapped-ceiling scoring engine for Decode the Storm."""

from __future__ import annotations

import math
from typing import Any

from .helpers import (
    EARLY_BONUS_MAX,
    EFFICIENCY_HALF_SAT,
    PERISHABLE_MIN_FRESHNESS,
    WORK_WEIGHT_FLOOR,
)

PRIORITY_WEIGHTS: dict[str, float] = {
    "STANDARD": 1.0,
    "URGENT": 2.0,
    "CRITICAL": 4.0,
}

# Retained for backward-compat references; efficiency now uses asymptotic half-saturation.
EFFICIENCY_REFERENCE_RATIO = 48.0
EFFICIENCY_COVERAGE_THRESHOLD = 0.30


def clamp01(val: float) -> float:
    fval = float(val)
    if not math.isfinite(fval):
        return 0.0
    return max(0.0, min(1.0, fval))


def compute_order_freshness(order: dict[str, Any], delivered_tick: int | None = None) -> float:
    """Compute perishable freshness factor in [0.35, 1.0]."""
    if not order.get("perishable", False):
        return 1.0
    decay_rate = float(order.get("decay_rate", 0.0))
    if decay_rate <= 0.0:
        return 1.0
    if "delivered_freshness" in order and order["delivered_freshness"] is not None:
        return max(PERISHABLE_MIN_FRESHNESS, min(1.0, float(order["delivered_freshness"])))
    d_tick = delivered_tick if delivered_tick is not None else order.get("delivered_tick")
    first_loaded = order.get("first_loaded_tick")
    if d_tick is None or first_loaded is None:
        return 1.0
    transit_ticks = max(0, int(d_tick) - int(first_loaded))
    return max(PERISHABLE_MIN_FRESHNESS, min(1.0, 1.0 - decay_rate * transit_ticks))


def compute_scenario_score(
    orders: list[dict[str, Any]],
    crashed_drones: int,
    invalid_actions: int,
    useful_work: float | None = None,
    total_battery_used: float = 0.0,
    nfz_violations: int = 0,
    delivered_count_override: int | None = None,
    total_orders_override: int | None = None,
    useful_payload_distance: float | None = None,
    recon_scanned: int = 0,
    recon_total: int = 0,
) -> dict[str, Any]:
    """Compute scenario score (1000 base + uncapped up to +60 early-turnaround bonus)."""
    work_val = (
        float(useful_work)
        if useful_work is not None
        else float(useful_payload_distance or 0.0)
    )

    total_possible_weighted = 0.0
    delivered_weighted = 0.0
    ontime_weighted = 0.0
    early_weighted = 0.0
    delivered_count = 0
    ontime_count = 0
    late_count = 0

    for order in orders:
        pw = PRIORITY_WEIGHTS.get(order["priority"], 1.0)
        val = float(order["base_reward"]) * pw
        total_possible_weighted += val

        status = order.get("status")
        if status == "DELIVERED":
            delivered_count += 1
            d_tick = order.get("delivered_tick")
            freshness = compute_order_freshness(order, d_tick)
            fresh_val = val * freshness
            if d_tick is not None and d_tick <= order["deadline_tick"]:
                delivered_weighted += fresh_val
                ontime_weighted += fresh_val
                ontime_count += 1
                if order["priority"] in ("CRITICAL", "URGENT"):
                    span = max(1, int(order["deadline_tick"]) - int(order.get("spawn_tick") or 0))
                    slack_frac = clamp01((int(order["deadline_tick"]) - int(d_tick)) / span)
                    early_weighted += fresh_val * slack_frac
            else:
                # Grace window late delivery: 50% value (after freshness), 0 SLA
                delivered_weighted += 0.5 * fresh_val
                late_count += 1

    if total_possible_weighted > 0.0:
        delivery_ratio = clamp01(delivered_weighted / total_possible_weighted)
        sla_ratio = clamp01(ontime_weighted / total_possible_weighted)
        early_ratio = clamp01(early_weighted / total_possible_weighted)
    else:
        delivery_ratio = 0.0
        sla_ratio = 0.0
        early_ratio = 0.0

    actual_delivered = (
        delivered_count_override if delivered_count_override is not None else delivered_count
    )
    if actual_delivered <= 0:
        safety_ratio = 0.0
    else:
        safety_ratio = clamp01(
            1.0
            - 0.20 * crashed_drones
            - 0.05 * nfz_violations
            - 0.004 * invalid_actions
        )

    total_ord = total_orders_override if total_orders_override is not None else len(orders)
    coverage_factor = clamp01(
        actual_delivered / max(1.0, EFFICIENCY_COVERAGE_THRESHOLD * total_ord)
    )
    if (
        actual_delivered <= 0
        or not math.isfinite(total_battery_used)
        or total_battery_used <= 1e-6
    ):
        eff_raw = 0.0
        efficiency_ratio = 0.0
    elif not math.isfinite(work_val) or work_val <= 0.0:
        eff_raw = 0.0
        efficiency_ratio = 0.0
    else:
        eff_raw = work_val / total_battery_used
        if not math.isfinite(eff_raw) or eff_raw <= 0.0:
            eff_raw = 0.0
            efficiency_ratio = 0.0
        else:
            # Asymptotic strictly increasing curve: never hits a hard wall at 48.0!
            efficiency_ratio = clamp01(
                (eff_raw / (eff_raw + EFFICIENCY_HALF_SAT)) * coverage_factor
            )

    delivery_pts = round(delivery_ratio * 450.0, 2)
    sla_pts = round(sla_ratio * 250.0, 2)
    efficiency_pts = round(efficiency_ratio * 175.0, 2)
    safety_pts = round(safety_ratio * 125.0, 2)
    early_bonus_pts = round(early_ratio * EARLY_BONUS_MAX, 2)
    raw_total = delivery_pts + sla_pts + efficiency_pts + safety_pts + early_bonus_pts
    total_score = round(max(0.0, raw_total), 2) if math.isfinite(raw_total) else 0.0

    safe_work_val = round(work_val, 2) if math.isfinite(work_val) else 0.0
    safe_battery = round(total_battery_used, 2) if math.isfinite(total_battery_used) else 0.0

    return {
        "total_score": total_score,
        "components": {
            "delivery_value": delivery_pts,
            "ontime_sla": sla_pts,
            "energy_efficiency": efficiency_pts,
            "fleet_safety": safety_pts,
            "early_bonus": early_bonus_pts,
        },
        "ratios": {
            "delivery_value": round(delivery_ratio, 4),
            "ontime_sla": round(sla_ratio, 4),
            "energy_efficiency": round(efficiency_ratio, 4),
            "fleet_safety": round(safety_ratio, 4),
            "early_bonus": round(early_ratio, 4),
        },
        "stats": {
            "spawned_orders": len(orders),
            "total_orders": total_ord,
            "delivered_orders": delivered_count,
            "ontime_orders": ontime_count,
            "late_orders": late_count,
            "crashed_drones": crashed_drones,
            "nfz_violations": nfz_violations,
            "invalid_actions": invalid_actions,
            "useful_work": safe_work_val,
            "total_battery_used": safe_battery,
            "efficiency_raw": round(eff_raw, 2),
            "coverage_factor": round(coverage_factor, 4),
            "recon_scanned": recon_scanned,
            "recon_total": recon_total,
            "work_weight_floor": WORK_WEIGHT_FLOOR,
        },
    }


def aggregate_round_scores(scenario_scores: list[float]) -> dict[str, float]:
    """Compute Final Score = 0.70 * Avg + 0.30 * Min across evaluation scenarios."""
    if not scenario_scores:
        return {"final_score": 0.0, "avg_score": 0.0, "min_score": 0.0}
    avg_s = sum(scenario_scores) / len(scenario_scores)
    min_s = min(scenario_scores)
    final_s = 0.70 * avg_s + 0.30 * min_s
    return {
        "final_score": round(final_s, 2),
        "avg_score": round(avg_s, 2),
        "min_score": round(min_s, 2),
    }


def compute_composite_final_score(
    private_final: float,
    public_final: float,
    video_score_100: float | None = None,
    *,
    has_public: bool = True,
    video_missing_is_zero: bool = False,
) -> dict[str, float | None]:
    """Compute Final Round Composite (uncapped >1000 allowed): 60% Private + 10% Public + 30% Video.

    When has_public=False, re-weights private (60/90) and video (30/90) across the
    remaining 90% weight (or 100% private if video is omitted and video_missing_is_zero=False).
    When video_missing_is_zero=True and video_score_100 is None, treats video as 0.0.
    Non-finite video_score_100 values are treated as invalid (0.0).
    """
    priv = float(private_final) if math.isfinite(float(private_final)) else 0.0
    pub = float(public_final) if math.isfinite(float(public_final)) else 0.0

    v_clean: float | None = None
    if video_score_100 is not None:
        v_raw = float(video_score_100)
        if not math.isfinite(v_raw):
            v_clean = 0.0
        else:
            v_clean = clamp01(v_raw / 100.0) * 100.0
    elif video_missing_is_zero:
        v_clean = 0.0

    if has_public:
        code_weighted = 0.60 * priv + 0.10 * pub
        if v_clean is not None:
            video_weighted = (v_clean / 100.0) * 300.0
            composite = code_weighted + video_weighted
            return {
                "private_final": round(priv, 2),
                "public_final": round(pub, 2),
                "video_score_100": round(v_clean, 2),
                "code_weighted_750": round(code_weighted, 2),
                "video_weighted_250": round(video_weighted, 2),
                "composite_score": round(max(0.0, composite), 2),
            }
        code_normalized_1000 = code_weighted / 0.70
        return {
            "private_final": round(priv, 2),
            "public_final": round(pub, 2),
            "video_score_100": None,
            "code_weighted_750": round(code_weighted, 2),
            "video_weighted_250": None,
            "composite_score": round(max(0.0, code_normalized_1000), 2),
        }

    # has_public is False: re-weight remaining 90% (60% private + 30% video)
    code_weighted = 0.60 * priv
    if v_clean is not None:
        video_weighted = (v_clean / 100.0) * 300.0
        composite = (60.0 / 90.0) * priv + (30.0 / 90.0) * (v_clean * 10.0)
        return {
            "private_final": round(priv, 2),
            "public_final": round(pub, 2),
            "video_score_100": round(v_clean, 2),
            "code_weighted_750": round(code_weighted, 2),
            "video_weighted_250": round(video_weighted, 2),
            "composite_score": round(max(0.0, composite), 2),
        }
    return {
        "private_final": round(priv, 2),
        "public_final": round(pub, 2),
        "video_score_100": None,
        "code_weighted_750": round(code_weighted, 2),
        "video_weighted_250": None,
        "composite_score": round(max(0.0, priv), 2),
    }
