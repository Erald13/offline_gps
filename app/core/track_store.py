"""SQLite storage for tracks and waypoints, with GPX 1.1 import/export."""
from __future__ import annotations

import sqlite3
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple, Optional


class Point(NamedTuple):
    lat: float
    lon: float
    ele: Optional[float] = None
    ts: Optional[float] = None  # Unix seconds, UTC


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _point(node: ET.Element) -> Point:
    fields = {_local(c.tag): (c.text or "").strip() for c in node}
    lat, lon = float(node.attrib["lat"]), float(node.attrib["lon"])
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ValueError(f"coordinate out of range: {lat}, {lon}")
    ele = float(fields["ele"]) if fields.get("ele") else None
    ts = None
    if fields.get("time"):
        when = datetime.fromisoformat(fields["time"].replace("Z", "+00:00"))
        ts = when.replace(tzinfo=when.tzinfo or timezone.utc).timestamp()
    return Point(lat, lon, ele, ts)


def read_gpx(path: str) -> tuple[list[Point], list[tuple[str, Point]]]:
    """Return (track or route points, named waypoints). Raises ValueError."""
    try:
        root = ET.parse(path).getroot()
        points = [_point(n) for n in root.iter()
                  if _local(n.tag) in ("trkpt", "rtept")]
        waypoints = []
        for n in root.iter():
            if _local(n.tag) == "wpt":
                name = next((c.text for c in n if _local(c.tag) == "name"), None)
                waypoints.append((name or "Waypoint", _point(n)))
    except (ET.ParseError, KeyError, OSError) as exc:
        raise ValueError(f"Invalid GPX file: {exc}") from exc
    return points, waypoints


class TrackStore:
    """db_path should be inside App.user_data_dir on Android."""

    def __init__(self, db_path: str) -> None:
        self._lock = threading.RLock()
        self._db = sqlite3.connect(db_path, check_same_thread=False)
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript("""
        CREATE TABLE IF NOT EXISTS tracks(
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, created REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS points(
          id INTEGER PRIMARY KEY,
          track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
          lat REAL NOT NULL, lon REAL NOT NULL, ele REAL, ts REAL);
        CREATE INDEX IF NOT EXISTS points_track ON points(track_id);
        CREATE TABLE IF NOT EXISTS waypoints(
          id INTEGER PRIMARY KEY, name TEXT NOT NULL,
          lat REAL NOT NULL, lon REAL NOT NULL, ele REAL, ts REAL);
        """)

    def create_track(self, name: str) -> int:
        with self._lock, self._db:
            return int(self._db.execute(
                "INSERT INTO tracks(name, created) VALUES(?, ?)",
                (name, time.time())).lastrowid)

    def add_point(self, track_id: int, point: Point) -> None:
        with self._lock, self._db:
            self._db.execute(
                "INSERT INTO points(track_id, lat, lon, ele, ts) VALUES(?,?,?,?,?)",
                (track_id, *point))

    def add_waypoint(self, name: str, point: Point) -> int:
        with self._lock, self._db:
            return int(self._db.execute(
                "INSERT INTO waypoints(name, lat, lon, ele, ts) VALUES(?,?,?,?,?)",
                (name, *point)).lastrowid)

    def tracks(self) -> list[tuple[int, str, float]]:
        with self._lock:
            return self._db.execute(
                "SELECT id, name, created FROM tracks ORDER BY created DESC").fetchall()

    def points(self, track_id: int) -> list[Point]:
        with self._lock:
            return [Point(*r) for r in self._db.execute(
                "SELECT lat, lon, ele, ts FROM points WHERE track_id=? ORDER BY id",
                (track_id,))]

    def waypoints(self) -> list[tuple[str, Point]]:
        with self._lock:
            return [(r[0], Point(*r[1:])) for r in self._db.execute(
                "SELECT name, lat, lon, ele, ts FROM waypoints ORDER BY id")]

    def delete_track(self, track_id: int) -> None:
        with self._lock, self._db:
            self._db.execute("DELETE FROM tracks WHERE id=?", (track_id,))

    def export_gpx(self, track_id: int, path: str) -> None:
        with self._lock:
            row = self._db.execute(
                "SELECT name FROM tracks WHERE id=?", (track_id,)).fetchone()
        if row is None:
            raise ValueError(f"No track {track_id}")
        root = ET.Element("gpx", version="1.1", creator="OfflineGPS",
                          xmlns="http://www.topografix.com/GPX/1/1")

        def write(parent: ET.Element, tag: str, p: Point,
                  name: Optional[str] = None) -> None:
            node = ET.SubElement(parent, tag, lat=f"{p.lat:.7f}", lon=f"{p.lon:.7f}")
            if p.ele is not None:
                ET.SubElement(node, "ele").text = f"{p.ele:.1f}"
            if p.ts is not None:
                ET.SubElement(node, "time").text = datetime.fromtimestamp(
                    p.ts, timezone.utc).isoformat().replace("+00:00", "Z")
            if name:
                ET.SubElement(node, "name").text = name

        for name, p in self.waypoints():  # waypoints must precede tracks
            write(root, "wpt", p, name)
        trk = ET.SubElement(root, "trk")
        ET.SubElement(trk, "name").text = row[0]
        seg = ET.SubElement(trk, "trkseg")
        for p in self.points(track_id):
            write(seg, "trkpt", p)
        ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)

    def import_gpx(self, path: str) -> int:
        points, waypoints = read_gpx(path)  # parse fully before writing
        with self._lock, self._db:
            track_id = int(self._db.execute(
                "INSERT INTO tracks(name, created) VALUES(?, ?)",
                (Path(path).stem, time.time())).lastrowid)
            self._db.executemany(
                "INSERT INTO points(track_id, lat, lon, ele, ts) VALUES(?,?,?,?,?)",
                [(track_id, *p) for p in points])
            self._db.executemany(
                "INSERT INTO waypoints(name, lat, lon, ele, ts) VALUES(?,?,?,?,?)",
                [(n, *p) for n, p in waypoints])
        return track_id

    def close(self) -> None:
        with self._lock:
            self._db.close()
