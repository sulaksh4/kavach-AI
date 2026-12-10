"""FleetAgent: assigns IDLE vehicles to reservations and steps active deliveries."""

from __future__ import annotations

from typing import List, Optional, Tuple

from geo import haversine_km, interpolate_along_segment
from models import (
    AgentLog,
    LogLevel,
    ReliefOrder,
    Vehicle,
    VehicleStatus,
    Warehouse,
    WarehouseReservation,
)


class FleetAgent:
    """Selects capable IDLE vehicles and advances EN_ROUTE vehicles per simulation tick."""

    AGENT_NAME = "FleetAgent"

    def __init__(self, vehicles: List[Vehicle]) -> None:
        self.vehicles: List[Vehicle] = list(vehicles)
        self.logs: List[AgentLog] = []

    def _log(self, message: str, level: LogLevel = LogLevel.INFO) -> AgentLog:
        entry = AgentLog(agent_name=self.AGENT_NAME, message=message, level=level)
        self.logs.append(entry)
        return entry

    def select_vehicle_for_reservation(
        self,
        reservation: WarehouseReservation,
        warehouse: Warehouse,
    ) -> Optional[Vehicle]:
        """Find the nearest IDLE vehicle with capacity >= reserved units."""
        required_capacity = sum(reservation.items_reserved.values())
        candidates: List[Tuple[Vehicle, float]] = []

        for vehicle in self.vehicles:
            if vehicle.status != VehicleStatus.IDLE:
                continue
            if vehicle.capacity < required_capacity:
                continue
            dist_km = haversine_km(vehicle.lat, vehicle.lng, warehouse.lat, warehouse.lng)
            candidates.append((vehicle, dist_km))

        if not candidates:
            self._log(
                f"No IDLE vehicle with capacity >= {required_capacity} available for "
                f"warehouse '{reservation.warehouse_id}'.",
                level=LogLevel.CRITICAL,
            )
            return None

        candidates.sort(key=lambda pair: pair[1])
        chosen, dist_km = candidates[0]
        self._log(
            f"Selected {chosen.vehicle_type.value} '{chosen.id}' ({chosen.name}, "
            f"capacity={chosen.capacity}, {dist_km:.2f} km from {warehouse.id}) "
            f"for {required_capacity} cargo units."
        )
        return chosen

    def dispatch_vehicle(
        self,
        vehicle: Vehicle,
        reservation: WarehouseReservation,
        order: ReliefOrder,
        route_waypoints: List[Tuple[float, float]],
    ) -> None:
        """Load cargo onto vehicle, attach waypoints, and transition status to EN_ROUTE."""
        vehicle.assigned_order_id = order.id
        vehicle.assigned_warehouse_id = reservation.warehouse_id
        vehicle.cargo = dict(reservation.items_reserved)
        vehicle.route_waypoints = list(route_waypoints)
        vehicle.current_waypoint_idx = 1 if len(route_waypoints) > 1 else 0
        vehicle.status = VehicleStatus.EN_ROUTE

        cargo_str = ", ".join(f"{k}={v}" for k, v in vehicle.cargo.items())
        self._log(
            f"Dispatched {vehicle.vehicle_type.value} '{vehicle.id}' from "
            f"'{reservation.warehouse_id}' -> '{order.id}' with cargo [{cargo_str}] "
            f"along {len(vehicle.route_waypoints)} waypoint(s)."
        )

    def advance_vehicles(self) -> List[Vehicle]:
        """Advance all EN_ROUTE/REROUTING vehicles by one tick along their waypoints."""
        moved: List[Vehicle] = []
        for vehicle in self.vehicles:
            if vehicle.status not in (VehicleStatus.EN_ROUTE, VehicleStatus.REROUTING):
                continue

            if vehicle.status == VehicleStatus.REROUTING:
                vehicle.status = VehicleStatus.EN_ROUTE
                self._log(
                    f"{vehicle.vehicle_type.value} '{vehicle.id}' resumed EN_ROUTE along "
                    f"updated {len(vehicle.route_waypoints)}-waypoint detour."
                )

            if not vehicle.route_waypoints or vehicle.current_waypoint_idx >= len(
                vehicle.route_waypoints
            ):
                vehicle.status = VehicleStatus.DELIVERED
                continue

            remaining_km = vehicle.speed_km_per_tick
            while remaining_km > 0.0 and vehicle.current_waypoint_idx < len(
                vehicle.route_waypoints
            ):
                wp_lat, wp_lng = vehicle.route_waypoints[vehicle.current_waypoint_idx]
                dist_to_wp = haversine_km(vehicle.lat, vehicle.lng, wp_lat, wp_lng)

                if dist_to_wp <= remaining_km:
                    vehicle.lat = wp_lat
                    vehicle.lng = wp_lng
                    remaining_km -= dist_to_wp
                    vehicle.current_waypoint_idx += 1
                else:
                    fraction = remaining_km / dist_to_wp
                    vehicle.lat, vehicle.lng = interpolate_along_segment(
                        vehicle.lat, vehicle.lng, wp_lat, wp_lng, fraction
                    )
                    remaining_km = 0.0

            moved.append(vehicle)

            if vehicle.current_waypoint_idx >= len(vehicle.route_waypoints):
                vehicle.status = VehicleStatus.DELIVERED
                self._log(
                    f"{vehicle.vehicle_type.value} '{vehicle.id}' DELIVERED cargo for "
                    f"order '{vehicle.assigned_order_id}' at ({vehicle.lat:.4f}, {vehicle.lng:.4f})."
                )

        return moved
