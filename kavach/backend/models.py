"""Core domain models for Stage 1 of the Autonomous Emergency Response & Supply Chain Logistics Swarm."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Dict, List, Optional, Tuple, Union


class SupplyType(str, Enum):
    """Canonical relief supply item types."""

    WATER = "Water"
    FOOD = "Food"
    MEDICAL_KITS = "Medical_Kits"


class HazardSeverity(str, Enum):
    """Severity levels for environmental and infrastructure hazards."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class OrderPriority(str, Enum):
    """Urgency tiers for incoming SOS relief orders."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class OrderStatus(str, Enum):
    """Fulfillment lifecycle states for a relief order."""

    PENDING = "pending"
    ALLOCATED = "allocated"
    PARTIALLY_ALLOCATED = "partially_allocated"
    UNFULFILLED = "unfulfilled"


class LogLevel(str, Enum):
    """Log severity levels emitted by swarm agents."""

    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"
    ERROR = "ERROR"


class VehicleType(str, Enum):
    """Supported autonomous delivery vehicle types."""

    TRUCK = "Truck"
    DRONE = "Drone"


class VehicleStatus(str, Enum):
    """Operational states of a swarm delivery vehicle."""

    IDLE = "IDLE"
    EN_ROUTE = "EN_ROUTE"
    REROUTING = "REROUTING"
    DELIVERED = "DELIVERED"


def _validate_coordinates(lat: float, lng: float) -> None:
    if not (-90.0 <= lat <= 90.0):
        raise ValueError(f"Latitude must be between -90 and 90, got {lat}")
    if not (-180.0 <= lng <= 180.0):
        raise ValueError(f"Longitude must be between -180 and 180, got {lng}")


@dataclass
class Warehouse:
    """Supply hub storing Water, Food, and Medical_Kits at a geographic coordinate."""

    id: str
    name: str
    lat: float
    lng: float
    stock: Dict[str, int] = field(
        default_factory=lambda: {
            SupplyType.WATER.value: 0,
            SupplyType.FOOD.value: 0,
            SupplyType.MEDICAL_KITS.value: 0,
        }
    )

    def __post_init__(self) -> None:
        _validate_coordinates(self.lat, self.lng)
        normalized: Dict[str, int] = {
            SupplyType.WATER.value: 0,
            SupplyType.FOOD.value: 0,
            SupplyType.MEDICAL_KITS.value: 0,
        }
        for item, qty in self.stock.items():
            key = item.value if isinstance(item, SupplyType) else str(item)
            if qty < 0:
                raise ValueError(f"Warehouse {self.id} stock for {key} cannot be negative: {qty}")
            normalized[key] = int(qty)
        self.stock = normalized

    def available(self, item: str) -> int:
        """Return available units for the given supply item."""
        key = item.value if isinstance(item, SupplyType) else str(item)
        return self.stock.get(key, 0)

    def total_units(self) -> int:
        """Return total supply units currently held in this warehouse."""
        return sum(self.stock.values())


@dataclass
class HazardZone:
    """Circular weather or flood hazard zone monitored by the MonitorAgent."""

    id: str
    type: str
    lat: float
    lng: float
    radius_km: float
    severity: Union[HazardSeverity, str]
    active: bool = True
    description: str = ""

    def __post_init__(self) -> None:
        _validate_coordinates(self.lat, self.lng)
        if self.radius_km <= 0:
            raise ValueError(f"Hazard radius_km must be positive, got {self.radius_km}")
        if isinstance(self.severity, str):
            self.severity = HazardSeverity(self.severity.lower())


@dataclass
class ReliefOrder:
    """Incoming SOS request requiring relief supplies at a target coordinate."""

    id: str
    lat: float
    lng: float
    items_needed: Dict[str, int]
    priority: Union[OrderPriority, str] = OrderPriority.HIGH
    status: Union[OrderStatus, str] = OrderStatus.PENDING

    def __post_init__(self) -> None:
        _validate_coordinates(self.lat, self.lng)
        normalized: Dict[str, int] = {}
        for item, qty in self.items_needed.items():
            key = item.value if isinstance(item, SupplyType) else str(item)
            if qty < 0:
                raise ValueError(f"Order {self.id} quantity for {key} cannot be negative: {qty}")
            if qty > 0:
                normalized[key] = int(qty)
        self.items_needed = normalized
        if isinstance(self.priority, str):
            self.priority = OrderPriority(self.priority.lower())
        if isinstance(self.status, str):
            self.status = OrderStatus(self.status.lower())


@dataclass
class AgentLog:
    """Structured log entry emitted by an autonomous swarm agent."""

    agent_name: str
    message: str
    level: Union[LogLevel, str] = LogLevel.INFO
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def __post_init__(self) -> None:
        if isinstance(self.level, str):
            self.level = LogLevel(self.level.upper())

    def format(self) -> str:
        """Return a readable single-line representation for CLI output."""
        ts = self.timestamp.strftime("%Y-%m-%d %H:%M:%S UTC")
        return f"[{ts}] [{self.level.value:<8}] [{self.agent_name}] {self.message}"


@dataclass
class WarehouseReservation:
    """Record of supplies reserved from a single warehouse for an order."""

    warehouse_id: str
    warehouse_name: str
    distance_km: float
    items_reserved: Dict[str, int]
    corridor_hazards: List[str] = field(default_factory=list)


@dataclass
class Vehicle:
    """Autonomous relief delivery vehicle (Truck or Drone) tracked across simulation ticks."""

    id: str
    name: str
    vehicle_type: Union[VehicleType, str]
    lat: float
    lng: float
    speed_km_per_tick: float
    capacity: int
    status: Union[VehicleStatus, str] = VehicleStatus.IDLE
    assigned_order_id: Optional[str] = None
    assigned_warehouse_id: Optional[str] = None
    cargo: Dict[str, int] = field(default_factory=dict)
    route_waypoints: List[Tuple[float, float]] = field(default_factory=list)
    current_waypoint_idx: int = 0

    def __post_init__(self) -> None:
        _validate_coordinates(self.lat, self.lng)
        if self.speed_km_per_tick <= 0:
            raise ValueError(
                f"Vehicle {self.id} speed_km_per_tick must be positive, got {self.speed_km_per_tick}"
            )
        if self.capacity <= 0:
            raise ValueError(f"Vehicle {self.id} capacity must be positive, got {self.capacity}")
        if self.current_waypoint_idx < 0:
            raise ValueError(
                f"Vehicle {self.id} current_waypoint_idx cannot be negative: {self.current_waypoint_idx}"
            )
        if isinstance(self.vehicle_type, str):
            normalized_type = self.vehicle_type.strip().lower()
            if normalized_type == "truck":
                self.vehicle_type = VehicleType.TRUCK
            elif normalized_type == "drone":
                self.vehicle_type = VehicleType.DRONE
            else:
                raise ValueError(f"Unsupported vehicle_type: {self.vehicle_type}")
        if isinstance(self.status, str):
            self.status = VehicleStatus(self.status.strip().upper())

    def cargo_units(self) -> int:
        """Return total units of cargo currently loaded on this vehicle."""
        return sum(self.cargo.values())
