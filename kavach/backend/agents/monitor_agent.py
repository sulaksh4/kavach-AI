"""MonitorAgent: tracks active weather/flood hazard zones and checks spatial intersections."""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Tuple

from geo import haversine_km, project_local_km
from models import AgentLog, HazardSeverity, HazardZone, LogLevel


class MonitorAgent:
    """Monitors active hazard zones and evaluates point or line-segment intersections."""

    AGENT_NAME = "MonitorAgent"

    def __init__(self, initial_hazards: Optional[List[HazardZone]] = None) -> None:
        self._hazards: Dict[str, HazardZone] = {}
        self.logs: List[AgentLog] = []
        if initial_hazards:
            for hazard in initial_hazards:
                self.add_hazard(hazard)

    def _log(self, message: str, level: LogLevel = LogLevel.INFO) -> AgentLog:
        entry = AgentLog(agent_name=self.AGENT_NAME, message=message, level=level)
        self.logs.append(entry)
        return entry

    def add_hazard(self, hazard: HazardZone) -> HazardZone:
        """Register or update a hazard zone in the monitor registry."""
        self._hazards[hazard.id] = hazard
        level = (
            LogLevel.CRITICAL
            if hazard.severity == HazardSeverity.CRITICAL
            else LogLevel.WARNING
            if hazard.severity == HazardSeverity.HIGH
            else LogLevel.INFO
        )
        state = "ACTIVE" if hazard.active else "INACTIVE"
        self._log(
            f"Registered {state} {hazard.type} hazard '{hazard.id}' "
            f"at ({hazard.lat:.4f}, {hazard.lng:.4f}), radius={hazard.radius_km:.2f} km, "
            f"severity={hazard.severity.value}.",
            level=level,
        )
        return hazard

    def deactivate_hazard(self, hazard_id: str) -> bool:
        """Mark an existing hazard zone as inactive; returns False if unknown."""
        hazard = self._hazards.get(hazard_id)
        if hazard is None:
            self._log(f"Cannot deactivate unknown hazard '{hazard_id}'.", level=LogLevel.WARNING)
            return False
        hazard.active = False
        self._log(f"Deactivated hazard '{hazard_id}' ({hazard.type}).", level=LogLevel.INFO)
        return True

    def get_active_hazards(self) -> List[HazardZone]:
        """Return all currently active hazard zones."""
        return [hazard for hazard in self._hazards.values() if hazard.active]

    @staticmethod
    def point_intersects_hazard(lat: float, lng: float, hazard: HazardZone) -> bool:
        """Return True if coordinate (lat, lng) lies inside or on the boundary of hazard."""
        if not hazard.active:
            return False
        return haversine_km(lat, lng, hazard.lat, hazard.lng) <= hazard.radius_km

    @staticmethod
    def segment_intersects_hazard(
        start: Tuple[float, float],
        end: Tuple[float, float],
        hazard: HazardZone,
    ) -> bool:
        """Return True if the straight segment from start to end intersects hazard's circle."""
        if not hazard.active:
            return False

        x1, y1 = project_local_km(start[0], start[1], hazard.lat, hazard.lng)
        x2, y2 = project_local_km(end[0], end[1], hazard.lat, hazard.lng)

        dx = x2 - x1
        dy = y2 - y1
        seg_len_sq = dx * dx + dy * dy

        if seg_len_sq == 0.0:
            closest_dist_km = math.hypot(x1, y1)
        else:
            # Project hazard origin (0, 0) onto segment [start, end] clamped to [0, 1].
            t = max(0.0, min(1.0, -(x1 * dx + y1 * dy) / seg_len_sq))
            closest_x = x1 + t * dx
            closest_y = y1 + t * dy
            closest_dist_km = math.hypot(closest_x, closest_y)

        return closest_dist_km <= hazard.radius_km

    def check_coordinate(
        self, lat: float, lng: float, label: str = "coordinate"
    ) -> List[HazardZone]:
        """Check whether a coordinate intersects any active hazard and log findings."""
        hits = [
            hazard
            for hazard in self.get_active_hazards()
            if self.point_intersects_hazard(lat, lng, hazard)
        ]
        if hits:
            summary = ", ".join(f"{h.id}({h.type}/{h.severity.value})" for h in hits)
            self._log(
                f"Coordinate check for {label} ({lat:.4f}, {lng:.4f}) "
                f"intersects active hazard(s): {summary}.",
                level=LogLevel.WARNING,
            )
        else:
            self._log(
                f"Coordinate check for {label} ({lat:.4f}, {lng:.4f}): clear of active hazards.",
                level=LogLevel.INFO,
            )
        return hits

    def check_segment(
        self,
        start_lat: float,
        start_lng: float,
        end_lat: float,
        end_lng: float,
        label: str = "segment",
    ) -> List[HazardZone]:
        """Check whether a line segment intersects any active hazard and log findings."""
        start = (start_lat, start_lng)
        end = (end_lat, end_lng)
        hits = [
            hazard
            for hazard in self.get_active_hazards()
            if self.segment_intersects_hazard(start, end, hazard)
        ]
        if hits:
            summary = ", ".join(f"{h.id}({h.type}/{h.severity.value})" for h in hits)
            self._log(
                f"Segment check for {label} "
                f"({start_lat:.4f}, {start_lng:.4f}) -> ({end_lat:.4f}, {end_lng:.4f}) "
                f"intersects active hazard(s): {summary}.",
                level=LogLevel.WARNING,
            )
        else:
            self._log(
                f"Segment check for {label} "
                f"({start_lat:.4f}, {start_lng:.4f}) -> ({end_lat:.4f}, {end_lng:.4f}): "
                f"clear of active hazards.",
                level=LogLevel.INFO,
            )
        return hits

    def is_coordinate_safe(self, lat: float, lng: float) -> bool:
        """Convenience boolean check without emitting logs."""
        return not any(
            self.point_intersects_hazard(lat, lng, h) for h in self.get_active_hazards()
        )

    def is_segment_safe(
        self, start_lat: float, start_lng: float, end_lat: float, end_lng: float
    ) -> bool:
        """Convenience boolean check without emitting logs."""
        start = (start_lat, start_lng)
        end = (end_lat, end_lng)
        return not any(
            self.segment_intersects_hazard(start, end, h) for h in self.get_active_hazards()
        )
