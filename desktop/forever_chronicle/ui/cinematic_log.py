"""A diagnostics log of the cinematic window, for problems that show only on other PCs (2026-12-13: on a friend's
PC at 4K the picture shrank to a third with the rest black, and froze on an older frame for seconds; not seen
here). Written to <data folder>/logs/cinematic.log at every opening (the one before kept as cinematic.prev.log):

- the graphics card, its memory and what the map view takes of it (cinematic_gl.card), the screens and their
  scaling, the window's and the map view's sizes (on show, resize and a change of screen);
- one line a second: ticks and frames shown (frames shown lagging ticks = the picture on screen stands still),
  the slowest tick, the card's free memory, map textures, and what was on screen;
- every tick longer than LONG_MS, map changes, and each crossfade picture taken (how long, and its size against
  the view's: a smaller picture than the view is the "third of the screen" case).

Nothing here may disturb the replay: every failure is swallowed, and the log stops writing past MAX_BYTES."""

from __future__ import annotations

import platform
import time
from pathlib import Path

LONG_MS = 250              # a tick this long is written on its own
MAX_BYTES = 4 << 20        # the log stops here (a long replay at one line a second is far below)


def log_dir() -> Path:
    from ..config import app_home
    return app_home() / "logs"


class CinemaLog:
    def __init__(self, window):
        self.window = window
        self.file = None
        self.written = 0
        self.second_at = time.perf_counter()
        self.ticks = self.swaps = 0
        self.worst_ms = 0.0
        try:
            folder = log_dir()
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / "cinematic.log"
            if path.exists():
                path.replace(folder / "cinematic.prev.log")
            self.file = open(path, "w", encoding="utf-8", buffering=1)
            self._header()
        except Exception:
            self.file = None

    # -- writing ------------------------------------------------------------------------------------------

    def write(self, text: str) -> None:
        if self.file is None or self.written > MAX_BYTES:
            return
        try:
            line = f"{time.strftime('%H:%M:%S')} {text}\n"
            self.file.write(line)
            self.written += len(line)
        except Exception:
            pass

    def _header(self) -> None:
        from PySide6 import __version__ as pyside
        from PySide6.QtCore import qVersion
        from PySide6.QtGui import QGuiApplication
        from .. import __version__
        from . import cinematic_gl
        w = self.window
        self.write(f"Forever Chronicle {__version__}, Qt {qVersion()} / PySide {pyside}, {platform.platform()}, "
                   f"Python {platform.python_version()}")
        self.write(f"drawing: {'graphics card' if w.view.gpu else 'processor'}; card: {cinematic_gl.card or 'unknown'}")
        primary = QGuiApplication.primaryScreen()
        for screen in QGuiApplication.screens():
            g = screen.geometry()
            self.write(f"screen {screen.name()!r}{' (primary)' if screen is primary else ''}: {g.width()}x{g.height()} "
                       f"at {g.x()},{g.y()}, scaling {screen.devicePixelRatio():g}, {screen.refreshRate():.0f} Hz")

    def sizes(self, why: str) -> None:
        """The window's screen and sizes, and the map view's (logical and device pixels)."""
        try:
            w = self.window
            handle = w.windowHandle()
            screen = handle.screen().name() if handle is not None and handle.screen() is not None else "?"
            port = w.view.viewport()
            dpr = port.devicePixelRatioF()
            self.write(f"{why}: window {w.width()}x{w.height()} on {screen!r}, full screen {w.isFullScreen()}, "
                       f"map view {port.width()}x{port.height()} x {dpr:g} = "
                       f"{round(port.width() * dpr)}x{round(port.height() * dpr)} px")
        except Exception:
            pass

    # -- per frame ----------------------------------------------------------------------------------------

    def tick(self, seconds: float) -> None:
        """A tick of the window's timer, seconds after the one before (before any clamping)."""
        ms = seconds * 1000
        self.ticks += 1
        self.worst_ms = max(self.worst_ms, ms)
        if ms >= LONG_MS:
            self.write(f"long tick {ms:.0f} ms; {self._state()}")
        now = time.perf_counter()
        if now - self.second_at >= 1.0:
            gpu = ""
            if self.window.view.gpu:
                from . import cinematic_gl
                s = cinematic_gl.stats()
                gpu = (f", shown {self.swaps}, textures {s.get('textures', '?')} / {s.get('textures_mb', '?')} MB, "
                       f"card free {s.get('free_mb', '?')} MB")
            self.write(f"ticks {self.ticks}, slowest {self.worst_ms:.0f} ms{gpu}; {self._state()}")
            self.second_at = now
            self.ticks = self.swaps = 0
            self.worst_ms = 0.0

    def swapped(self) -> None:
        """A frame of the map view reached the screen."""
        self.swaps += 1

    def _state(self) -> str:
        """What is on screen (short)."""
        w = self.window
        try:
            parts = [f"t {w.t:.0f}", f"map {w.view_map}", f"x{w.speed}" if hasattr(w, "speed") else ""]
            if getattr(w, "paused", False):
                parts.append("paused")
            for name in ("snapshot", "photo", "title", "credits"):
                widget = getattr(w, name, None)
                if widget is not None and widget.isVisible():
                    parts.append(name)
            if getattr(w, "flying", False):
                parts.append("flight")
            return " ".join(p for p in parts if p)
        except Exception:
            return "?"

    def close(self) -> None:
        self.write("closed")
        try:
            if self.file is not None:
                self.file.close()
        except Exception:
            pass
        self.file = None
