"""SupervisorAgent: orchestrates all 5 swarm agents and performs live mid-route rerouting."""

from __future__ import annotations

from typing import Dict, List, Set, Tuple

from agents.fleet_agent import FleetAgent
from agents.inventory_agent import InventoryAgent
from agents.monitor_agent import MonitorAgent
from agents.routing_agent import RoutingAgent
from geo import haversine_km
from models import (
    AgentLog,
    LogLevel,
    ReliefOrder,
    Vehicle,
    VehicleStatus,
    Warehouse,
)


class SupervisorAgent:
    """Coordinates Monitor, Inventory, Routing, and Fleet agents across the swarm."""

    AGENT_NAME = "SupervisorAgent"

    def __init__(
        self,
        monitor_agent: MonitorAgent,
        inventory_agent: InventoryAgent,
        routing_agent: RoutingAgent,
        fleet_agent: FleetAgent,
    ) -> None:
        self.monitor_agent = monitor_agent
        self.inventory_agent = inventory_agent
        self.routing_agent = routing_agent
        self.fleet_agent = fleet_agent
        self.logs: List[AgentLog] = []
        self._warehouse_map: Dict[str, Warehouse] = {
            w.id: w for w in self.inventory_agent.warehouses
        }
        self._escaping_hazards: Dict[str, Set[str]] = {}

    def _log(self, message: str, level: LogLevel = LogLevel.INFO) -> AgentLog:
        entry = AgentLog(agent_name=self.AGENT_NAME, message=message, level=level)
        self.logs.append(entry)
        return entry

    def handle_order(self, order: ReliefOrder) -> List[Vehicle]:
        """Execute end-to-end order pipeline: inventory split -> routing -> fleet dispatch."""
        self._log(
            f"Orchestrating SOS order '{order.id}' (priority={order.priority.value}) "
            f"at ({order.lat:.4f}, {order.lng:.4f})."
        )

        reservations = self.inventory_agent.reserve_order(order)
        if not reservations:
            self._log(
                f"Order '{order.id}' produced no warehouse reservations; no vehicles dispatched.",
                level=LogLevel.CRITICAL,
            )
            return []

        dispatched: List[Vehicle] = []
        for reservation in reservations:
            warehouse = self._warehouse_map.get(reservation.warehouse_id)
            if warehouse is None:
                self._log(
                    f"Warehouse '{reservation.warehouse_id}' not found in registry.",
                    level=LogLevel.ERROR,
                )
                continue

            vehicle = self.fleet_agent.select_vehicle_for_reservation(reservation, warehouse)
            if vehicle is None:
                self._log(
                    f"Unable to dispatch reservation from '{warehouse.id}' for '{order.id}': "
                    f"no capable IDLE vehicle.",
                    level=LogLevel.CRITICAL,
                )
                continue

            waypoints: List[Tuple[float, float]] = []
            dist_to_wh = haversine_km(vehicle.lat, vehicle.lng, warehouse.lat, warehouse.lng)
            if dist_to_wh > 0.05:
                pickup_leg = self.routing_agent.compute_route(
                    vehicle.lat,
                    vehicle.lng,
                    warehouse.lat,
                    warehouse.lng,
                    vehicle_type=vehicle.vehicle_type,
                    label=f"{vehicle.id}->{warehouse.id}",
                )
                waypoints.extend(pickup_leg[:-1])

            delivery_leg = self.routing_agent.compute_route(
                warehouse.lat,
                warehouse.lng,
                order.lat,
                order.lng,
                vehicle_type=vehicle.vehicle_type,
                label=f"{warehouse.id}->{order.id}",
            )
            waypoints.extend(delivery_leg)

            self.fleet_agent.dispatch_vehicle(vehicle, reservation, order, waypoints)
            dispatched.append(vehicle)

        self._log(
            f"Order '{order.id}' orchestration complete: status={order.status.value}, "
            f"{len(dispatched)}/{len(reservations)} vehicle(s) dispatched."
        )
        return dispatched

    def monitor_and_reroute_active_vehicles(self) -> List[str]:
        """Inspect EN_ROUTE vehicles against active hazards and reroute any blocked paths."""
        rerouted_ids: List[str] = []

        for vehicle in self.fleet_agent.vehicles:
            if vehicle.status != VehicleStatus.EN_ROUTE:
                continue
            if not vehicle.route_waypoints or vehicle.current_waypoint_idx >= len(
                vehicle.route_waypoints
            ):
                continue

            remaining_path: List[Tuple[float, float]] = [
                (vehicle.lat, vehicle.lng)
            ] + vehicle.route_waypoints[vehicle.current_waypoint_idx :]

            # Clear any tracked escaping hazards that the vehicle has now exited.
            escaping = self._escaping_hazards.get(vehicle.id, set())
            active_by_id = {h.id: h for h in self.monitor_agent.get_active_hazards()}
            still_inside = {
                hid
                for hid in escaping
                if hid in active_by_id
                and self.monitor_agent.point_intersects_hazard(
                    vehicle.lat, vehicle.lng, active_by_id[hid]
                )
            }
            if still_inside:
                self._escaping_hazards[vehicle.id] = still_inside
            else:
                self._escaping_hazards.pop(vehicle.id, None)

            blocking_ids: List[str] = []
            for idx in range(len(remaining_path) - 1):
                hits = self.routing_agent.find_segment_blockers(
                    remaining_path[idx],
                    remaining_path[idx + 1],
                    vehicle.vehicle_type,
                )
                for h in hits:
                    if idx == 0 and h.id in still_inside:
                        continue
                    if h.id not in blocking_ids:
                        blocking_ids.append(h.id)

            if not blocking_ids:
                continue

            vehicle.status = VehicleStatus.REROUTING
            target_lat, target_lng = vehicle.route_waypoints[-1]
            self._log(
                f"HAZARD INTERSECTION DETECTED for {vehicle.vehicle_type.value} '{vehicle.id}' "
                f"at GPS ({vehicle.lat:.4f}, {vehicle.lng:.4f})! Blocking hazard(s): "
                f"{', '.join(blocking_ids)}. Triggering autonomous REROUTING to "
                f"({target_lat:.4f}, {target_lng:.4f}).",
                level=LogLevel.CRITICAL,
            )

            new_waypoints = self.routing_agent.compute_route(
                vehicle.lat,
                vehicle.lng,
                target_lat,
                target_lng,
                vehicle_type=vehicle.vehicle_type,
                label=f"reroute-{vehicle.id}",
            )
            vehicle.route_waypoints = new_waypoints
            vehicle.current_waypoint_idx = 1 if len(new_waypoints) > 1 else 0
            for hid in blocking_ids:
                h_obj = active_by_id.get(hid)
                if h_obj and self.monitor_agent.point_intersects_hazard(
                    vehicle.lat, vehicle.lng, h_obj
                ):
                    self._escaping_hazards.setdefault(vehicle.id, set()).add(hid)
            rerouted_ids.append(vehicle.id)

            self._log(
                f"Autonomous reroute complete for '{vehicle.id}': updated path has "
                f"{len(new_waypoints)} waypoint(s) avoiding [{', '.join(blocking_ids)}].",
                level=LogLevel.WARNING,
            )

        return rerouted_ids
