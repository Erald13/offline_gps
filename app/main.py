"""Entry point. Crash logging is installed before anything else is imported."""
from __future__ import annotations

import logging
import os
import sys
import threading
import time
import traceback
from pathlib import Path

os.environ.setdefault("KIVY_NO_ARGS", "1")
IS_ANDROID = "ANDROID_ARGUMENT" in os.environ


def fix_metrics() -> str:
    """Give Kivy a valid screen density. Must run before Kivy is imported."""
    if not IS_ANDROID:
        return "desktop"
    density, font_scale = 0.0, 1.0
    try:
        from jnius import autoclass
        activity = autoclass("org.kivy.android.PythonActivity").mActivity
        resources = activity.getResources()
        display = resources.getDisplayMetrics()
        density = display.density or display.widthPixels / 360
        font_scale = resources.getConfiguration().fontScale or 1.0
    except Exception:
        traceback.print_exc()
    density = density if density > 0 else 3.0  # typical for a 1080 px phone
    os.environ["KIVY_METRICS_DENSITY"] = str(density)
    os.environ["KIVY_METRICS_FONTSCALE"] = str(font_scale)
    os.environ["KIVY_DPI"] = str(160 * density)
    return f"density {density}, font scale {font_scale}"


METRICS = fix_metrics()


def files_dir() -> Path:
    """Writable folder; on Android it is Android/data/<package>/files."""
    if IS_ANDROID:
        try:
            from jnius import autoclass
            activity = autoclass("org.kivy.android.PythonActivity").mActivity
            return Path(activity.getExternalFilesDir(None).getAbsolutePath())
        except Exception:
            return Path(os.environ.get("ANDROID_PRIVATE", "."))
    return Path.home() / ".offline_gps"


FILES = files_dir()
LOG_FILE = FILES / "gps_crash.log"
_last_report = ""
def take_previous_log() -> str:
    """Return the end of the last run's log, then archive it."""
    try:
        text = LOG_FILE.read_text(encoding="utf-8", errors="replace")[-4000:]
        LOG_FILE.replace(LOG_FILE.with_suffix(".old.log"))
        return text
    except OSError:
        return ""


PREVIOUS = take_previous_log()


def show_error(text: str) -> None:
    """Show text in a native Android dialog, independent of Kivy drawing."""
    if not IS_ANDROID:
        return  # the console already has it
    try:
        from android.runnable import run_on_ui_thread
        from jnius import autoclass, cast

        def chars(value):
            return cast("java.lang.CharSequence",
                        autoclass("java.lang.String")(value))

        @run_on_ui_thread
        def open_dialog():
            try:
                activity = autoclass("org.kivy.android.PythonActivity").mActivity
                builder = autoclass("android.app.AlertDialog$Builder")(activity)
                builder.setTitle(chars("Offline GPS log"))
                builder.setMessage(chars(text[-4000:]))
                builder.setPositiveButton(chars("Close"), None)
                builder.show()
            except Exception:
                traceback.print_exc()

        open_dialog()
    except Exception:
        traceback.print_exc()


def step(name: str) -> None:
    """Record progress so a freeze or native crash can be located."""
    try:
        FILES.mkdir(parents=True, exist_ok=True)
        with LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(f"step: {name}\n")
    except OSError:
        pass


def report_crash(kind, value, tb, where: str = "runtime") -> None:
    global _last_report
    text = "".join(traceback.format_exception(kind, value, tb))
    if text == _last_report:  # a failing frame loop must not flood the disk
        return
    _last_report = text
    entry = f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} [{where}]\n{text}"
    stream = sys.__stderr__ or sys.stdout
    if stream:
        print(entry, file=stream)
    try:
        FILES.mkdir(parents=True, exist_ok=True)
        if LOG_FILE.exists() and LOG_FILE.stat().st_size > 512_000:
            LOG_FILE.replace(LOG_FILE.with_suffix(".old.log"))
        with LOG_FILE.open("a", encoding="utf-8") as handle:
            handle.write(entry)
    except OSError:
        pass
    show_error(entry)


class CrashLogHandler(logging.Handler):
    """Captures log.exception() calls made inside core modules."""

    def emit(self, record: logging.LogRecord) -> None:
        if record.exc_info:
            report_crash(*record.exc_info, where=record.name)


sys.excepthook = lambda k, v, t: report_crash(k, v, t, "uncaught")
threading.excepthook = lambda a: report_crash(
    a.exc_type, a.exc_value, a.exc_traceback, "thread")


