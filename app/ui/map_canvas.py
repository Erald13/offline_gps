"""Slippy map drawn on the canvas and clipped with a stencil."""
from __future__ import annotations

import io
import math
from collections import OrderedDict

from kivy.clock import Clock
from kivy.core.image import Image as CoreImage
from kivy.graphics import (Color, Ellipse, Line, PopMatrix, PushMatrix,
                           Rectangle, Rotate, Triangle)
from kivy.metrics import Metrics, dp
from kivy.uix.stencilview import StencilView

from core.geo_math import MAX_MERCATOR_LAT
from .theme import theme


def _merc(lat: float, lon: float) -> tuple[float, float]:
    lat = max(-MAX_MERCATOR_LAT, min(MAX_MERCATOR_LAT, lat))
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2
    return (lon + 180) / 360, y


class MapCanvas(StencilView):
    MIN_ZOOM, MAX_ZOOM = 4, 16

    def __init__(self, tiles, **kw):
        super().__init__(**kw)
        self.tiles = tiles
        self.zoom = 15
        self.cx, self.cy = _merc(0, 0)
        self.follow = True
        self.overlay = 0  # 0 all, 1 no track, 2 map only
        self.position = None
        self.heading = 0.0
        self.track, self.waypoints = [], []
        self.tile_px = 256 * max(1.0, Metrics.density / 1.5)
        self._textures: OrderedDict = OrderedDict()
        self._touches: list = []
        self._pinch = 0.0
        self.redraw = Clock.create_trigger(self._draw)
        self.bind(pos=self.redraw, size=self.redraw)
        theme.bind(mode=self.redraw)

    def set_position(self, lat, lon, heading=None):
        self.position = _merc(lat, lon)
        if heading is not None:
            self.heading = heading
        if self.follow:
            self.cx, self.cy = self.position
        self.redraw()

    def center_on(self, lat, lon):
        self.follow = False
        self.cx, self.cy = _merc(lat, lon)
        self.redraw()

    def set_track(self, latlons):
        self.track = [_merc(a, b) for a, b in latlons]
        self.redraw()

    def add_track_point(self, lat, lon):
        self.track.append(_merc(lat, lon))
        self.redraw()

    def set_waypoints(self, latlons):
        self.waypoints = [_merc(a, b) for a, b in latlons]
        self.redraw()

    def zoom_by(self, step: int):
        self.zoom = max(self.MIN_ZOOM, min(self.MAX_ZOOM, self.zoom + step))
        self.redraw()

    def recenter(self):
        self.follow = True
        if self.position:
            self.cx, self.cy = self.position
        self.redraw()

    def cycle_overlay(self):
        self.overlay = (self.overlay + 1) % 3
        self.redraw()

    def reload_tiles(self):
        self._textures.clear()
        self.redraw()

    def _texture(self, key):
        tex = self._textures.pop(key, None)
        if tex is None:
            data = self.tiles.get(*key)
            try:
                ext = "png" if data[:4] == b"\x89PNG" else "jpg"
                tex = CoreImage(io.BytesIO(data), ext=ext, nocache=True).texture
            except Exception:
                data = self.tiles.placeholder(*key)
                tex = CoreImage(io.BytesIO(data), ext="png", nocache=True).texture
        self._textures[key] = tex
        while len(self._textures) > 96:
            self._textures.popitem(last=False)
        return tex

    def _screen(self, m):
        world = self.tile_px * 2 ** self.zoom
        return (self.center_x + (m[0] - self.cx) * world,
                self.center_y - (m[1] - self.cy) * world)

    def _draw(self, *_):
        self.canvas.clear()
        n, size = 2 ** self.zoom, self.tile_px
        half_w, half_h = self.width / 2 / size, self.height / 2 / size
        tx, ty = self.cx * n, self.cy * n
        with self.canvas:
            Color(*theme.color("bg"))
            Rectangle(pos=self.pos, size=self.size)
            shade = 0.65 if theme.mode == "dark" else 1
            Color(shade, shade, shade, 1)
            for x in range(math.floor(tx - half_w), math.floor(tx + half_w) + 1):
                for y in range(max(0, math.floor(ty - half_h)),
                               min(n, math.floor(ty + half_h) + 1)):
                    sx, sy = self._screen((x / n, (y + 1) / n))
                    Rectangle(texture=self._texture((self.zoom, x % n, y)),
                              pos=(sx, sy), size=(size, size))
            if self.overlay == 0 and self.track:
                pts = list(self._screen(self.track[0]))
                for m in self.track[1:]:
                    x, y = self._screen(m)
                    if abs(x - pts[-2]) + abs(y - pts[-1]) >= 3:
                        pts += (x, y)
                Color(*theme.color("track"))
                for i in range(0, len(pts) - 2, 4000):  # stay under vertex limits
                    Line(points=pts[i:i + 4002], width=dp(2.5))
                self._pin(self.track[0], "good")
                self._pin(self.track[-1], "bad")
            if self.overlay < 2:
                for m in self.waypoints:
                    self._pin(m, "accent")
            if self.position:
                x, y = self._screen(self.position)
                PushMatrix()
                Rotate(angle=-self.heading, origin=(x, y))
                Color(1, 1, 1, 1)
                Triangle(points=[x, y + dp(9), x - dp(6.5), y - dp(6.5),
                                 x + dp(6.5), y - dp(6.5)])
                Color(*theme.color("track"))
                Triangle(points=[x, y + dp(6.5), x - dp(4), y - dp(4.5),
                                 x + dp(4), y - dp(4.5)])
                PopMatrix()

    def _pin(self, m, token):
        x, y = self._screen(m)
        Color(1, 1, 1, 1)
        Ellipse(pos=(x - dp(8), y - dp(8)), size=(dp(16), dp(16)))
        Color(*theme.color(token))
        Ellipse(pos=(x - dp(6), y - dp(6)), size=(dp(12), dp(12)))

    def on_touch_down(self, touch):
        if not self.collide_point(*touch.pos):
            return False
        touch.grab(self)
        self._touches.append(touch)
        self._pinch = self._spread()
        return True

    def _spread(self):
        if len(self._touches) < 2:
            return 0.0
        a, b = self._touches[:2]
        return math.dist(a.pos, b.pos)

    def on_touch_move(self, touch):
        if touch.grab_current is not self:
            return False
        if len(self._touches) >= 2:
            spread = self._spread()
            if self._pinch > 0 and not 0.7 < spread / self._pinch < 1.4:
                self.zoom_by(1 if spread > self._pinch else -1)
                self._pinch = spread
        else:
            world = self.tile_px * 2 ** self.zoom
            self.follow = False
            self.cx = (self.cx - touch.dx / world) % 1
            self.cy = max(0, min(1, self.cy + touch.dy / world))
            self.redraw()
        return True

    def on_touch_up(self, touch):
        if touch.grab_current is not self:
            return False
        touch.ungrab(self)
        if touch in self._touches:
            self._touches.remove(touch)
        self._pinch = self._spread()
        return True