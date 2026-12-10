"""Shared geospatial distance and local tangent projection helpers."""

import math
from typing import Tuple

EARTH_RADIUS_KM = 6371.0


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in kilometers between two WGS84 coordinates."""
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(d_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return EARTH_RADIUS_KM * c


def project_local_km(
    lat: float, lng: float, origin_lat: float, origin_lng: float
) -> Tuple[float, float]:
    """Project (lat, lng) onto a local tangent plane (x_km, y_km) centered at origin."""
    x_km = math.radians(lng - origin_lng) * EARTH_RADIUS_KM * math.cos(math.radians(origin_lat))
    y_km = math.radians(lat - origin_lat) * EARTH_RADIUS_KM
    return x_km, y_km


def unproject_local_km(
    x_km: float, y_km: float, origin_lat: float, origin_lng: float
) -> Tuple[float, float]:
    """Convert local tangent coordinates (x_km, y_km) back to (lat, lng)."""
    lat = origin_lat + math.degrees(y_km / EARTH_RADIUS_KM)
    cos_lat = math.cos(math.radians(origin_lat))
    if abs(cos_lat) < 1e-9:
        lng = origin_lng
    else:
        lng = origin_lng + math.degrees(x_km / (EARTH_RADIUS_KM * cos_lat))
    return lat, lng


def interpolate_along_segment(
    start_lat: float,
    start_lng: float,
    end_lat: float,
    end_lng: float,
    fraction: float,
) -> Tuple[float, float]:
    """Interpolate a point at fraction [0, 1] along a short segment via local projection."""
    clamped = max(0.0, min(1.0, fraction))
    dx, dy = project_local_km(end_lat, end_lng, start_lat, start_lng)
    return unproject_local_km(dx * clamped, dy * clamped, start_lat, start_lng)
