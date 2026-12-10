"""InventoryAgent: locates nearest warehouses, reserves stock, and splits oversized orders."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

from agents.monitor_agent import MonitorAgent
from geo import haversine_km
from models import (
    AgentLog,
    LogLevel,
    OrderStatus,
    ReliefOrder,
    SupplyType,
    Warehouse,
    WarehouseReservation,
)


class InventoryAgent:
    """Manages warehouse stock discovery, reservation, and multi-warehouse order splitting."""

    AGENT_NAME = "InventoryAgent"

    def __init__(
        self,
        warehouses: List[Warehouse],
        monitor_agent: Optional[MonitorAgent] = None,
    ) -> None:
        self.warehouses: List[Warehouse] = list(warehouses)
        self.monitor_agent = monitor_agent
        self.logs: List[AgentLog] = []

    def _log(self, message: str, level: LogLevel = LogLevel.INFO) -> AgentLog:
        entry = AgentLog(agent_name=self.AGENT_NAME, message=message, level=level)
        self.logs.append(entry)
        return entry

    def get_network_stock(self) -> Dict[str, int]:
        """Aggregate available stock across all managed warehouses."""
        totals: Dict[str, int] = {item.value: 0 for item in SupplyType}
        for warehouse in self.warehouses:
            for item, qty in warehouse.stock.items():
                totals[item] = totals.get(item, 0) + qty
        return totals

    def find_nearest_warehouses(
        self,
        lat: float,
        lng: float,
        item: Optional[str] = None,
    ) -> List[Tuple[Warehouse, float]]:
        """Return warehouses with available stock sorted by Haversine distance (km)."""
        candidates: List[Tuple[Warehouse, float]] = []
        for warehouse in self.warehouses:
            has_stock = (
                warehouse.available(item) > 0 if item is not None else warehouse.total_units() > 0
            )
            if has_stock:
                dist_km = haversine_km(lat, lng, warehouse.lat, warehouse.lng)
                candidates.append((warehouse, dist_km))
        candidates.sort(key=lambda pair: pair[1])
        return candidates

    def reserve_order(self, order: ReliefOrder) -> List[WarehouseReservation]:
        """Reserve requested supplies for an SOS order, splitting across hubs when needed."""
        if not order.items_needed:
            order.status = OrderStatus.ALLOCATED
            self._log(f"Order '{order.id}' has no items requested; marked allocated.")
            return []

        needed_str = ", ".join(f"{k}={v}" for k, v in order.items_needed.items())
        self._log(
            f"Processing SOS order '{order.id}' (priority={order.priority.value}) "
            f"at ({order.lat:.4f}, {order.lng:.4f}) requesting: {needed_str}."
        )

        if self.monitor_agent is not None:
            self.monitor_agent.check_coordinate(
                order.lat, order.lng, label=f"SOS order '{order.id}'"
            )

        remaining: Dict[str, int] = dict(order.items_needed)
        reservations: List[WarehouseReservation] = []
        ranked_hubs = self.find_nearest_warehouses(order.lat, order.lng)

        if not ranked_hubs:
            order.status = OrderStatus.UNFULFILLED
            self._log(
                f"No warehouses with available stock for order '{order.id}'.",
                level=LogLevel.CRITICAL,
            )
            return reservations

        for warehouse, dist_km in ranked_hubs:
            if all(qty == 0 for qty in remaining.values()):
                break

            reserved_from_hub: Dict[str, int] = {}
            for item, qty_needed in list(remaining.items()):
                if qty_needed <= 0:
                    continue
                available = warehouse.available(item)
                if available <= 0:
                    continue
                take = min(qty_needed, available)
                warehouse.stock[item] -= take
                remaining[item] -= take
                reserved_from_hub[item] = take

            if not reserved_from_hub:
                continue

            corridor_hazards: List[str] = []
            if self.monitor_agent is not None:
                hits = self.monitor_agent.check_segment(
                    warehouse.lat,
                    warehouse.lng,
                    order.lat,
                    order.lng,
                    label=f"{warehouse.id}->{order.id}",
                )
                corridor_hazards = [h.id for h in hits]

            reservations.append(
                WarehouseReservation(
                    warehouse_id=warehouse.id,
                    warehouse_name=warehouse.name,
                    distance_km=round(dist_km, 2),
                    items_reserved=reserved_from_hub,
                    corridor_hazards=corridor_hazards,
                )
            )

            reserved_str = ", ".join(f"{k}={v}" for k, v in reserved_from_hub.items())
            self._log(
                f"Reserved from '{warehouse.name}' ({warehouse.id}, {dist_km:.2f} km away): "
                f"{reserved_str}."
            )

            unmet = {k: v for k, v in remaining.items() if v > 0}
            if unmet:
                unmet_str = ", ".join(f"{k}={v}" for k, v in unmet.items())
                self._log(
                    f"Hub '{warehouse.id}' lacked full stock for order '{order.id}'. "
                    f"Splitting remaining items ({unmet_str}) to next nearest warehouse(s).",
                    level=LogLevel.WARNING,
                )

        unfulfilled = {k: v for k, v in remaining.items() if v > 0}
        if not unfulfilled:
            order.status = OrderStatus.ALLOCATED
            self._log(
                f"Order '{order.id}' fully ALLOCATED across {len(reservations)} warehouse(s)."
            )
        elif reservations:
            order.status = OrderStatus.PARTIALLY_ALLOCATED
            shortfall_str = ", ".join(f"{k}={v}" for k, v in unfulfilled.items())
            self._log(
                f"Order '{order.id}' PARTIALLY_ALLOCATED across {len(reservations)} warehouse(s). "
                f"Network shortfall: {shortfall_str}.",
                level=LogLevel.WARNING,
            )
        else:
            order.status = OrderStatus.UNFULFILLED
            self._log(
                f"Order '{order.id}' UNFULFILLED: no matching stock across {len(ranked_hubs)} hub(s).",
                level=LogLevel.CRITICAL,
            )

        return reservations