def main() -> None:
    step("python started")
    step(METRICS)
    if "Traceback" in PREVIOUS or (
            PREVIOUS and "still drawing" not in PREVIOUS):
        show_error("From the last run:\n" + PREVIOUS)
    from kivy.app import App
    from kivy.base import ExceptionHandler, ExceptionManager
    from kivy.clock import Clock
    from kivy.core.window import Window
    from kivy.uix.label import Label

    from core.gps_engine import GPSEngine
    from core.tile_cache import DEFAULT_DIR, TileCache
    from core.track_store import Point, TrackStore
    from ui.hud_overlay import HudOverlay
    from ui.map_canvas import MapCanvas
    from ui.screens import MapPacksSheet, TracksSheet, WaypointsSheet
    from ui.theme import theme

    step("imports ok")
    logging.getLogger().addHandler(CrashLogHandler())

    class Handler(ExceptionHandler):
        def handle_exception(self, exc):
            report_crash(type(exc), exc, exc.__traceback__)
            if isinstance(exc, KeyboardInterrupt):
                return ExceptionManager.RAISE
            app = App.get_running_app()
            if app:
                return ExceptionManager.PASS
            return ExceptionManager.RAISE

    ExceptionManager.add_handler(Handler())

    class GPSApp(App):
        title = "Offline GPS"
        hud = store = gps = None
        track_id = last_fix = None
        last_fix_at = 0.0
        asking = False

        def build(self):
            try:
                return self._build()
            except Exception:
                report_crash(*sys.exc_info(), where="startup")
                return Label(text="Startup failed")

        def _build(self):
            self.maps_dir = FILES / "maps"
            self.maps_dir.mkdir(parents=True, exist_ok=True)
            self.tiles = TileCache()
            packs = sorted(self.maps_dir.glob("*.mbtiles")) or sorted(
                DEFAULT_DIR.glob("*.mbtiles"))
            for pack in packs:
                if self.tiles.open(str(pack)):
                    break
            self.store = TrackStore(str(Path(self.user_data_dir) / "tracks.db"))
            self.map = MapCanvas(self.tiles)
            self.map.center_on(12.5, 122.0)  # open on the whole Philippines
            self.map.zoom = 5
            self.map.set_waypoints(
                [(p.lat, p.lon) for _, p in self.store.waypoints()])
            self.hud = HudOverlay(self.map, self.toggle_record,
                                  self.show_waypoints, self.show_tracks,
                                  self.show_maps)
            self.gps = GPSEngine(self.on_fix, self.on_gps_status)
            theme.bind(mode=self.paint_window)
            self.paint_window()
            step("screen built")
            return self.hud

        def paint_window(self, *_):
            Window.clearcolor = theme.color("bg")

        def on_start(self):
            step("app started")
            Clock.schedule_once(lambda _dt: step("still drawing after 3 s"), 3)
            if self.gps:
                self.ensure_gps(ask=True)

        def has_permission(self) -> bool:
            if not IS_ANDROID:
                return True
            from android.permissions import Permission, check_permission
            return (check_permission(Permission.ACCESS_FINE_LOCATION)
                    or check_permission(Permission.ACCESS_COARSE_LOCATION))

        def ensure_gps(self, ask: bool = False):
            if self.has_permission():
                self.start_gps()
            elif ask and not self.asking:
                from android.permissions import Permission, request_permissions
                self.asking = True
                self.hud.set_status("Allow location to continue")
                request_permissions(
                    [Permission.ACCESS_FINE_LOCATION,
                     Permission.ACCESS_COARSE_LOCATION],
                    lambda *_: Clock.schedule_once(self.after_request, 0))
            elif not self.asking:
                self.hud.set_status("Location off. Tap Record to allow")

        def after_request(self, _dt):
            self.asking = False
            self.ensure_gps()

        def start_gps(self):
            if self.gps.running:
                return
            self.hud._seen = 0.0
            self.hud.set_status("Searching" if IS_ANDROID else "Simulated")
            if not self.gps.start(gpx_path=os.environ.get("GPS_GPX")):
                self.hud.set_status("GPS unavailable")

        def on_gps_status(self, message: str):
            if any(w in message for w in ("disabled", "failed", "finished")):
                self.hud.set_status(message)

        def on_fix(self, fix):
            self.last_fix, self.last_fix_at = fix, time.monotonic()
            self.hud.set_fix(fix)
            if fix.provider == "simulated":
                self.hud.set_status("Simulated")
            else:
                weak = fix.accuracy is None or fix.accuracy > 20
                self.hud.set_status(
                    "Fix Acquired (weak)" if weak else "Fix Acquired")
            if self.track_id and (fix.accuracy is None or fix.accuracy <= 30):
                self.store.add_point(
                    self.track_id, Point(fix.lat, fix.lon, fix.ele, fix.ts))
                self.map.add_track_point(fix.lat, fix.lon)

        def toggle_record(self):
            if self.track_id:
                self.track_id = None
            elif not self.has_permission() or not self.gps.running:
                self.ensure_gps(ask=True)
                return
            else:
                self.track_id = self.store.create_track(
                    time.strftime("Track %d %b %H:%M"))
                self.map.set_track([])
                self.map.overlay = 0
            self.hud.set_recording(bool(self.track_id))

        def show_waypoints(self):
            fresh = self.last_fix and time.monotonic() - self.last_fix_at < 10
            position = ((self.last_fix.lat, self.last_fix.lon, self.last_fix.ele)
                        if fresh else None)
            WaypointsSheet(self.store, position, self.map).open()

        def show_tracks(self):
            if self.track_id:
                self.hud.set_status("Stop recording to view tracks")
                return
            TracksSheet(self.store, str(FILES / "exports"), self.map).open()

        def show_maps(self):
            MapPacksSheet(str(self.maps_dir), self.tiles, self.map).open()

        def on_pause(self):
            if self.gps:
                self.gps.stop()  # no background service yet
            return True

        def on_resume(self):
            if self.gps:
                self.map.reload_tiles()
                self.ensure_gps()

        def on_stop(self):
            if self.gps:
                self.gps.stop()
                self.tiles.close()
                self.store.close()

    GPSApp().run()


if __name__ == "__main__":
    try:
        main()
    except Exception:
        report_crash(*sys.exc_info(), where="startup")
        time.sleep(30)  # keep the process alive so the dialog can be read
        raise