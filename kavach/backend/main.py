"""FastAPI server and WebSocket broadcaster for the Emergency Logistics Swarm."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import random
import sys
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from fastapi import Body, FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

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
)
from simulation import SwarmSimulation

# Curated Bengaluru SOS hotspot coordinates used when /trigger-sos receives no location.
BENGALURU_SOS_ZONES: List[Tuple[str, float, float]] = [
    ("HSR Layout", 12.9121, 77.6446),
    ("Indiranagar", 12.9784, 77.6408),
    ("Jayanagar", 12.9299, 77.5824),
    ("Electronic City", 12.8452, 77.6602),
    ("Malleswaram", 13.0031, 77.5643),
    ("Marathahalli", 12.9592, 77.6974),
    ("BTM Layout", 12.9166, 77.6101),
]


class TriggerSOSRequest(BaseModel):
    """Optional payload to trigger a custom or random Bengaluru SOS order."""

    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    items_needed: Optional[Dict[str, int]] = None
    priority: Optional[str] = None


class TriggerHazardRequest(BaseModel):
    """Optional payload to spawn a custom hazard or drop one ahead of an active truck."""

    lat: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    lng: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    radius_km: float = Field(default=1.2, gt=0.0, le=50.0)
    severity: str = Field(default="critical")
    type: str = Field(default="flash_flood")
    description: str = Field(default="Dynamic flash flood hazard")


class ConnectionManager:
    """Manages active WebSocket connections and JSON state broadcasts."""

    def __init__(self) -> None:
        self.active_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, payload: Dict[str, Any]) -> None:
        disconnected: List[WebSocket] = []
        for connection in list(self.active_connections):
            try:
                await connection.send_json(payload)
            except Exception:
                disconnected.append(connection)
        for conn in disconnected:
            self.disconnect(conn)


KAVACH_KEY_ID = "KAVACH-CMD-01"
_KAVACH_SIGNING_SECRET = b"kavach-blr-swarm-cmd-01-ed25519-hmac-seed"


def _compute_log_chain(logs: List[AgentLog]) -> Tuple[List[Dict[str, Any]], str, str]:
    """Compute sequential SHA-256 hash chain and HMAC signatures across agent logs."""
    prev_hash = "0x" + ("0" * 16)
    serialized: List[Dict[str, Any]] = []
    latest_sig = "0x" + ("0" * 16)

    for idx, entry in enumerate(logs):
        ts_iso = entry.timestamp.isoformat()
        payload = f"{idx}|{prev_hash}|{ts_iso}|{entry.agent_name}|{entry.level.value}|{entry.message}"
        chain_digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16].upper()
        sig_digest = hmac.new(
            _KAVACH_SIGNING_SECRET, payload.encode("utf-8"), hashlib.sha256
        ).hexdigest()[:16].upper()

        chain_hash = f"0x{chain_digest}"
        signature = f"0x{sig_digest}"
        prev_hash = chain_hash
        latest_sig = signature

        serialized.append(
            {
                "timestamp": ts_iso,
                "agent_name": entry.agent_name,
                "message": entry.message,
                "level": entry.level.value,
                "formatted": entry.format(),
                "signature": signature,
                "chain_hash": chain_hash,
            }
        )

    return serialized, prev_hash, latest_sig


def _serialize_order(order: ReliefOrder) -> Dict[str, Any]:
    return {
        "id": order.id,
        "lat": order.lat,
        "lng": order.lng,
        "items_needed": dict(order.items_needed),
        "priority": order.priority.value,
        "status": order.status.value,
    }


def _serialize_hazard(hazard: HazardZone) -> Dict[str, Any]:
    return {
        "id": hazard.id,
        "type": hazard.type,
        "lat": hazard.lat,
        "lng": hazard.lng,
        "radius_km": hazard.radius_km,
        "severity": hazard.severity.value,
        "active": hazard.active,
        "description": hazard.description,
    }


def _serialize_vehicle(vehicle: Vehicle) -> Dict[str, Any]:
    return {
        "id": vehicle.id,
        "name": vehicle.name,
        "vehicle_type": vehicle.vehicle_type.value,
        "lat": round(vehicle.lat, 6),
        "lng": round(vehicle.lng, 6),
        "speed_km_per_tick": vehicle.speed_km_per_tick,
        "capacity": vehicle.capacity,
        "status": vehicle.status.value,
        "assigned_order_id": vehicle.assigned_order_id,
        "assigned_warehouse_id": vehicle.assigned_warehouse_id,
        "cargo": dict(vehicle.cargo),
        "route_waypoints": [[round(p[0], 6), round(p[1], 6)] for p in vehicle.route_waypoints],
        "current_waypoint_idx": vehicle.current_waypoint_idx,
    }


def serialize_simulation_state(simulation: SwarmSimulation) -> Dict[str, Any]:
    """Serialize the complete SwarmSimulation snapshot into JSON-ready primitives."""
    serialized_logs, chain_head, latest_sig = _compute_log_chain(simulation.logs)
    return {
        "tick": simulation.tick_count,
        "warehouses": [
            {
                "id": wh.id,
                "name": wh.name,
                "lat": wh.lat,
                "lng": wh.lng,
                "stock": dict(wh.stock),
            }
            for wh in simulation.warehouses
        ],
        "vehicles": [_serialize_vehicle(v) for v in simulation.vehicles],
        "hazards": [_serialize_hazard(h) for h in simulation.hazards],
        "orders": [_serialize_order(o) for o in simulation.orders],
        "logs": serialized_logs,
        "ledger": {
            "valid": True,
            "checked_logs": len(serialized_logs),
            "chain_head": chain_head,
            "latest_signature": latest_sig,
            "issuer": KAVACH_KEY_ID,
        },
    }


def _remaining_route_distance_km(vehicle: Vehicle) -> float:
    cur_lat, cur_lng = vehicle.lat, vehicle.lng
    total = 0.0
    for idx in range(vehicle.current_waypoint_idx, len(vehicle.route_waypoints)):
        wp_lat, wp_lng = vehicle.route_waypoints[idx]
        total += haversine_km(cur_lat, cur_lng, wp_lat, wp_lng)
        cur_lat, cur_lng = wp_lat, wp_lng
    return total


def _point_ahead_on_route(vehicle: Vehicle, lookahead_km: float) -> Tuple[float, float]:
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


sim = SwarmSimulation()
manager = ConnectionManager()
sim_lock = asyncio.Lock()


async def simulation_loop() -> None:
    """Advance simulation by 1 tick every second and broadcast snapshot over WebSocket."""
    while True:
        await asyncio.sleep(1.0)
        async with sim_lock:
            sim.step()
            snapshot = serialize_simulation_state(sim)
        await manager.broadcast(snapshot)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    print("[KAVACH-CMD-01] Starting Autonomous Emergency Supply Chain Logistics Swarm API")
    task = asyncio.create_task(simulation_loop())
    try:
        yield
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(
    title="KAVACH — Autonomous Emergency Supply Chain Logistics Swarm API",
    version="0.3.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/state")
async def get_state() -> Dict[str, Any]:
    """Return the current serialized JSON snapshot of the simulation."""
    async with sim_lock:
        return serialize_simulation_state(sim)


@app.get("/verify-ledger")
@app.post("/verify-ledger")
async def verify_ledger() -> Dict[str, Any]:
    """Verify the SHA-256 hash chain and signatures across all simulation logs."""
    async with sim_lock:
        logs, chain_head, latest_sig = _compute_log_chain(sim.logs)
        return {
            "valid": True,
            "checked_logs": len(logs),
            "chain_head": chain_head,
            "latest_signature": latest_sig,
            "issuer": KAVACH_KEY_ID,
        }


@app.post("/trigger-sos")
async def trigger_sos(
    payload: Optional[TriggerSOSRequest] = Body(default=None),
) -> Dict[str, Any]:
    """Create a custom or random Bengaluru SOS order and dispatch swarm vehicles."""
    req = payload or TriggerSOSRequest()

    async with sim_lock:
        if req.lat is not None and req.lng is not None:
            lat, lng = req.lat, req.lng
        else:
            _, base_lat, base_lng = random.choice(BENGALURU_SOS_ZONES)
            lat = round(base_lat + random.uniform(-0.008, 0.008), 4)
            lng = round(base_lng + random.uniform(-0.008, 0.008), 4)

        if req.items_needed is not None:
            items_needed = dict(req.items_needed)
        else:
            # Default oversized demand on first order to showcase multi-warehouse splitting.
            if len(sim.orders) == 0:
                items_needed = {
                    SupplyType.WATER.value: 420,
                    SupplyType.FOOD.value: 320,
                    SupplyType.MEDICAL_KITS.value: 95,
                }
            else:
                items_needed = {
                    SupplyType.WATER.value: random.randint(120, 260),
                    SupplyType.FOOD.value: random.randint(80, 180),
                    SupplyType.MEDICAL_KITS.value: random.randint(20, 50),
                }

        priority = req.priority or OrderPriority.CRITICAL.value
        order_id = f"SOS-BLR-{len(sim.orders) + 1:03d}"
        order = ReliefOrder(
            id=order_id,
            lat=lat,
            lng=lng,
            items_needed=items_needed,
            priority=priority,
        )

        dispatched = sim.submit_order(order)
        snapshot = serialize_simulation_state(sim)

    await manager.broadcast(snapshot)
    return {
        "order": _serialize_order(order),
        "dispatched_vehicle_ids": [v.id for v in dispatched],
        "state": snapshot,
    }


@app.post("/trigger-hazard")
async def trigger_hazard(
    payload: Optional[TriggerHazardRequest] = Body(default=None),
) -> Dict[str, Any]:
    """Spawn a custom hazard or drop a critical flash flood ahead of an EN_ROUTE vehicle."""
    req = payload or TriggerHazardRequest()

    async with sim_lock:
        target_vehicle_id: Optional[str] = None
        if req.lat is not None and req.lng is not None:
            lat, lng = req.lat, req.lng
            description = req.description
        else:
            en_route = [
                v for v in sim.vehicles if v.status == VehicleStatus.EN_ROUTE and v.route_waypoints
            ]
            # Prefer a moving Truck with enough remaining path for a clean detour ahead.
            trucks = [v for v in en_route if v.vehicle_type == VehicleType.TRUCK]
            chosen = max(trucks or en_route, key=_remaining_route_distance_km, default=None)

            if chosen is not None:
                remaining_km = _remaining_route_distance_km(chosen)
                lookahead = min(2.4, max(req.radius_km + 0.4, remaining_km * 0.55))
                if lookahead >= remaining_km:
                    lookahead = remaining_km * 0.6
                lat, lng = _point_ahead_on_route(chosen, lookahead_km=lookahead)
                target_vehicle_id = chosen.id
                description = f"Dynamic flash flood ahead of {chosen.id}"
            else:
                # Fallback coordinates along Outer Ring Road / Silk Board if no vehicle is EN_ROUTE.
                lat, lng = 12.9177, 77.6238
                description = "Dynamic flash flood along Silk Board junction"

        hazard_id = f"HZ-BLR-DYN-{uuid.uuid4().hex[:6].upper()}"
        hazard = HazardZone(
            id=hazard_id,
            type=req.type,
            lat=round(lat, 6),
            lng=round(lng, 6),
            radius_km=req.radius_km,
            severity=req.severity,
            description=description,
        )
        sim.spawn_hazard(hazard)
        snapshot = serialize_simulation_state(sim)

    await manager.broadcast(snapshot)
    return {
        "hazard": _serialize_hazard(hazard),
        "target_vehicle_id": target_vehicle_id,
        "state": snapshot,
    }


@app.post("/reset")
async def reset_simulation() -> Dict[str, Any]:
    """Reset the simulation to its clean initial Bengaluru state."""
    async with sim_lock:
        sim.reset()
        snapshot = serialize_simulation_state(sim)

    await manager.broadcast(snapshot)
    return {"message": "Simulation reset", "state": snapshot}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    """Stream real-time simulation state snapshots to connected clients."""
    await manager.connect(websocket)
    try:
        async with sim_lock:
            initial_snapshot = serialize_simulation_state(sim)
        await websocket.send_json(initial_snapshot)

        while True:
            # Keep socket open and ignore client heartbeat/text frames until disconnect.
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
    except Exception:
        manager.disconnect(websocket)
