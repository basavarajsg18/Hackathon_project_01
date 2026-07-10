"""
Shared, in-process world state for the Supply Chain Disruption War Game.

Every CodedTool in this network imports `world_state` and reads/writes the
same module-level dictionary. Because neuro-san runs all agents in a single
server process, this gives the whole agent mesh a live, shared "bulletin
board" of ground truth -- exactly what lets a disruption injected by one
tool call (e.g. InjectDisruption) be immediately visible to every other
agent's tool calls (SupplierStatus, RouteOptimizer, WarehouseInventory,
DemandForecast) on the very next turn, without any agent-to-agent data
plumbing.

This is intentionally simple (module dict + a lock) so it's easy to read,
demo, and extend live during a hackathon. It is NOT meant to survive a
server restart or scale across multiple processes.
"""

import copy
import itertools
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

_LOCK = threading.RLock()
_ID_COUNTER = itertools.count(1)

VALID_EVENT_TYPES = ("port_strike", "supplier_offline", "demand_spike", "resolve_event")


def _baseline() -> Dict[str, Any]:
    """Returns a fresh copy of the baseline "everything is fine" scenario."""
    return {
        "suppliers": {
            "Supplier_A": {
                "display_name": "Supplier A (Vietnam - electronics sub-assemblies)",
                "region": "Vietnam",
                "base_lead_time_days": 12,
                "lead_time_days": 12,
                "unit_cost": 8.50,
                "base_capacity_units_per_week": 5000,
                "capacity_units_per_week": 5000,
                "status": "online",
            },
            "Supplier_B": {
                "display_name": "Supplier B (Mexico - final assembly parts)",
                "region": "Mexico",
                "base_lead_time_days": 6,
                "lead_time_days": 6,
                "unit_cost": 9.75,
                "base_capacity_units_per_week": 3000,
                "capacity_units_per_week": 3000,
                "status": "online",
            },
        },
        "routes": {
            "Supplier_A": {
                "mode": "Ocean Freight",
                "corridor": "Port of Long Beach",
                "base_cost_per_unit": 1.20,
                "cost_per_unit": 1.20,
                "base_transit_days": 18,
                "transit_days": 18,
                "risk_level": "low",
            },
            "Supplier_B": {
                "mode": "Land Freight",
                "corridor": "Laredo Crossing",
                "base_cost_per_unit": 0.60,
                "cost_per_unit": 0.60,
                "base_transit_days": 4,
                "transit_days": 4,
                "risk_level": "low",
            },
        },
        "warehouse": {
            "location": "Central Distribution Center (Ohio)",
            "current_inventory_units": 18000,
            "safety_stock_units": 8000,
            "capacity_units": 30000,
            "base_inbound_units_next_7_days": 4000,
            "inbound_units_next_7_days": 4000,
        },
        "retail": {
            "Retail_North": {"base_weekly_demand": 4000, "current_weekly_demand": 4000},
            "Retail_South": {"base_weekly_demand": 3500, "current_weekly_demand": 3500},
            "Retail_West": {"base_weekly_demand": 5000, "current_weekly_demand": 5000},
        },
        "active_disruptions": [],
        "event_log": [
            {"timestamp": _now(), "message": "Simulation initialized. All nodes nominal."}
        ],
    }


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


_STATE: Dict[str, Any] = _baseline()


def reset_state() -> Dict[str, Any]:
    """Resets the whole world back to the nominal baseline scenario."""
    global _STATE
    with _LOCK:
        _STATE = _baseline()
        return get_full_state()


def get_full_state() -> Dict[str, Any]:
    """Returns a deep copy of the entire current world state."""
    with _LOCK:
        return copy.deepcopy(_STATE)


