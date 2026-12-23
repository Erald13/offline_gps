"""Dashboard layout: status bar, map with control rail, telemetry dock."""
from __future__ import annotations

import time

from kivy.clock import Clock
from kivy.core.window import Window
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.floatlayout import FloatLayout

from core.geo_math import SpeedSmoother, format_dd, format_dms
from .theme import GAP, PAD, TOUCH, Btn, Card, Text, safe_insets, sdp, theme


class HudOverlay(BoxLayout):
    def __init__(self, map_widget, on_record, on_waypoint, on_tracks,
                 on_maps, **kw):
        super().__init__(orientation="vertical", spacing=sdp(GAP), **kw)
        self.map = map_widget
        self._smooth = SpeedSmoother()
        self._fix, self._seen, self._dms = None, 0.0, False

        top = Card(orientation="vertical", size_hint_y=None, height=sdp(92),
                   padding=(sdp(PAD), sdp(6)))
        row = BoxLayout(spacing=sdp(GAP))
        self.status = Text("accent", 15, text="Waiting for GPS", bold=True)
        theme_btn = Btn("Theme", theme.toggle, size_hint_x=None, width=sdp(64))
        row.add_widget(self.status)
        row.add_widget(theme_btn)
        self.coords = Btn("Tap to change format", self._flip, font_size=sdp(13))
        top.add_widget(row)
        top.add_widget(self.coords)
        self.add_widget(top)

        middle = FloatLayout()
        map_widget.size_hint = (1, 1)
        map_widget.pos_hint = {"x": 0, "y": 0}
        middle.add_widget(map_widget)
        rail = BoxLayout(orientation="vertical", spacing=sdp(GAP),
                         size_hint=(None, None), width=sdp(TOUCH + 8),
                         height=sdp(TOUCH) * 4 + sdp(GAP) * 3,
                         pos_hint={"right": 0.98, "center_y": 0.5})
        for label, action in (("+", lambda: map_widget.zoom_by(1)),
                              ("−", lambda: map_widget.zoom_by(-1)),
                              ("Center", map_widget.recenter),
                              ("Layers", map_widget.cycle_overlay)):
            rail.add_widget(Btn(label, action, font_size=sdp(22 if len(label) == 1 else 12)))
        middle.add_widget(rail)
        self.add_widget(middle)

        dock = Card(orientation="vertical", size_hint_y=None, height=sdp(196),
                    padding=sdp(PAD), spacing=sdp(GAP))
        self.values = {}
        for pair in ((("speed", "Speed, km/h"), ("alt", "Altitude, m")),
                     (("acc", "Accuracy, m"), ("head", "Heading"))):
            line = BoxLayout(spacing=sdp(GAP))
            for key, title in pair:
                cell = BoxLayout(orientation="vertical")
                cell.add_widget(Text("muted", 11, text=title, size_hint_y=0.35))
                self.values[key] = Text("text", 24, text="--", bold=True)
                cell.add_widget(self.values[key])
                line.add_widget(cell)
            dock.add_widget(line)
        actions = BoxLayout(size_hint_y=None, height=sdp(TOUCH), spacing=sdp(GAP))
        self.record = Btn("Record", on_record, "accent")
        actions.add_widget(self.record)
        for label, action in (("Waypoint", on_waypoint), ("Tracks", on_tracks),
                              ("Maps", on_maps)):
            actions.add_widget(Btn(label, action, "bg"))
        dock.add_widget(actions)
        self.add_widget(dock)

        Window.bind(size=self._insets)
        Clock.schedule_once(self._insets, 0.5)  # insets exist after first layout
        Clock.schedule_interval(self._check_stale, 2)

    def _insets(self, *_):
        left, top, right, bottom = safe_insets()
        g = sdp(GAP)
        self.padding = (left + g, top + g, right + g, bottom + g)

    def _flip(self):
        self._dms = not self._dms
        self._show_coords()

    def _show_coords(self):
        if self._fix:
            fmt = format_dms if self._dms else format_dd
            self.coords.text = fmt(self._fix.lat, self._fix.lon)

    def set_status(self, text: str):
        self.status.text = text

    def set_recording(self, on: bool):
        self.record.text = "Stop" if on else "Record"
        self.record.token = "bad" if on else "accent"
        self.record._paint()

    def set_fix(self, fix):
        self._fix, self._seen = fix, time.monotonic()
        speed = self._smooth.update(fix.speed)
        moving = fix.bearing is not None and speed > 0.5  # bearing is noise at rest
        self.map.set_position(fix.lat, fix.lon, fix.bearing if moving else None)
        v = self.values
        v["speed"].text = f"{speed * 3.6:.1f}"
        v["alt"].text = "--" if fix.ele is None else f"{fix.ele:.0f}"
        v["acc"].text = "--" if fix.accuracy is None else f"±{fix.accuracy:.0f}"
        v["head"].text = f"{fix.bearing % 360:.0f}°" if moving else "--"
        good = fix.accuracy is not None and fix.accuracy <= 20
        self.status.text = "GPS fix" if good else "Weak GPS fix"
        self._show_coords()

    def _check_stale(self, _dt):
        if self._seen and time.monotonic() - self._seen > 10:
            self.status.text = "GPS signal lost"
