"""
Coded tool that lets the Warehouse agent check its current inventory
position against live retail demand, flagging stockout or overstock risk.
"""

import logging
from typing import Any, Dict, Union

from neuro_san.interfaces.coded_tool import CodedTool

from coded_tools.supply_chain_war_game import world_state

logger = logging.getLogger(__name__)


class WarehouseInventoryChecker(CodedTool):
    """
    CodedTool reporting the warehouse's current inventory position, days of
    supply remaining given current total retail demand, and whether that
    trips a stockout or overstock warning.
    """

    def invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        """
        :param args: unused
        :param sly_data: unused
        :return: dict with warehouse numbers plus computed days_of_supply and risk flags
        """
        warehouse = world_state.get_warehouse()
        retail = world_state.get_all_retail()

        total_weekly_demand = sum(r["current_weekly_demand"] for r in retail.values())
        daily_demand = total_weekly_demand / 7.0 if total_weekly_demand else 0.0
        days_of_supply = (
            round(warehouse["current_inventory_units"] / daily_demand, 1) if daily_demand else None
        )

        stockout_risk = days_of_supply is not None and days_of_supply < 10
        overstock_risk = warehouse["current_inventory_units"] > 0.9 * warehouse["capacity_units"]

        logger.debug(
            "Warehouse check: inventory=%s, weekly_demand=%s, days_of_supply=%s",
            warehouse["current_inventory_units"],
            total_weekly_demand,
            days_of_supply,
        )

        return {
            "warehouse": warehouse,
            "total_weekly_demand_across_retail": total_weekly_demand,
            "days_of_supply": days_of_supply,
            "stockout_risk": stockout_risk,
            "overstock_risk": overstock_risk,
        }

    async def async_invoke(self, args: Dict[str, Any], sly_data: Dict[str, Any]) -> Union[Dict[str, Any], str]:
        return self.invoke(args, sly_data)