def get_supplier(supplier_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        supplier = _STATE["suppliers"].get(supplier_id)
        return copy.deepcopy(supplier) if supplier else None


def get_route(supplier_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        route = _STATE["routes"].get(supplier_id)
        return copy.deepcopy(route) if route else None


def get_warehouse() -> Dict[str, Any]:
    with _LOCK:
        return copy.deepcopy(_STATE["warehouse"])


def get_retail(retail_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        retail = _STATE["retail"].get(retail_id)
        return copy.deepcopy(retail) if retail else None


def get_all_retail() -> Dict[str, Any]:
    with _LOCK:
        return copy.deepcopy(_STATE["retail"])


def list_active_disruptions() -> List[Dict[str, Any]]:
    with _LOCK:
        return copy.deepcopy(_STATE["active_disruptions"])


def _log(message: str) -> None:
    _STATE["event_log"].append({"timestamp": _now(), "message": message})
    # Keep the log from growing unbounded in a long demo session.
    _STATE["event_log"] = _STATE["event_log"][-200:]


def inject_disruption(
    event_type: str,
    target: str,
    severity: str = "moderate",
    multiplier: Optional[float] = None,
    notes: str = "",
) -> Dict[str, Any]:
    """
    Applies a live disruption event to the shared world state.

    :param event_type: one of "port_strike", "supplier_offline", "demand_spike"
    :param target: a supplier_id (Supplier_A/Supplier_B) for port_strike and
        supplier_offline, or a retail_id (Retail_North/Retail_South/Retail_West)
        for demand_spike
    :param severity: "minor", "moderate", or "severe" -- scales the impact
    :param multiplier: optional explicit multiplier override, mainly used for
        demand_spike (e.g. 2.0 = demand doubles)
    :param notes: free-text color for the scenario, surfaced back to agents
    :return: dict describing what changed, or an "error" key on failure
    """
    if event_type not in VALID_EVENT_TYPES:
        return {"error": f"Unknown event_type '{event_type}'. Valid types: {VALID_EVENT_TYPES}"}

    severity_scale = {"minor": 1, "moderate": 2, "severe": 3}.get(severity, 2)

    with _LOCK:
        disruption_id = f"DISR-{next(_ID_COUNTER):03d}"
        record = {
            "id": disruption_id,
            "event_type": event_type,
            "target": target,
            "severity": severity,
            "notes": notes,
            "injected_at": _now(),
        }

        if event_type == "port_strike":
            route = _STATE["routes"].get(target)
            if route is None:
                return {"error": f"No shipping route found for supplier '{target}'."}
            route["transit_days"] = route["base_transit_days"] * (1 + severity_scale)
            route["cost_per_unit"] = round(route["base_cost_per_unit"] * (1 + 0.4 * severity_scale), 2)
            route["risk_level"] = "high" if severity_scale >= 2 else "elevated"
            msg = (
                f"PORT STRIKE at {route['corridor']} ({route['mode']}, {target}): "
                f"transit time now {route['transit_days']}d, cost now "
                f"${route['cost_per_unit']}/unit, risk={route['risk_level']}."
            )

        elif event_type == "supplier_offline":
            supplier = _STATE["suppliers"].get(target)
            if supplier is None:
                return {"error": f"No supplier found with id '{target}'."}
            supplier["status"] = "offline"
            supplier["capacity_units_per_week"] = 0
            supplier["lead_time_days"] = None
            msg = f"SUPPLIER OFFLINE: {supplier['display_name']} ({target}) has gone dark. 0 capacity."

        elif event_type == "demand_spike":
            retail = _STATE["retail"].get(target)
            if retail is None:
                return {"error": f"No retail demand point found with id '{target}'."}
            spike_multiplier = multiplier if multiplier else (1.0 + 0.5 * severity_scale)
            retail["current_weekly_demand"] = int(round(retail["base_weekly_demand"] * spike_multiplier))
            msg = (
                f"DEMAND SPIKE at {target}: weekly demand jumped from "
                f"{retail['base_weekly_demand']} to {retail['current_weekly_demand']} units "
                f"({spike_multiplier}x baseline)."
            )

        elif event_type == "resolve_event":
            return resolve_disruption(target)

        else:  # pragma: no cover - guarded above
            return {"error": f"Unhandled event_type '{event_type}'."}

        record["description"] = msg
        _STATE["active_disruptions"].append(record)
        _log(msg)
        return {"disruption": record, "message": msg}


def resolve_disruption(disruption_id: str) -> Dict[str, Any]:
    """
    Resolves (reverts) a previously injected disruption by id, or "all" to
    clear every active disruption and restore full baseline.
    """
    with _LOCK:
        if disruption_id == "all":
            cleared = _STATE["active_disruptions"]
            baseline = _baseline()
            _STATE["suppliers"] = baseline["suppliers"]
            _STATE["routes"] = baseline["routes"]
            _STATE["retail"] = baseline["retail"]
            _STATE["active_disruptions"] = []
            _log("All active disruptions resolved. Network restored to baseline.")
            return {"resolved": [d["id"] for d in cleared], "message": "All disruptions resolved."}

        match = next((d for d in _STATE["active_disruptions"] if d["id"] == disruption_id), None)
        if match is None:
            return {"error": f"No active disruption found with id '{disruption_id}'."}

        event_type, target = match["event_type"], match["target"]
        if event_type == "port_strike":
            route = _STATE["routes"][target]
            route["transit_days"] = route["base_transit_days"]
            route["cost_per_unit"] = route["base_cost_per_unit"]
            route["risk_level"] = "low"
        elif event_type == "supplier_offline":
            supplier = _STATE["suppliers"][target]
            supplier["status"] = "online"
            supplier["capacity_units_per_week"] = supplier["base_capacity_units_per_week"]
            supplier["lead_time_days"] = supplier["base_lead_time_days"]
        elif event_type == "demand_spike":
            retail = _STATE["retail"][target]
            retail["current_weekly_demand"] = retail["base_weekly_demand"]

        _STATE["active_disruptions"] = [
            d for d in _STATE["active_disruptions"] if d["id"] != disruption_id
        ]
        msg = f"Resolved {disruption_id} ({event_type} on {target}). That factor is back to baseline."
        _log(msg)
        return {"resolved": [disruption_id], "message": msg}
