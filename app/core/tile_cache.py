"""Raster tiles: MBTiles, then {z}/{x}/{y}.png, then a generated grid."""
from __future__ import annotations

import io
import logging
import sqlite3
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw

log = logging.getLogger(__name__)
DEFAULT_DIR = Path(__file__).resolve().parents[1] / "assets" / "maps"


class TileCache:
    def __init__(self, mbtiles: Optional[str] = None,
                 tile_dir: Path = DEFAULT_DIR, capacity: int = 128) -> None:
        self.tile_dir = Path(tile_dir)
        self.capacity = max(1, capacity)
        self._cache: OrderedDict[tuple[int, int, int], bytes] = OrderedDict()
        self._lock = threading.RLock()
        self._db: Optional[sqlite3.Connection] = None
        # country overview, used where the selected pack has no tile
        self._overview: Optional[sqlite3.Connection] = None
        overview = DEFAULT_DIR / "philippines.mbtiles"
        if overview.exists():
            self._overview = sqlite3.connect(
                overview.as_uri() + "?mode=ro", uri=True, check_same_thread=False)
        if mbtiles:
            self.open(mbtiles)

    def open(self, path: str) -> bool:
        """Switch tile pack. Returns False if it is unusable."""
        self.close()
        db = None
        try:
            uri = Path(path).resolve().as_uri() + "?mode=ro"
            db = sqlite3.connect(uri, uri=True, check_same_thread=False)
            row = db.execute(
                "SELECT value FROM metadata WHERE name='format'").fetchone()
            if row and str(row[0]).lower() == "pbf":
                raise ValueError("vector MBTiles are not supported")
            db.execute("SELECT tile_data FROM tiles LIMIT 1").fetchone()
        except (sqlite3.Error, OSError, ValueError) as exc:
            log.warning("Cannot open %s: %s", path, exc)
            if db:
                db.close()
            return False
        with self._lock:
            self._db = db
        return True

    def get(self, z: int, x: int, y: int) -> bytes:
        """Return PNG/JPEG bytes for an XYZ tile. Never returns None."""
        if not 0 <= z <= 24 or not 0 <= y < 2 ** z:
            return self.placeholder(z, x, y)
        x %= 2 ** z  # wrap around the world
        key = (z, x, y)
        with self._lock:
            data = self._cache.get(key)
            if data is None:
                data = (self._from_mbtiles(self._db, *key)
                        or self._from_mbtiles(self._overview, *key)
                        or self._from_folder(*key))
                if data is None:
                    return self.placeholder(*key)  # not cached: packs may arrive
                self._cache[key] = data
            self._cache.move_to_end(key)
            while len(self._cache) > self.capacity:
                self._cache.popitem(last=False)
            return data

    def _from_mbtiles(self, db, z: int, x: int, y: int) -> Optional[bytes]:
        if db is None:
            return None
        try:
            row = db.execute(
                "SELECT tile_data FROM tiles WHERE zoom_level=? AND "
                "tile_column=? AND tile_row=?",
                (z, x, 2 ** z - 1 - y)).fetchone()  # MBTiles rows are TMS
        except sqlite3.Error as exc:
            log.warning("Tile read failed: %s", exc)
            return None
        return bytes(row[0]) if row and row[0] else None

    def _from_folder(self, z: int, x: int, y: int) -> Optional[bytes]:
        try:
            return (self.tile_dir / str(z) / str(x) / f"{y}.png").read_bytes() or None
        except OSError:
            return None

    @staticmethod
    def placeholder(z: int, x: int, y: int) -> bytes:
        img = Image.new("RGB", (256, 256), (232, 232, 228))
        draw = ImageDraw.Draw(img)
        for p in (0, 64, 128, 192, 255):
            draw.line((p, 0, p, 255), fill=(200, 200, 196))
            draw.line((0, p, 255, p), fill=(200, 200, 196))
        draw.text((8, 8), f"No tile {z}/{x}/{y}", fill=(90, 90, 90))
        out = io.BytesIO()
        img.save(out, "PNG")
        return out.getvalue()

    def close(self) -> None:
        with self._lock:
            if self._db:
                self._db.close()
            self._db = None
            self._cache.clear()