"""RoutingAgent: computes hazard-clear waypoint paths for Trucks and Drones."""

from __future__ import annotations

import math
from typing import List, Optional, Tuple

from agents.monitor_agent import MonitorAgent
from geo import haversine_km, project_local_km, unproject_local_km
from models import AgentLog, HazardSeverity, HazardZone, LogLevel, VehicleType

Waypoint = Tuple[float, float]


class RoutingAgent:
    """Computes safe multi-waypoint routes around active hazard zones."""

    AGENT_NAME = "RoutingAgent"

    def __init__(
        self,
        monitor_agent: MonitorAgent,
        safety_buffer_km: float = 0.5,
        drone_bypass_low_flood: bool = True,
        drone_high_altitude_direct: bool = False,
    ) -> None:
        self.monitor_agent = monitor_agent
        self.safety_buffer_km = safety_buffer_km
        self.drone_bypass_low_flood = drone_bypass_low_flood
        self.drone_high_altitude_direct = drone_high_altitude_direct
        self.logs: List[AgentLog] = []

    def _log(self, message: str, level: LogLevel = LogLevel.INFO) -> AgentLog:
        entry = AgentLog(agent_name=self.AGENT_NAME, message=message, level=level)
        self.logs.append(entry)
        return entry

    def get_blocking_hazards_for_vehicle(self, vehicle_type: VehicleType) -> List[HazardZone]:
        """Return active hazards that the given vehicle type must strictly detour around."""
        active = self.monitor_agent.get_active_hazards()
        if vehicle_type == VehicleType.TRUCK:
            return active

        if self.drone_high_altitude_direct:
            return []

        if self.drone_bypass_low_flood:
            return [
                h
                for h in active
                if not (h.type.lower() == "flood" and h.severity == HazardSeverity.LOW)
            ]
        return active

    def find_segment_blockers(
        self,
        start: Waypoint,
        end: Waypoint,
        vehicle_type: VehicleType,
    ) -> List[HazardZone]:
        """Return active blocking hazards intersecting segment (start -> end)."""
        blockers = self.get_blocking_hazards_for_vehicle(vehicle_type)
        return [
            h
            for h in blockers
            if self.monitor_agent.segment_intersects_hazard(start, end, h)
        ]

    def _candidate_arc_waypoints(
        self,
        start: Waypoint,
        end: Waypoint,
        hazard: HazardZone,
        clockwise: bool,
    ) -> List[Waypoint]:
        """Build tangent-arc detour waypoints around a circular hazard + safety buffer."""
        safe_radius = hazard.radius_km + self.safety_buffer_km
        ax, ay = project_local_km(start[0], start[1], hazard.lat, hazard.lng)
        bx, by = project_local_km(end[0], end[1], hazard.lat, hazard.lng)

        dist_a = math.hypot(ax, ay)
        dist_b = math.hypot(bx, by)

        theta_a = math.atan2(ay, ax) if dist_a > 1e-9 else 0.0
        theta_b = math.atan2(by, bx) if dist_b > 1e-9 else math.pi

        beta_a = math.acos(min(1.0, safe_radius / dist_a)) if dist_a > safe_radius else 0.0
        beta_b = math.acos(min(1.0, safe_radius / dist_b)) if dist_b > safe_radius else 0.0

        if clockwise:
            angle_start = theta_a - beta_a
            angle_end = theta_b + beta_b
            sweep = (angle_end - angle_start) % (2.0 * math.pi)
            if sweep > 0.0:
                sweep -= 2.0 * math.pi  # negative sweep (CW)
        else:
            angle_start = theta_a + beta_a
            angle_end = theta_b - beta_b
            sweep = (angle_end - angle_start) % (2.0 * math.pi)  # positive sweep (CCW)

        max_step_rad = math.radians(18.0)
        num_steps = max(2, int(math.ceil(abs(sweep) / max_step_rad)))

        arc_points: List[Waypoint] = []
        for idx in range(num_steps + 1):
            angle = angle_start + sweep * (idx / num_steps)
            px = safe_radius * math.cos(angle)
            py = safe_radius * math.sin(angle)
            arc_points.append(unproject_local_km(px, py, hazard.lat, hazard.lng))

        return arc_points

    @staticmethod
    def _polyline_length_km(points: List[Waypoint]) -> float:
        return sum(
            haversine_km(points[i][0], points[i][1], points[i + 1][0], points[i + 1][1])
            for i in range(len(points) - 1)
        )

    def _choose_best_detour(
        self,
        start: Waypoint,
        end: Waypoint,
        hazard: HazardZone,
        all_blockers: List[HazardZone],
    ) -> List[Waypoint]:
        """Evaluate CW and CCW arcs around hazard and return the safer, shorter detour."""
        best_points: Optional[List[Waypoint]] = None
        best_score: Optional[Tuple[int, float]] = None

        for clockwise in (True, False):
            arc = self._candidate_arc_waypoints(start, end, hazard, clockwise=clockwise)
            candidate_poly = [start] + arc + [end]

            # Penalize candidates that intersect other hazards or still graze this hazard.
            hazard_hits = 0
            for i in range(len(candidate_poly) - 1):
                for other in all_blockers:
                    if self.monitor_agent.segment_intersects_hazard(
                        candidate_poly[i], candidate_poly[i + 1], other
                    ):
                        hazard_hits += 1

            score = (hazard_hits, self._polyline_length_km(candidate_poly))
            if best_score is None or score < best_score:
                best_score = score
                best_points = arc

        return best_points or []

    def compute_route(
        self,
        start_lat: float,
        start_lng: float,
        end_lat: float,
        end_lng: float,
        vehicle_type: VehicleType = VehicleType.TRUCK,
        label: str = "route",
    ) -> List[Waypoint]:
        """Compute hazard-verified waypoints from start to end for the given vehicle type."""
        start: Waypoint = (start_lat, start_lng)
        end: Waypoint = (end_lat, end_lng)

        raw_hits = self.monitor_agent.check_segment(
            start_lat, start_lng, end_lat, end_lng, label=f"{label} ({vehicle_type.value})"
        )
        blocking_hazards = self.get_blocking_hazards_for_vehicle(vehicle_type)
        direct_blockers = [h for h in raw_hits if h in blocking_hazards]

        if raw_hits and not direct_blockers and vehicle_type == VehicleType.DRONE:
            bypassed = ", ".join(h.id for h in raw_hits)
            self._log(
                f"Drone route '{label}' flying high-altitude direct path over low-severity "
                f"hazard(s): {bypassed}."
            )
            return [start, end]

        if not direct_blockers:
            dist_km = haversine_km(start_lat, start_lng, end_lat, end_lng)
            self._log(
                f"Direct route '{label}' for {vehicle_type.value} is clear ({dist_km:.2f} km, 2 waypoints)."
            )
            return [start, end]

        # If start is inside any blocking hazard's safety radius, compute a single radial
        # escape point first so refinement passes never loop on the escape segment.
        route_start = start
        prefix_waypoints: List[Waypoint] = []
        enclosing = [
            h
            for h in blocking_hazards
            if haversine_km(start[0], start[1], h.lat, h.lng) <= (h.radius_km + self.safety_buffer_km)
        ]
        if enclosing:
            primary = enclosing[0]
            sx, sy = project_local_km(start[0], start[1], primary.lat, primary.lng)
            dist_s = math.hypot(sx, sy)
            escape_r = primary.radius_km + self.safety_buffer_km + 0.05
            if dist_s > 1e-6:
                ex, ey = (sx / dist_s) * escape_r, (sy / dist_s) * escape_r
            else:
                bx, by = project_local_km(end[0], end[1], primary.lat, primary.lng)
                dist_b = math.hypot(bx, by) or 1.0
                ex, ey = (bx / dist_b) * escape_r, (by / dist_b) * escape_r
            route_start = unproject_local_km(ex, ey, primary.lat, primary.lng)
            prefix_waypoints = [start]

        waypoints: List[Waypoint] = [route_start, end]
        max_passes = 6
        for _ in range(max_passes):
            updated = False
            next_waypoints: List[Waypoint] = [waypoints[0]]
            for idx in range(len(waypoints) - 1):
                seg_start = waypoints[idx]
                seg_end = waypoints[idx + 1]
                seg_hits = [
                    h
                    for h in blocking_hazards
                    if self.monitor_agent.segment_intersects_hazard(seg_start, seg_end, h)
                ]
                if seg_hits:
                    # Pick the closest blocking hazard to seg_start first.
                    target_hazard = min(
                        seg_hits,
                        key=lambda h: haversine_km(seg_start[0], seg_start[1], h.lat, h.lng),
                    )
                    detour = self._choose_best_detour(
                        seg_start, seg_end, target_hazard, blocking_hazards
                    )
                    next_waypoints.extend(detour)
                    updated = True
                next_waypoints.append(seg_end)
            waypoints = next_waypoints
            if not updated:
                break

        waypoints = prefix_waypoints + waypoints

        # Verify every segment of the final route against blocking hazards.
        uncleared_segments = 0
        for idx in range(len(waypoints) - 1):
            hits = self.find_segment_blockers(waypoints[idx], waypoints[idx + 1], vehicle_type)
            if hits:
                uncleared_segments += 1

        total_km = self._polyline_length_km(waypoints)
        blocker_ids = ", ".join(h.id for h in direct_blockers)
        if uncleared_segments == 0:
            self._log(
                f"Computed hazard-clear detour '{label}' for {vehicle_type.value} avoiding "
                f"[{blocker_ids}]: {len(waypoints)} waypoints, {total_km:.2f} km total.",
                level=LogLevel.INFO,
            )
        else:
            self._log(
                f"Computed detour '{label}' for {vehicle_type.value} ({len(waypoints)} waypoints, "
                f"{total_km:.2f} km), but {uncleared_segments} segment(s) remain inside hazard boundary.",
                level=LogLevel.WARNING,
            )

        return waypoints
