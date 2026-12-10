"""Stage 2 simulation engine and 20-tick Bengaluru emergency swarm CLI demo."""

from __future__ import annotations

import copy
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.fleet_agent import FleetAgent
from agents.inventory_agent import InventoryAgent
from agents.monitor_agent import MonitorAgent
from agents.routing_agent import RoutingAgent
from agents.supervisor_agent import SupervisorAgent
from geo import haversine_km, interpolate_along_segment
from models import (
    AgentLog,
    HazardZone,
    OrderPriority,
    ReliefOrder,
    SupplyType,
    Vehicle,
    VehicleStatus,
    VehicleType,
    Warehouse,
)


def default_bengaluru_warehouses() -> List[Warehouse]:
    """Seed 3 relief warehouses across Bengaluru."""
    return [
        Warehouse(
            id="WH-BLR-CENTRAL",
            name="Koramangala Relief Depot",
            lat=12.9352,
            lng=77.6245,
            stock={
                SupplyType.WATER.value: 150,
                SupplyType.FOOD.value: 100,
                SupplyType.MEDICAL_KITS.value: 30,
            },
        ),
        Warehouse(
            id="WH-BLR-EAST",
            name="Whitefield Logistics Center",
            lat=12.9698,
            lng=77.7500,
            stock={
                SupplyType.WATER.value: 250,
                SupplyType.FOOD.value: 200,
                SupplyType.MEDICAL_KITS.value: 60,
            },
        ),
        Warehouse(
            id="WH-BLR-NORTH",
            name="Hebbal Emergency Hub",
            lat=13.0358,
            lng=77.5970,
            stock={
                SupplyType.WATER.value: 200,
                SupplyType.FOOD.value: 150,
                SupplyType.MEDICAL_KITS.value: 50,
            },
        ),
    ]


def default_bengaluru_vehicles() -> List[Vehicle]:
    """Seed autonomous Trucks and Drones positioned at Bengaluru hubs."""
    return [
        Vehicle(
            id="TRK-BLR-01",
            name="Koramangala Heavy Truck",
            vehicle_type=VehicleType.TRUCK,
            lat=12.9352,
            lng=77.6245,
            speed_km_per_tick=0.45,
            capacity=350,
        ),
        Vehicle(
            id="TRK-BLR-02",
            name="Whitefield Heavy Truck",
            vehicle_type=VehicleType.TRUCK,
            lat=12.9698,
            lng=77.7500,
            speed_km_per_tick=1.15,
            capacity=550,
        ),
        Vehicle(
            id="DRN-BLR-01",
            name="Hebbal Rapid Drone",
            vehicle_type=VehicleType.DRONE,
            lat=13.0358,
            lng=77.5970,
            speed_km_per_tick=1.60,
            capacity=80,
        ),
    ]


def default_bengaluru_hazards() -> List[HazardZone]:
    """Seed initial Bengaluru hazard zones."""
    return [
        HazardZone(
            id="HZ-BLR-FLOOD-01",
            type="flood",
            lat=12.9380,
            lng=77.6780,
            radius_km=2.5,
            severity="high",
            description="Bellandur-Marathahalli Outer Ring Road waterlogging",
        ),
        HazardZone(
            id="HZ-BLR-LOW-02",
            type="flood",
            lat=12.9800,
            lng=77.6180,
            radius_km=1.2,
            severity="low",
            description="Minor waterlogging along Hebbal-MG Road flyover stretch",
        ),
    ]


