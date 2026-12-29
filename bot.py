"""Starter baseline controller for Decode the Storm participants."""

from __future__ import annotations

from skyfleet.helpers import (
    DELIVERY_RADIUS,
    DRONE_SPECS,
    HUB_DOCK_RADIUS,
    distance,
    nearest_hub,
)

PRIORITY_RANK = {"CRITICAL": 3, "URGENT": 2, "STANDARD": 1}


class SkyFleetController:
    """Naive greedy single-order baseline with a simple balanced fleet draft."""

    def __init__(self, config: dict) -> None:
        self.hubs = {h["id"]: h for h in config["hubs"]}

    def select_fleet(self, config: dict) -> list[dict] | None:
        """Draft a balanced mix of SCOUT, RUNNER, and HEAVY within budget."""
        budget = int(config["fleet_budget"])
        max_size = int(config["max_fleet_size"])
        hub_ids = [h["id"] for h in config["hubs"]]
        pattern = ["RUNNER", "SCOUT", "HEAVY"]

        draft: list[dict] = []
        spent = 0
        idx = 0
        while len(draft) < max_size:
            dclass = pattern[idx % len(pattern)]
            cost = int(DRONE_SPECS[dclass]["cost"])
            if spent + cost <= budget:
                draft.append({"drone_class": dclass, "home_hub": hub_ids[idx % len(hub_ids)]})
                spent += cost
                idx += 1
            elif spent + int(DRONE_SPECS["SCOUT"]["cost"]) <= budget:
                draft.append({"drone_class": "SCOUT", "home_hub": hub_ids[idx % len(hub_ids)]})
                spent += int(DRONE_SPECS["SCOUT"]["cost"])
                idx += 1
            else:
                break
        return draft if draft else None

    def decide(self, state: dict) -> list[dict]:
        actions: list[dict] = []
        orders = {o["id"]: o for o in state["orders"]}
        available = [o for o in state["orders"] if o["status"] == "AVAILABLE"]
        claimed: set[str] = set()

        for drone in state["drones"]:
            if drone["crashed"]:
                continue
            did = drone["id"]
            dx, dy = drone["x"], drone["y"]
            here = nearest_hub(dx, dy, state["hubs"])
            at_hub = distance(dx, dy, here["x"], here["y"]) <= HUB_DOCK_RADIUS

            # 1. Deliver loaded cargo before accepting new orders
            if drone["cargo"]:
                target = orders.get(drone["cargo"][0])
                if target:
                    if distance(dx, dy, target["x"], target["y"]) <= DELIVERY_RADIUS:
                        actions.append({"type": "DELIVER", "drone_id": did, "order_id": target["id"], "debug_label": "deliver"})
                    else:
                        actions.append({"type": "MOVE", "drone_id": did, "x": target["x"], "y": target["y"], "debug_label": "to_drop"})
                    continue

            # 2. Naive fixed battery threshold: return and charge below 40
            if drone["battery"] < 40.0:
                if at_hub:
                    actions.append({"type": "CHARGE", "drone_id": did, "hub_id": here["id"], "debug_label": "charge"})
                else:
                    actions.append({"type": "MOVE", "drone_id": did, "x": here["x"], "y": here["y"], "debug_label": "rtb_charge"})
                continue

            # 3. Load the highest-priority order waiting at the current hub
            if at_hub:
                local = [
                    o for o in available
                    if o["hub_id"] == here["id"]
                    and o["id"] not in claimed
                    and o["weight"] <= drone["max_payload"]
                ]
                if local:
                    best = max(local, key=lambda o: (PRIORITY_RANK.get(o["priority"], 1), o["base_reward"], -o["deadline_tick"]))
                    claimed.add(best["id"])
                    actions.append({"type": "LOAD", "drone_id": did, "hub_id": here["id"], "order_ids": [best["id"]], "debug_label": f"load_{best['priority'][:4]}"})
                    continue

            # 4. Fly to a hub that has available orders that fit this drone class
            candidates = [o for o in available if o["id"] not in claimed and o["weight"] <= drone["max_payload"]]
            if candidates:
                best = max(
                    candidates,
                    key=lambda o: (
                        PRIORITY_RANK.get(o["priority"], 1),
                        o["base_reward"],
                        -distance(dx, dy, self.hubs[o["hub_id"]]["x"], self.hubs[o["hub_id"]]["y"]),
                    ),
                )
                hub = self.hubs[best["hub_id"]]
                claimed.add(best["id"])
                actions.append({"type": "MOVE", "drone_id": did, "x": hub["x"], "y": hub["y"], "debug_label": f"seek_{hub['id']}"})
            elif at_hub and drone["battery"] < drone["max_battery"]:
                actions.append({"type": "CHARGE", "drone_id": did, "hub_id": here["id"], "debug_label": "top_up"})
            elif not at_hub:
                actions.append({"type": "MOVE", "drone_id": did, "x": here["x"], "y": here["y"], "debug_label": "idle_rtb"})
            else:
                actions.append({"type": "IDLE", "drone_id": did, "debug_label": "idle"})

        return actions
