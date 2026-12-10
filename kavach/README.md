# KAVACH // Autonomous Emergency Response & Supply Chain Logistics Swarm

**KAVACH** is a multi-agent autonomous disaster logistics simulator and real-time tactical command dashboard built around Bengaluru's emergency relief network. Five specialized agents coordinate end-to-end relief fulfillment—from splitting oversized SOS requests across multiple supply depots to dynamically rerouting moving trucks around sudden flash floods in real time.

---

## 5-Agent Swarm Architecture

| Agent | Role & Responsibility |
| :--- | :--- |
| **`MonitorAgent`** | Tracks active weather and flood `HazardZone` circles and performs Haversine + tangent-plane segment intersection checks (`check_coordinate`, `check_segment`). |
| **`InventoryAgent`** | Locates nearest warehouses with stock (`Water`, `Food`, `Medical_Kits`), reserves supplies, and automatically splits oversized SOS orders across multiple Bengaluru hubs. |
| **`RoutingAgent`** | Computes hazard-verified multi-waypoint routes. `Truck` units strictly detour around active hazards with a safety buffer; `Drone` units can fly high-altitude over low-severity flood zones. |
| **`FleetAgent`** | Selects the nearest capable `IDLE` vehicle for each warehouse reservation and advances `EN_ROUTE` vehicles step-by-step per simulation tick until `DELIVERED`. |
| **`SupervisorAgent`** | Orchestrates all agents on incoming `ReliefOrder`s and inspects active vehicles every tick, immediately switching blocked vehicles to `REROUTING` and computing live detours from current GPS. |

---

## Mid-Route Flash Flood Collaboration Flow

```mermaid
sequenceDiagram
    autonumber
    participant Operator as Operator / UI
    participant Monitor as MonitorAgent
    participant Supervisor as SupervisorAgent
    participant Routing as RoutingAgent
    participant Fleet as FleetAgent

    Operator->>Monitor: POST /trigger-hazard (Critical Flash Flood)
    Monitor-->>Supervisor: Active HazardZone Registered
    Note over Supervisor,Fleet: Next 1.0s Simulation Tick
    Supervisor->>Monitor: Inspect EN_ROUTE remaining waypoints
    Monitor-->>Supervisor: Intersection detected ahead of Truck GPS
    Supervisor->>Fleet: Set VehicleStatus = REROUTING
    Supervisor->>Routing: Compute detour from current GPS to SOS target
    Routing->>Monitor: Verify all detour segments hazard-clear
    Monitor-->>Routing: Detour perimeter + buffer verified
    Routing-->>Supervisor: Return safe detour waypoints
    Supervisor->>Fleet: Update route_waypoints & resume EN_ROUTE
    Fleet-->>Operator: Broadcast updated GPS, polyline & logs via WS /ws
```

---

## Quickstart (2-Terminal Setup)

### Terminal 1 — Start FastAPI Backend & WebSocket Simulation Engine (`:8000`)

```bash
cd backend
.venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000
```

*(If running on a fresh machine without `.venv`, create it with `uv venv .venv && uv pip install -r requirements.txt` first.)*

### Terminal 2 — Serve Tactical Command Dashboard (`:3000`)

```bash
cd frontend
python3 -m http.server 3000
```

Then open **http://localhost:3000** in your browser.

---

## Judge Demo Script

1. Confirm **`WS: CONNECTED`** and the live **`TICK`** counter in the header, plus all 3 Bengaluru depots (`WH-BLR-CENTRAL`, `WH-BLR-EAST`, `WH-BLR-NORTH`).
2. Click **`Trigger New SOS`** (or switch to **`Spawn SOS (Click Map)`** and click anywhere in Bengaluru) to watch `InventoryAgent` split an oversized request across multiple hubs and dispatch both Trucks and Drones.
3. Wait 2–3 ticks for vehicles to move along their dashed routes, then either click **`Simulate Flash Flood (Mid-Route)`** or select **`Drop Flood Zone (Click Map)`** and click directly ahead of a moving Truck.
4. Watch the **`Autonomous Reroutes`** KPI increment, the Truck's dashed polyline bend around the new red circle, and the **Agent Swarm Reasoning Feed** stream the live multi-agent recovery.