class SwarmSimulation:
    """Tick-based simulation engine coordinating all 5 autonomous logistics agents."""

    def __init__(
        self,
        warehouses: Optional[List[Warehouse]] = None,
        vehicles: Optional[List[Vehicle]] = None,
        hazards: Optional[List[HazardZone]] = None,
    ) -> None:
        self._seed_warehouses = copy.deepcopy(
            warehouses if warehouses is not None else default_bengaluru_warehouses()
        )
        self._seed_vehicles = copy.deepcopy(
            vehicles if vehicles is not None else default_bengaluru_vehicles()
        )
        self._seed_hazards = copy.deepcopy(
            hazards if hazards is not None else default_bengaluru_hazards()
        )

        self.tick_count: int = 0
        self.warehouses: List[Warehouse] = []
        self.vehicles: List[Vehicle] = []
        self.hazards: List[HazardZone] = []
        self.orders: List[ReliefOrder] = []

        self.monitor_agent: MonitorAgent
        self.inventory_agent: InventoryAgent
        self.routing_agent: RoutingAgent
        self.fleet_agent: FleetAgent
        self.supervisor_agent: SupervisorAgent

        self._log_cursors: Dict[str, int] = {}
        self.reset()

    def reset(self) -> None:
        """Restore initial simulation state and reinitialize all 5 swarm agents."""
        self.tick_count = 0
        self.warehouses = copy.deepcopy(self._seed_warehouses)
        self.vehicles = copy.deepcopy(self._seed_vehicles)
        self.hazards = copy.deepcopy(self._seed_hazards)
        self.orders = []

        self.monitor_agent = MonitorAgent(initial_hazards=self.hazards)
        self.inventory_agent = InventoryAgent(
            warehouses=self.warehouses, monitor_agent=self.monitor_agent
        )
        self.routing_agent = RoutingAgent(monitor_agent=self.monitor_agent)
        self.fleet_agent = FleetAgent(vehicles=self.vehicles)
        self.supervisor_agent = SupervisorAgent(
            monitor_agent=self.monitor_agent,
            inventory_agent=self.inventory_agent,
            routing_agent=self.routing_agent,
            fleet_agent=self.fleet_agent,
        )
        self._log_cursors = {
            "monitor": 0,
            "inventory": 0,
            "routing": 0,
            "fleet": 0,
            "supervisor": 0,
        }

    def _collect_new_logs(self) -> List[AgentLog]:
        """Return logs emitted across all 5 agents since the previous collection."""
        sources = {
            "monitor": self.monitor_agent.logs,
            "inventory": self.inventory_agent.logs,
            "routing": self.routing_agent.logs,
            "fleet": self.fleet_agent.logs,
            "supervisor": self.supervisor_agent.logs,
        }
        new_entries: List[AgentLog] = []
        for key, log_list in sources.items():
            start_idx = self._log_cursors.get(key, 0)
            new_entries.extend(log_list[start_idx:])
            self._log_cursors[key] = len(log_list)
        new_entries.sort(key=lambda entry: entry.timestamp)
        return new_entries

    @property
    def logs(self) -> List[AgentLog]:
        """Return all logs across all 5 agents in chronological order."""
        combined = (
            self.monitor_agent.logs
            + self.inventory_agent.logs
            + self.routing_agent.logs
            + self.fleet_agent.logs
            + self.supervisor_agent.logs
        )
        return sorted(combined, key=lambda entry: entry.timestamp)

    def submit_order(self, order: ReliefOrder) -> List[Vehicle]:
        """Register an incoming SOS ReliefOrder and orchestrate immediate dispatch."""
        self.orders.append(order)
        return self.supervisor_agent.handle_order(order)

    def spawn_hazard(self, hazard: HazardZone) -> HazardZone:
        """Introduce a new dynamic hazard into the simulation environment."""
        self.hazards.append(hazard)
        return self.monitor_agent.add_hazard(hazard)

    def step(self) -> Dict[str, Any]:
        """Advance the simulation by 1 tick: check hazards/reroute, then advance vehicles."""
        self.tick_count += 1
        rerouted = self.supervisor_agent.monitor_and_reroute_active_vehicles()
        moved = self.fleet_agent.advance_vehicles()
        new_logs = self._collect_new_logs()

        return {
            "tick": self.tick_count,
            "rerouted_vehicle_ids": rerouted,
            "moved_vehicle_ids": [v.id for v in moved],
            "new_logs": new_logs,
        }


