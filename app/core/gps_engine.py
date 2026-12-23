"""GPS provider: Android LocationManager, plyer fallback, desktop replay.

Call start()/stop() from the main thread. Location permission must already be
granted. This does not keep running in the background without a service.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Optional

from .geo_math import bearing, haversine
from .track_store import Point, read_gpx

log = logging.getLogger(__name__)
IS_ANDROID = "ANDROID_ARGUMENT" in os.environ


@dataclass(frozen=True)
class Fix:
    lat: float
    lon: float
    ele: Optional[float]
    speed: Optional[float]    # m/s
    bearing: Optional[float]  # degrees
    accuracy: Optional[float]  # metres
    ts: float
    provider: str


def kivy_dispatcher(fn: Callable[[], None]) -> None:
    """Run fn on the Kivy main thread."""
    from kivy.clock import Clock
    Clock.schedule_once(lambda _dt: fn(), 0)


class GPSEngine:
    def __init__(self, on_fix: Callable[[Fix], None],
                 on_status: Optional[Callable[[str], None]] = None,
                 dispatcher: Callable[[Callable[[], None]], None] = kivy_dispatcher
                 ) -> None:
        self._on_fix, self._on_status = on_fix, on_status
        self._dispatch = dispatcher
        self._lock = threading.RLock()
        self._generation = 0
        self._running = False
        self._stop = threading.Event()
        self._manager: Any = None
        self._listener: Any = None
        self._plyer: Any = None
        self._last_gps = float("-inf")

    @property
    def running(self) -> bool:
        return self._running

    def start(self, route: Optional[list[Point]] = None,
              gpx_path: Optional[str] = None, interval: float = 1.0) -> bool:
        """On desktop, replays route or gpx_path (or a short demo route)."""
        with self._lock:
            if self._running:
                return True
            self._generation += 1
            gen = self._generation
            self._running = True
            self._last_gps = float("-inf")
        try:
            if IS_ANDROID:
                try:
                    self._start_native(gen)
                except Exception as exc:
                    log.warning("LocationManager failed: %s", exc)
                    self._remove_native()
                    self._start_plyer(gen)
            else:
                if gpx_path:
                    route = read_gpx(gpx_path)[0]
                route = route or [Point(i * 1e-4, i * 5e-5)
                                  for i in range(120)]
                self._stop = threading.Event()
                threading.Thread(target=self._replay, daemon=True,
                                 args=(gen, route, max(0.05, interval), self._stop)
                                 ).start()
        except Exception as exc:
            self.stop()
            self._status(f"GPS start failed: {exc}")
            return False
        return True

    def stop(self) -> None:
        with self._lock:
            self._running = False
            self._generation += 1  # drops callbacks already queued
            self._stop.set()
        self._remove_native()
        if self._plyer:
            try:
                self._plyer.stop()
            except Exception as exc:
                log.warning("plyer stop failed: %s", exc)
            self._plyer = None

    def _emit(self, gen: int, fix: Fix) -> None:
        def deliver() -> None:
            if gen == self._generation:
                try:
                    self._on_fix(fix)
                except Exception:
                    log.exception("on_fix callback failed")
        self._dispatch(deliver)

    def _status(self, message: str) -> None:
        if self._on_status:
            self._dispatch(lambda: self._on_status(message))

    def _replay(self, gen: int, route: list[Point], interval: float,
                stop: threading.Event) -> None:
        previous: Optional[Point] = None
        for p in route:
            if stop.is_set():
                return
            speed = course = None
            if previous:
                dt = (p.ts - previous.ts
                      if p.ts is not None and previous.ts is not None else interval)
                speed = haversine(*previous[:2], *p[:2]) / dt if dt > 0 else None
                course = bearing(*previous[:2], *p[:2])
            self._emit(gen, Fix(p.lat, p.lon, p.ele, speed, course, 5.0,
                                time.time(), "simulated"))
            previous = p
            stop.wait(interval)
        with self._lock:
            if gen != self._generation:
                return
            self._running = False
        self._status("Replay finished")

    def _start_native(self, gen: int) -> None:
        from jnius import PythonJavaClass, autoclass, java_method

        activity = autoclass("org.kivy.android.PythonActivity").mActivity
        permissions = ("android.permission.ACCESS_FINE_LOCATION",
                       "android.permission.ACCESS_COARSE_LOCATION")
        if all(activity.checkSelfPermission(p) != 0 for p in permissions):
            raise PermissionError("location permission not granted")
        engine = self

        class Listener(PythonJavaClass):
            __javainterfaces__ = ["android/location/LocationListener"]
            __javacontext__ = "app"

            @java_method("(Landroid/location/Location;)V")
            def onLocationChanged(self, location):
                engine._handle(gen, location)

            # Android 12+ may deliver batches through this overload
            @java_method("(Ljava/util/List;)V", name="onLocationChanged")
            def on_batch(self, locations):
                for i in range(locations.size()):
                    engine._handle(gen, locations.get(i))

            @java_method("(Ljava/lang/String;)V")
            def onProviderEnabled(self, provider):
                engine._status(f"{provider} enabled")

            @java_method("(Ljava/lang/String;)V")
            def onProviderDisabled(self, provider):
                engine._status(f"{provider} disabled")

            @java_method("(Ljava/lang/String;ILandroid/os/Bundle;)V")
            def onStatusChanged(self, provider, status, extras):
                pass

            @java_method("(I)V")
            def onFlushComplete(self, code):
                pass

        self._manager = activity.getSystemService("location")
        self._listener = Listener()
        looper = autoclass("android.os.Looper").getMainLooper()
        available = self._manager.getAllProviders()
        second = "fused" if available.contains("fused") else "network"
        started = 0
        for provider in ("gps", second):
            if not available.contains(provider):
                continue
            try:
                self._manager.requestLocationUpdates(
                    provider, 1000, 0.0, self._listener, looper)
                started += 1
                if not self._manager.isProviderEnabled(provider):
                    self._status(f"{provider} disabled: turn on Location")
            except Exception as exc:
                log.warning("Provider %s unavailable: %s", provider, exc)
        if not started:
            raise RuntimeError("no location provider")

    def _handle(self, gen: int, loc: Any) -> None:
        try:
            provider = loc.getProvider()
            now = time.monotonic()
            if provider == "gps":
                self._last_gps = now
            elif now - self._last_gps < 10:
                return  # prefer recent satellite fixes
            self._emit(gen, Fix(
                loc.getLatitude(), loc.getLongitude(),
                loc.getAltitude() if loc.hasAltitude() else None,  # WGS84 height
                loc.getSpeed() if loc.hasSpeed() else None,
                loc.getBearing() if loc.hasBearing() else None,
                loc.getAccuracy() if loc.hasAccuracy() else None,
                loc.getTime() / 1000, provider))
        except Exception:
            log.exception("Bad location update")

    def _remove_native(self) -> None:
        if self._manager and self._listener:
            try:
                self._manager.removeUpdates(self._listener)
            except Exception as exc:
                log.warning("removeUpdates failed: %s", exc)
        self._manager = self._listener = None

    def _start_plyer(self, gen: int) -> None:
        from plyer import gps

        def on_location(**kw: Any) -> None:
            if "lat" in kw and "lon" in kw:
                self._emit(gen, Fix(kw["lat"], kw["lon"], kw.get("altitude"),
                                    kw.get("speed"), kw.get("bearing"),
                                    kw.get("accuracy"), time.time(), "plyer"))

        gps.configure(on_location=on_location,
                      on_status=lambda kind, msg: self._status(f"{kind}: {msg}"))
        self._plyer = gps
        gps.start(minTime=1000, minDistance=0)
