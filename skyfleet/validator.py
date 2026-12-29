"""Strict action and fleet-draft schema validation for Decode the Storm."""

from __future__ import annotations

import copy
import math
import numbers
from types import MappingProxyType
from typing import Any

from .helpers import DRONE_SPECS

# Private immutable snapshot of DRONE_SPECS captured at import time for defense in depth.
_DRONE_SPECS_SNAPSHOT: MappingProxyType[str, MappingProxyType[str, float]] = MappingProxyType(
    {k: MappingProxyType(copy.deepcopy(dict(v))) for k, v in DRONE_SPECS.items()}
)

MAP_SIZE = 1000.0
MAX_DEBUG_LABEL_LEN = 32
VALID_ACTION_TYPES = frozenset({"MOVE", "LOAD", "UNLOAD", "DELIVER", "CHARGE", "IDLE"})


def _is_finite_number(val: Any) -> bool:
    if isinstance(val, bool):
        return False
    if not isinstance(val, numbers.Real):
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError, OverflowError):
        return False


def sanitize_debug_label(raw: Any) -> str | None:
    if raw is None:
        return None
    if type(raw) is str:
        cleaned = raw.strip()
    elif type(raw) in (int, float):
        cleaned = str(raw).strip()
    else:
        return None
    if not cleaned:
        return None
    return cleaned[:MAX_DEBUG_LABEL_LEN]


def validate_fleet_draft(
    draft: Any,
    fleet_budget: int,
    max_fleet_size: int,
    known_hub_ids: set[str],
) -> tuple[list[dict[str, str]], list[str]]:
    """Validate optional tick-0 fleet draft returned by SkyFleetController.select_fleet(config).

    Returns (normalized_draft, error_messages).
    """
    if type(draft) is not list and type(draft) is not tuple:
        return [], ["select_fleet() must return a list of {'drone_class', 'home_hub'} dicts or None."]

    if len(draft) == 0:
        return [], ["Fleet draft cannot be empty (must include at least 1 drone)."]

    errors: list[str] = []
    if len(draft) > max_fleet_size:
        errors.append(
            f"Fleet draft size {len(draft)} exceeds max_fleet_size ({max_fleet_size})."
        )

    normalized: list[dict[str, str]] = []
    total_cost = 0

    for idx, item in enumerate(draft):
        if type(item) is not dict:
            errors.append(f"Draft[{idx}] must be a dict with 'drone_class' and 'home_hub'.")
            continue

        d_class = item.get("drone_class")
        home_hub = item.get("home_hub")

        item_ok = True
        if type(d_class) is not str or d_class not in _DRONE_SPECS_SNAPSHOT:
            errors.append(
                f"Draft[{idx}] has unknown drone_class '{d_class}' (valid: {sorted(_DRONE_SPECS_SNAPSHOT.keys())})."
            )
            item_ok = False

        if type(home_hub) is not str or home_hub not in known_hub_ids:
            errors.append(
                f"Draft[{idx}] references unknown home_hub '{home_hub}' (valid: {sorted(known_hub_ids)})."
            )
            item_ok = False

        if item_ok:
            total_cost += int(_DRONE_SPECS_SNAPSHOT[d_class]["cost"])
            normalized.append({"drone_class": d_class, "home_hub": home_hub})

    if total_cost > fleet_budget:
        errors.append(
            f"Fleet draft total cost {total_cost} exceeds fleet_budget ({fleet_budget})."
        )

    if errors:
        return [], errors
    return normalized, []