def _point_ahead_on_route(vehicle: Vehicle, lookahead_km: float) -> Tuple[float, float]:
    """Locate a coordinate lookahead_km ahead along a vehicle's remaining waypoints."""
    cur_lat, cur_lng = vehicle.lat, vehicle.lng
    remaining = lookahead_km

    for idx in range(vehicle.current_waypoint_idx, len(vehicle.route_waypoints)):
        wp_lat, wp_lng = vehicle.route_waypoints[idx]
        seg_len = haversine_km(cur_lat, cur_lng, wp_lat, wp_lng)
        if seg_len >= remaining and seg_len > 1e-6:
            return interpolate_along_segment(
                cur_lat, cur_lng, wp_lat, wp_lng, remaining / seg_len
            )
        remaining -= seg_len
        cur_lat, cur_lng = wp_lat, wp_lng

    return vehicle.route_waypoints[-1]


def run_cli_demo() -> None:
    """Execute the 20-tick Bengaluru emergency demo with mid-route flash flood rerouting."""
    print("=" * 78)
    print("KAVACH-CMD-01 // AUTONOMOUS EMERGENCY LOGISTICS SWARM (20-TICK SIMULATION)")
    print("=" * 78)

    sim = SwarmSimulation()
    reroute_observed_tick: Optional[int] = None

    # Print initial MonitorAgent hazard registration logs from reset().
    initial_logs = sim._collect_new_logs()
    print("\n[Tick 0] Initial Environment & Active Hazards:")
    for entry in initial_logs:
        print(f"  {entry.format()}")

    for tick in range(1, 21):
        print(f"\n--- TICK {tick:02d} ---")

        if tick == 1:
            sos_order = ReliefOrder(
                id="SOS-BLR-001",
                lat=12.9121,
                lng=77.6446,
                items_needed={
                    SupplyType.WATER.value: 420,
                    SupplyType.FOOD.value: 320,
                    SupplyType.MEDICAL_KITS.value: 95,
                },
                priority=OrderPriority.CRITICAL,
            )
            sim.submit_order(sos_order)

        if tick == 6:
            # Drop a sudden flash flood 2.2 km directly ahead of moving Truck TRK-BLR-02.
            truck = next(v for v in sim.vehicles if v.id == "TRK-BLR-02")
            flood_lat, flood_lng = _point_ahead_on_route(truck, lookahead_km=2.2)
            flash_flood = HazardZone(
                id="HZ-BLR-FLASH-03",
                type="flash_flood",
                lat=flood_lat,
                lng=flood_lng,
                radius_km=1.1,
                severity="critical",
                description="Sudden flash flood blocking Whitefield->HSR corridor",
            )
            sim.spawn_hazard(flash_flood)

        tick_result = sim.step()

        if tick_result["rerouted_vehicle_ids"]:
            reroute_observed_tick = tick

        for entry in tick_result["new_logs"]:
            print(f"  {entry.format()}")

        for v in sim.vehicles:
            print(
                f"  [STATE] {v.id:<10} | {v.vehicle_type.value:<5} | {v.status.value:<9} | "
                f"GPS=({v.lat:.4f}, {v.lng:.4f}) | WP {v.current_waypoint_idx}/{len(v.route_waypoints)}"
            )

    print("\n" + "=" * 78)
    print("FINAL SIMULATION SUMMARY (AFTER 20 TICKS)")
    print("=" * 78)
    for v in sim.vehicles:
        print(
            f"  {v.id:<10} ({v.name:<24}) -> {v.status.value:<9} | "
            f"Cargo={v.cargo} | Final GPS=({v.lat:.4f}, {v.lng:.4f})"
        )

    assert reroute_observed_tick == 6, (
        f"Expected mid-route reroute on Tick 6, got Tick {reroute_observed_tick}"
    )
    assert all(v.status == VehicleStatus.DELIVERED for v in sim.vehicles), (
        "Expected all dispatched vehicles to complete delivery within 20 ticks."
    )
    print("\n[OK] Stage 2 simulation verified: all 5 agents collaborated and TRK-BLR-02 rerouted on Tick 6.")


if __name__ == "__main__":
    run_cli_demo()
