"""Colors, spacing, safe-area insets and small themed widgets."""
from __future__ import annotations

import os

from kivy.core.window import Window
from kivy.event import EventDispatcher
from kivy.graphics import Color, RoundedRectangle
from kivy.metrics import dp, sp
from kivy.properties import OptionProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.utils import get_color_from_hex as hex_

# Night chart / paper chart. Magenta is the course line, as on nav charts.
PALETTES = {
    "dark": dict(bg="#0E1A1F", card="#17272EF2", text="#F2F7F5", muted="#9DB3B8",
                 accent="#FFB62E", on_accent="#14120A", track="#FF4FA3",
                 good="#4CD39B", bad="#FF6B5E"),
    "light": dict(bg="#E6ECEA", card="#FFFFFFF5", text="#0E1A1F", muted="#4A6168",
                  accent="#9A5B00", on_accent="#FFFFFF", track="#C2186B",
                  good="#127A52", bad="#B3261E"),
}
GAP, PAD, TOUCH, RADIUS = 8, 12, 48, 10  # dp


class Theme(EventDispatcher):
    mode = OptionProperty("dark", options=["dark", "light"])

    def color(self, token: str) -> list:
        return hex_(PALETTES[self.mode][token])

    def toggle(self) -> None:
        self.mode = "light" if self.mode == "dark" else "dark"


theme = Theme()


def scale() -> float:
    """Shrink slightly on screens narrower than 360 dp."""
    reference = dp(360)
    if reference <= 0:
        return 1.0
    return max(0.85, min(1.0, Window.width / reference))


def sdp(v: float) -> float:
    return dp(v) * scale()


def ssp(v: float) -> float:
    return sp(v) * scale()


def safe_insets() -> tuple[float, float, float, float]:
    """(left, top, right, bottom) pixels hidden by system bars or cutout."""
    if "ANDROID_ARGUMENT" not in os.environ:
        return 0, 0, 0, 0
    try:
        from jnius import autoclass
        if autoclass("android.os.Build$VERSION").SDK_INT < 35:
            return 0, 0, 0, 0  # the window is not edge-to-edge
        activity = autoclass("org.kivy.android.PythonActivity").mActivity
        types = autoclass("android.view.WindowInsets$Type")
        raw = activity.getWindow().getDecorView().getRootWindowInsets()
        i = raw.getInsets(types.systemBars() | types.displayCutout())
        return i.left, i.top, i.right, i.bottom
    except Exception:
        return 0, dp(32), 0, dp(48)  # conservative fallback


class Card(BoxLayout):
    def __init__(self, token: str = "card", radius: float = RADIUS, **kw):
        super().__init__(**kw)
        self.token = token
        with self.canvas.before:
            self._c = Color()
            self._r = RoundedRectangle(radius=[dp(radius)])
        self.bind(pos=self._paint, size=self._paint)
        theme.bind(mode=self._paint)
        self._paint()

    def _paint(self, *_):
        self._c.rgba = theme.color(self.token)
        self._r.pos, self._r.size = self.pos, self.size


class Text(Label):
    def __init__(self, token: str = "text", size_sp: float = 14, **kw):
        kw.setdefault("halign", "left")
        kw.setdefault("valign", "middle")
        kw.setdefault("shorten", True)  # never spill into a neighbour
        super().__init__(font_size=ssp(size_sp), **kw)
        self.token = token
        self.bind(size=lambda w, s: setattr(w, "text_size", s))
        theme.bind(mode=self._paint)
        self._paint()

    def _paint(self, *_):
        self.color = theme.color(self.token)


class Btn(Button):
    def __init__(self, text: str, action=None, token: str = "card", **kw):
        kw.setdefault("font_size", ssp(14))
        super().__init__(text=text, background_normal="", background_down="",
                         background_color=(0, 0, 0, 0), bold=True,
                         halign="center", valign="middle", shorten=True, **kw)
        self.token = token
        with self.canvas.before:
            self._c = Color()
            self._r = RoundedRectangle(radius=[dp(RADIUS)])
        self.bind(pos=self._paint, size=self._paint, state=self._paint)
        theme.bind(mode=self._paint)
        if action:
            self.bind(on_release=lambda *_: action())
        self._paint()

    def _paint(self, *_):
        r, g, b, a = theme.color(self.token)
        k = 0.75 if self.state == "down" else 1
        self._c.rgba = (r * k, g * k, b * k, a)
        self._r.pos, self._r.size = self.pos, self.size
        self.text_size = self.size
        self.color = theme.color(
            "on_accent" if self.token in ("accent", "bad") else "text")