def validate_tick_actions(
    raw_actions: Any,
    known_drone_ids: set[str],
    known_hub_ids: set[str],
    visible_order_ids: set[str],
) -> tuple[list[dict[str, Any]], list[str]]:
    """Validate actions returned by SkyFleetController.decide(state).

    Returns (valid_actions, error_messages). Invalid actions are dropped and
    counted toward the invalid_actions penalty. At most one action per drone
    is accepted per tick.
    """
    if type(raw_actions) is not list and type(raw_actions) is not tuple:
        return [], ["decide() must return a list of action dicts."]

    valid: list[dict[str, Any]] = []
    errors: list[str] = []
    seen_drones: set[str] = set()

    for idx, item in enumerate(raw_actions):
        if type(item) is not dict:
            errors.append(f"Action[{idx}] is not a dict.")
            continue

        action_type = item.get("type")
        if type(action_type) is not str or action_type not in VALID_ACTION_TYPES:
            errors.append(f"Action[{idx}] has invalid type '{action_type}'.")
            continue

        drone_id = item.get("drone_id")
        if type(drone_id) is not str or drone_id not in known_drone_ids:
            errors.append(f"Action[{idx}] references unknown drone_id '{drone_id}'.")
            continue

        if drone_id in seen_drones:
            errors.append(
                f"Action[{idx}] duplicate command for drone '{drone_id}' in same tick."
            )
            continue

        debug_label = sanitize_debug_label(item.get("debug_label"))

        if action_type == "MOVE":
            x = item.get("x")
            y = item.get("y")
            if not _is_finite_number(x) or not _is_finite_number(y):
                errors.append(
                    f"Action[{idx}] MOVE for '{drone_id}' has non-finite coordinates."
                )
                continue
            fx = float(x)
            fy = float(y)
            if fx < 0.0 or fx > MAP_SIZE or fy < 0.0 or fy > MAP_SIZE:
                errors.append(
                    f"Action[{idx}] MOVE for '{drone_id}' out of [0, {MAP_SIZE}] bounds."
                )
                continue
            seen_drones.add(drone_id)
            valid.append(
                {
                    "type": "MOVE",
                    "drone_id": drone_id,
                    "x": fx,
                    "y": fy,
                    "debug_label": debug_label,
                }
            )

        elif action_type in ("LOAD", "UNLOAD"):
            hub_id = item.get("hub_id")
            order_ids = item.get("order_ids")
            if type(hub_id) is not str or hub_id not in known_hub_ids:
                errors.append(
                    f"Action[{idx}] {action_type} for '{drone_id}' has unknown hub_id '{hub_id}'."
                )
                continue
            if (type(order_ids) is not list and type(order_ids) is not tuple) or len(order_ids) == 0:
                errors.append(
                    f"Action[{idx}] {action_type} for '{drone_id}' requires non-empty order_ids list."
                )
                continue
            deduped_orders: list[str] = []
            order_err = False
            for oid in order_ids:
                if type(oid) is not str or oid not in visible_order_ids:
                    errors.append(
                        f"Action[{idx}] {action_type} for '{drone_id}' references unknown order '{oid}'."
                    )
                    order_err = True
                    break
                if oid not in deduped_orders:
                    deduped_orders.append(oid)
            if order_err:
                continue
            seen_drones.add(drone_id)
            valid.append(
                {
                    "type": action_type,
                    "drone_id": drone_id,
                    "hub_id": hub_id,
                    "order_ids": deduped_orders,
                    "debug_label": debug_label,
                }
            )

        elif action_type == "DELIVER":
            order_id = item.get("order_id")
            if type(order_id) is not str or order_id not in visible_order_ids:
                errors.append(
                    f"Action[{idx}] DELIVER for '{drone_id}' references unknown order '{order_id}'."
                )
                continue
            seen_drones.add(drone_id)
            valid.append(
                {
                    "type": "DELIVER",
                    "drone_id": drone_id,
                    "order_id": order_id,
                    "debug_label": debug_label,
                }
            )

        elif action_type == "CHARGE":
            hub_id = item.get("hub_id")
            if type(hub_id) is not str or hub_id not in known_hub_ids:
                errors.append(
                    f"Action[{idx}] CHARGE for '{drone_id}' has unknown hub_id '{hub_id}'."
                )
                continue
            seen_drones.add(drone_id)
            valid.append(
                {
                    "type": "CHARGE",
                    "drone_id": drone_id,
                    "hub_id": hub_id,
                    "debug_label": debug_label,
                }
            )

        elif action_type == "IDLE":
            seen_drones.add(drone_id)
            valid.append(
                {
                    "type": "IDLE",
                    "drone_id": drone_id,
                    "debug_label": debug_label,
                }
            )

    return valid, errors
