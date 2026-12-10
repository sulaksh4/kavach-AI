"""Stage 1 verification script: Bengaluru warehouse seeding & multi-warehouse order splitting."""

from __future__ import annotations

import sys
from pathlib import Path

# Allow running either from inside /backend or from the project root.
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from agents.inventory_agent import InventoryAgent
from agents.monitor_agent import MonitorAgent
from models import (
    HazardZone,
    OrderPriority,
    OrderStatus,
    ReliefOrder,
    SupplyType,
    Warehouse,
)


def seed_bengaluru_warehouses() -> list[Warehouse]:
    """Create 3 relief supply warehouses across Bengaluru."""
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


def seed_bengaluru_hazards() -> list[HazardZone]:
    """Create sample active hazard zones in Bengaluru."""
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
            id="HZ-BLR-STORM-02",
            type="severe_weather",
            lat=13.0800,
            lng=77.4800,
            radius_km=3.0,
            severity="medium",
            active=False,
            description="Cleared northwest thunderstorm cell",
        ),
    ]


def main() -> None:
    print("=" * 72)
    print("STAGE 1: EMERGENCY RESPONSE & SUPPLY CHAIN LOGISTICS SWARM")
    print("=" * 72)

    warehouses = seed_bengaluru_warehouses()
    hazards = seed_bengaluru_hazards()

    monitor = MonitorAgent(initial_hazards=hazards)
    inventory = InventoryAgent(warehouses=warehouses, monitor_agent=monitor)

    print("\n--- Initial Bengaluru Warehouse Stock ---")
    for wh in warehouses:
        print(f"  {wh.id:<15} | {wh.name:<28} | {wh.stock}")

    # SOS order in HSR Layout exceeding any single warehouse's capacity.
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

    print(
        f"\n--- Incoming SOS Order ---\n"
        f"  ID: {sos_order.id} | Priority: {sos_order.priority.value} | "
        f"Location: ({sos_order.lat}, {sos_order.lng})\n"
        f"  Requested: {sos_order.items_needed}"
    )

    reservations = inventory.reserve_order(sos_order)

    # Combine and chronologically sort logs from MonitorAgent and InventoryAgent.
    combined_logs = sorted(
        monitor.logs + inventory.logs,
        key=lambda entry: entry.timestamp,
    )

    print("\n--- Monitor & Inventory Agent Logs ---")
    for entry in combined_logs:
        print(f"  {entry.format()}")

    print("\n--- Multi-Warehouse Allocation Summary ---")
    print(f"  Order Status: {sos_order.status.value}")
    for res in reservations:
        hazard_note = (
            f" | Corridor hazards: {', '.join(res.corridor_hazards)}"
            if res.corridor_hazards
            else " | Corridor clear"
        )
        print(
            f"  - {res.warehouse_name} ({res.warehouse_id}, {res.distance_km:.2f} km): "
            f"{res.items_reserved}{hazard_note}"
        )

    print("\n--- Remaining Bengaluru Warehouse Stock ---")
    for wh in warehouses:
        print(f"  {wh.id:<15} | {wh.name:<28} | {wh.stock}")

    # Sanity assertions to verify Stage 1 invariants.
    assert sos_order.status == OrderStatus.ALLOCATED, f"Unexpected status: {sos_order.status}"
    assert len(reservations) == 3, f"Expected split across 3 hubs, got {len(reservations)}"
    for item, needed in sos_order.items_needed.items():
        reserved_total = sum(r.items_reserved.get(item, 0) for r in reservations)
        assert reserved_total == needed, f"Mismatch for {item}: {reserved_total} != {needed}"
    assert monitor.point_intersects_hazard(12.9380, 77.6780, hazards[0]) is True
    assert monitor.is_coordinate_safe(12.9121, 77.6446) is True
    print("\n[OK] Stage 1 checks passed cleanly.")


if __name__ == "__main__":
    main()
