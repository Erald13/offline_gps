"""Modal screens: waypoints, tracks and offline map packs."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from kivy.uix.boxlayout import BoxLayout
from kivy.uix.modalview import ModalView
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

from core.geo_math import format_dd
from core.track_store import Point
from .theme import GAP, PAD, TOUCH, Btn, Card, Text, safe_insets, sdp


class Sheet(ModalView):
    def __init__(self, title: str, **kw):
        super().__init__(size_hint=(1, 1), background="",
                         background_color=(0, 0, 0, 0.6), **kw)
        left, top, right, bottom = safe_insets()
        g = sdp(GAP)
        outer = BoxLayout(padding=(left + g, top + g, right + g, bottom + g))
        card = Card("bg", orientation="vertical", padding=sdp(PAD), spacing=g)
        head = BoxLayout(size_hint_y=None, height=sdp(TOUCH), spacing=g)
        head.add_widget(Text("text", 20, text=title, bold=True))
        head.add_widget(Btn("Close", self.dismiss, size_hint_x=None, width=sdp(80)))
        self.message = Text("accent", 13, size_hint_y=None, height=sdp(24))
        self.header_area = BoxLayout(orientation="vertical", size_hint_y=None, spacing=g)
        self.header_area.bind(minimum_height=self.header_area.setter("height"))
        self.rows = BoxLayout(orientation="vertical", size_hint_y=None, spacing=g)
        self.rows.bind(minimum_height=self.rows.setter("height"))
        scroll = ScrollView()
        scroll.add_widget(self.rows)
        for w in (head, self.header_area, self.message, scroll):
            card.add_widget(w)
        outer.add_widget(card)
        self.add_widget(outer)

    def row(self, title: str, detail: str, *actions):
        card = Card(size_hint_y=None, height=sdp(72), padding=sdp(GAP),
                    spacing=sdp(GAP))
        info = BoxLayout(orientation="vertical")
        info.add_widget(Text("text", 15, text=title, bold=True))
        info.add_widget(Text("muted", 12, text=detail))
        card.add_widget(info)
        for label, action in actions:
            card.add_widget(Btn(label, action, "bg", size_hint_x=None, width=sdp(72)))
        self.rows.add_widget(card)


class WaypointsSheet(Sheet):
    def __init__(self, store, position, map_widget, **kw):
        """position is (lat, lon, ele) of the current fix, or None."""
        super().__init__("Waypoints", **kw)
        self.store, self.position, self.map = store, position, map_widget
        self.name = TextInput(hint_text="Waypoint name", multiline=False,
                              size_hint_y=None, height=sdp(TOUCH))
        self.header_area.add_widget(self.name)
        self.header_area.add_widget(Btn("Save current location", self._add, "accent",
                                size_hint_y=None, height=sdp(TOUCH)))
        self.refresh()

    def _add(self):
        if not self.position:
            self.message.text = "No GPS fix yet. Wait for one, then save."
            return
        items = self.store.waypoints()
        name = self.name.text.strip() or f"Waypoint {len(items) + 1}"
        self.store.add_waypoint(name, Point(*self.position))
        self.name.text = ""
        self.message.text = "Waypoint saved"
        self.refresh()

    def refresh(self):
        self.rows.clear_widgets()
        items = self.store.waypoints()
        self.map.set_waypoints([(p.lat, p.lon) for _, p in items])
        for name, p in reversed(items):
            self.row(name, format_dd(p.lat, p.lon), ("Show", lambda p=p: self._show(p)))
        if not items:
            self.row("No waypoints yet", "Save your current location to add one")

    def _show(self, p):
        self.map.center_on(p.lat, p.lon)
        self.dismiss()


class TracksSheet(Sheet):
    def __init__(self, store, export_dir: str, map_widget, **kw):
        super().__init__("Tracks", **kw)
        self.store, self.map = store, map_widget
        self.export_dir = Path(export_dir)
        items = store.tracks()
        for track_id, name, _ in items:
            self.row(name, f"{len(store.points(track_id))} points",
                     ("Show", lambda i=track_id: self._show(i)),
                     ("Export GPX", lambda i=track_id: self._export(i)))
        if not items:
            self.row("No tracks yet", "Tap Record on the map to start one")

    def _show(self, track_id):
        points = self.store.points(track_id)
        if not points:
            self.message.text = "This track has no points"
            return
        self.map.set_track([(p.lat, p.lon) for p in points])
        self.map.center_on(points[0].lat, points[0].lon)
        self.dismiss()

    def _export(self, track_id):
        try:
            self.export_dir.mkdir(parents=True, exist_ok=True)
            path = self.export_dir / f"track-{track_id}.gpx"
            self.store.export_gpx(track_id, str(path))
            self.message.text = f"Exported {path.name} to {self.export_dir.name}"
        except (OSError, ValueError) as exc:
            self.message.text = f"Export failed: {exc}"


class MapPacksSheet(Sheet):
    def __init__(self, maps_dir: str, tiles, map_widget, **kw):
        super().__init__("Offline maps", **kw)
        self.tiles, self.map = tiles, map_widget
        self.message.text = "Raster .mbtiles packs only"
        packs = sorted(Path(maps_dir).glob("*.mbtiles"))
        for path in packs:
            self.row(path.stem, self._describe(path),
                     ("Use", lambda p=path: self._use(p)))
        if not packs:
            self.row("No map packs found", "Copy .mbtiles files to the app's maps folder")
        self.header_area.add_widget(Text("muted", 12, text=str(maps_dir), shorten=False,
                                 size_hint_y=None, height=sdp(48)))

    @staticmethod
    def _describe(path: Path) -> str:
        try:
            db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
            try:
                meta = dict(db.execute("SELECT name, value FROM metadata"))
            finally:
                db.close()
            return (f"Zoom {meta.get('minzoom', '?')}–{meta.get('maxzoom', '?')}, "
                    f"{path.stat().st_size / 1e6:.0f} MB")
        except (sqlite3.Error, OSError):
            return "Unreadable file"

    def _use(self, path: Path):
        if self.tiles.open(str(path)):
            self.map.reload_tiles()
            self.message.text = f"Using {path.stem}"
        else:
            self.message.text = "That pack can't be opened"