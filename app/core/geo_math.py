"""Pure geographic helpers (no Android or Kivy imports)."""
from __future__ import annotations

import math
from typing import Iterable, NamedTuple, Optional

EARTH_RADIUS_M = 6_371_008.8
MAX_MERCATOR_LAT = 85.05112878


class BBox(NamedTuple):
    south: float
    west: float
    north: float
    east: float

    def contains(self, lat: float, lon: float) -> bool:
        if not self.south <= lat <= self.north:
            return False
        if self.west <= self.east:
            return self.west <= lon <= self.east
        return lon >= self.west or lon <= self.east  # crosses antimeridian


def haversine(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distance in metres."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(min(1.0, math.sqrt(a)))


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Initial bearing in degrees, 0 = north."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lon2 - lon1)
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return math.degrees(math.atan2(y, x)) % 360


class SpeedSmoother:
    """Exponential moving average that ignores invalid or implausible values."""

    def __init__(self, alpha: float = 0.3, max_mps: float = 90.0) -> None:
        self.alpha, self.max_mps = alpha, max_mps
        self.value: Optional[float] = None

    def update(self, mps: Optional[float]) -> float:
        if mps is not None and math.isfinite(mps) and 0 <= mps <= self.max_mps:
            self.value = mps if self.value is None else (
                self.alpha * mps + (1 - self.alpha) * self.value)
        return self.value or 0.0

    def reset(self) -> None:
        self.value = None


def format_pace(mps: float) -> str:
    """Minutes per km, or a dash when nearly stationary."""
    if not math.isfinite(mps) or mps < 0.3:
        return "--:-- /km"
    minutes, seconds = divmod(round(1000 / mps), 60)
    return f"{minutes}:{seconds:02d} /km"


def format_dd(lat: float, lon: float) -> str:
    return f"{lat:.6f}, {lon:.6f}"


def _dms(value: float, positive: str, negative: str) -> str:
    total = round(abs(value) * 36000)  # tenths of a second, avoids 60.0"
    degrees, rest = divmod(total, 36000)
    minutes, tenths = divmod(rest, 600)
    hemisphere = positive if value >= 0 else negative
    return f"{degrees}°{minutes:02d}'{tenths / 10:04.1f}\"{hemisphere}"


def format_dms(lat: float, lon: float) -> str:
    return f"{_dms(lat, 'N', 'S')} {_dms(lon, 'E', 'W')}"


def bbox_of(points: Iterable[tuple[float, float]]) -> Optional[BBox]:
    """Box around (lat, lon) points; assumes they don't cross the antimeridian."""
    pts = list(points)
    if not pts:
        return None
    lats, lons = zip(*pts)
    return BBox(min(lats), min(lons), max(lats), max(lons))


def bbox_around(lat: float, lon: float, radius_m: float) -> BBox:
    dlat = math.degrees(radius_m / EARTH_RADIUS_M)
    dlon = min(180.0, dlat / max(0.01, math.cos(math.radians(lat))))
    wrap = lambda x: (x + 180) % 360 - 180
    west, east = (-180.0, 180.0) if dlon >= 180 else (wrap(lon - dlon), wrap(lon + dlon))
    return BBox(max(-90.0, lat - dlat), west, min(90.0, lat + dlat), east)


def tile_xy(lat: float, lon: float, zoom: int) -> tuple[int, int]:
    """Web Mercator XYZ tile containing a point."""
    lat = max(-MAX_MERCATOR_LAT, min(MAX_MERCATOR_LAT, lat))
    n = 2 ** zoom
    x = int((lon + 180) / 360 * n)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))
