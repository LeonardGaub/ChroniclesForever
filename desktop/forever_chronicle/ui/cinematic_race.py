"""Race mode (docs/Race_Mode.md): two characters over the same level range, side by side on one played-time clock.

- Started on a friend's character (the Kino page's "Rennen", RaceDialog): one of my characters against it, over a
  preset (all shared levels, the last few) or an own range of levels both runs fully cover (domain/race.py).
- The window: a strip at the top with the race clock (played time since the start) and the levels raced; below it
  two halves, mine on the left, each a cinematic replay (ui/cinematic.py, driven) following its own character with
  its own camera. Both open with the character's title; the clock starts once both have dived in.
- The clock runs at the chosen speed (1-4×, as the cinematic's); only while both stand still it runs
  cinematic.STILL_FASTER times faster. Nothing pauses the race: every screenshot goes to that half's side
  columns, deaths and level-ups show their titles while it goes on. A half flying across the world map (a sea
  crossing, a teleport) catches up with the clock after its flight.
- The race ends when the first character reaches the end level; the result screen (RaceResult) names the winner
  and where the other stood, lists the playing time to each level for both, the story counts of the range side by
  side, and both routes on the world map in their class colours.
- Music: the battlegrounds' music from the game (wow/zone_music.pvp_file_ids; the built-in theme until it is
  taken out of the game), effect sounds from both halves.
- Controls (play/pause, speeds, music) appear while the mouse moves. Keys: Space pause/continue (at the end:
  again), 1-4 speed, M music, Esc close.
- Two map views drawn at once: the clock strip sits above them, not over them (a widget changing over an OpenGL
  view makes Qt compose the whole window again; see cinematic_fx.CinemaView).
"""

from __future__ import annotations

import threading
import time

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, QElapsedTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFrame, QGraphicsOpacityEffect, QGridLayout,
                               QHBoxLayout, QLabel, QPushButton, QRadioButton, QScrollArea, QVBoxLayout, QWidget)

from ..domain import credits as journey_credits
from ..domain import maps
from ..domain import race as race_domain
from ..domain.cinematic import Levels, death_spans
from ..domain.race import Race, Runner
from ..domain.route import Route
from ..i18n import format_duration, tr
from ..wow import zone_music
from ..wow.map_art import find_art
from . import journey_art, theme
from .cinematic import BASE_SPEED, CONTROLS_IDLE, GPU_TICK_MS, SPEEDS, STILL_FASTER, CinematicWindow, keep_open
from .cinematic_fx import FADE_SECONDS

STRIP_HEIGHT = 64          # the clock's strip over the two halves
DIVIDER = 2                # the gold line between them
FINISH_SECONDS = 2.5       # real seconds the race stands at the finish before the result shows
MUSIC_CHECK = 1.0          # real seconds between looks whether the battlegrounds' music has come out of the game
CONTROLS_HEIGHT = 52
RESULT_MAP = QSize(720, 480)


def clock_text(seconds: float) -> str:
    """Race time as h:mm:ss."""
    s = int(max(0.0, seconds))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"


# -- building a race -------------------------------------------------------------------------------------------

def runner_dings(ctx, character_id: str) -> dict[int, int]:
    route = Route.cached(ctx.repo, character_id)
    return race_domain.dings(ctx.repo.events(character_id, types=("level_up",), limit=1_000_000), route)


def opponents(ctx, friend_id: str) -> list[tuple[object, list[int]]]:
    """My characters with the levels each shares with the friend's character, most shared levels first (those
    with fewer than two left out: nothing to race)."""
    theirs = runner_dings(ctx, friend_id)
    found = []
    for char in ctx.repo.list_characters():
        if char.is_friend or char.character_id == friend_id:
            continue
        levels = race_domain.common_levels(runner_dings(ctx, char.character_id), theirs)
        if len(levels) >= 2:
            found.append((char, levels))
    found.sort(key=lambda item: -len(item[1]))
    return found


def build_race(ctx, mine: str, friend: str, level_from: int, level_to: int) -> Race | None:
    runners = []
    for character_id in (mine, friend):
        char = ctx.repo.character(character_id)
        route = Route.cached(ctx.repo, character_id)
        events = ctx.repo.events(character_id, types=("level_up",), limit=1_000_000)
        runner = race_domain.make_runner(character_id, char.name if char else "?", char.class_file if char else None,
                                         route, events, level_from, level_to)
        if runner is None:
            return None
        runners.append(runner)
    return Race((runners[0], runners[1]), level_from, level_to)


class RaceDialog(QDialog):
    """Which of my characters races the friend's, over which levels."""

    def __init__(self, parent, ctx, friend_id: str):
        super().__init__(parent)
        self.ctx = ctx
        self.friend_id = friend_id
        friend = ctx.repo.character(friend_id)
        self.friend_name = friend.name if friend else "?"
        self.setWindowTitle(tr("race.dialog_title", name=self.friend_name))
        self.choices = opponents(ctx, friend_id)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        if not self.choices:
            note = QLabel(tr("race.none", name=self.friend_name))
            note.setWordWrap(True)
            layout.addWidget(note)
            buttons = QDialogButtonBox()
            buttons.addButton(tr("race.close"), QDialogButtonBox.ButtonRole.RejectRole)
            buttons.rejected.connect(self.reject)
            layout.addWidget(buttons)
            return
        grid = QGridLayout()
        grid.addWidget(QLabel(tr("race.opponent")), 0, 0)
        self.mine = QComboBox()
        for char, levels in self.choices:
            self.mine.addItem(tr("race.char_levels", name=char.name, level=char.level or "?", n=len(levels)),
                              char.character_id)
        self.mine.currentIndexChanged.connect(self._mine_changed)
        grid.addWidget(self.mine, 0, 1)
        grid.addWidget(QLabel(tr("race.range")), 1, 0, Qt.AlignmentFlag.AlignTop)
        ranges = QVBoxLayout()
        self.preset_buttons: list[tuple[QRadioButton, str]] = []
        for key in ("whole", "last", "custom"):
            button = QRadioButton()
            button.toggled.connect(self._sync)
            ranges.addWidget(button)
            self.preset_buttons.append((button, key))
        custom = QHBoxLayout()
        self.level_from = QComboBox()
        self.level_to = QComboBox()
        self.level_from.currentIndexChanged.connect(self._from_changed)
        custom.addWidget(QLabel(tr("race.from")))
        custom.addWidget(self.level_from)
        custom.addWidget(QLabel(tr("race.to")))
        custom.addWidget(self.level_to)
        custom.addStretch(1)
        ranges.addLayout(custom)
        grid.addLayout(ranges, 1, 1)
        layout.addLayout(grid)
        buttons = QDialogButtonBox()
        self.start_button = buttons.addButton(tr("race.start"), QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(tr("race.cancel"), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._mine_changed()

    def levels(self) -> list[int]:
        return self.choices[self.mine.currentIndex()][1] if self.choices else []

    def _mine_changed(self) -> None:
        levels = self.levels()
        presets = {key: (a, b) for key, a, b in race_domain.presets(levels)}
        for button, key in self.preset_buttons:
            if key == "custom":
                button.setText(tr("race.preset.custom"))
                continue
            span = presets.get(key)
            button.setVisible(span is not None)
            if span:
                button.setText(tr(f"race.preset.{key}", a=span[0], b=span[1]))
        self.presets = presets
        self.level_from.blockSignals(True)
        self.level_from.clear()
        for level in levels[:-1]:
            self.level_from.addItem(str(level), level)
        self.level_from.blockSignals(False)
        self._from_changed()
        self.preset_buttons[0][0].setChecked(True)
        self._sync()

    def _from_changed(self) -> None:
        start = self.level_from.currentData()
        self.level_to.clear()
        for level in race_domain.ranges_to(self.levels(), start if start is not None else 10 ** 9):
            self.level_to.addItem(str(level), level)
        self.level_to.setCurrentIndex(self.level_to.count() - 1)

    def _sync(self) -> None:
        custom = self.preset_buttons[2][0].isChecked()
        self.level_from.setEnabled(custom)
        self.level_to.setEnabled(custom)

    def chosen(self) -> tuple[str, int, int] | None:
        """(my character, from, to)."""
        if not self.choices:
            return None
        mine = self.mine.currentData()
        for button, key in self.preset_buttons:
            if button.isChecked() and key in self.presets:
                return (mine, *self.presets[key])
        a, b = self.level_from.currentData(), self.level_to.currentData()
        return (mine, a, b) if a is not None and b is not None and b > a else None


def start_race(parent, ctx, friend_id: str):
    """Asks for my character and the levels, then opens the race (None if cancelled)."""
    dialog = RaceDialog(parent, ctx, friend_id)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    chosen = dialog.chosen()
    race = build_race(ctx, chosen[0], friend_id, chosen[1], chosen[2]) if chosen else None
    return open_race(ctx, race) if race else None


# -- the window -------------------------------------------------------------------------------------------------

class RaceWindow(QWidget):
    def __init__(self, ctx, race: Race, speed: int = 4):
        super().__init__(None, Qt.WindowType.Window)
        self.setWindowTitle(tr("race.title"))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setStyleSheet(f"RaceWindow {{ background: black; }} QLabel {{ background: transparent; }}")
        self.ctx = ctx
        self.race = race
        self.sound = ctx.sound
        self.speed = speed if speed in SPEEDS else 4
        self.r = 0.0                        # race time: played seconds since the start
        self.paused = False
        self.started = False                # both halves' openings are over
        self.finish_wait: float | None = None   # real seconds since the first one finished
        fonts = ", ".join(f'"{f}"' for f in theme.HEADING_FONTS)

        self.strip = QWidget(self)
        self.strip.setStyleSheet(f"background: black; border-bottom: 1px solid {theme.BORDER};")
        self.clock = QLabel(self.strip)
        self.clock.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.clock.setStyleSheet(f"color: {theme.GOLD}; font-family: {fonts}; font-size: 20pt; border: none;")
        self.sub = QLabel(self.strip)
        self.sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sub.setStyleSheet(f"color: {theme.MUTED}; font-family: {fonts}; font-size: 10pt; border: none;")
        self.levels_text = tr("race.levels", a=race.level_from, b=race.level_to)

        self.panels: list[CinematicWindow] = []
        for runner in race.runners:
            panel = CinematicWindow(ctx, runner.character_id, runner.start, runner.end, self.speed,
                                    ctx.map_colors, driven=True)
            panel.setParent(self, Qt.WindowType.Widget)
            self.panels.append(panel)
        self.divider = QWidget(self)
        self.divider.setStyleSheet(f"background: {theme.GOLD};")

        self.result: RaceResult | None = None
        self._build_controls()
        self.tick_ms = min(p.tick_ms for p in self.panels) if self.panels else GPU_TICK_MS
        self.elapsed = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(self.tick_ms)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self._tick)
        for widget in [self] + [w for p in self.panels for w in (p, p.view, p.view.viewport())]:
            widget.setMouseTracking(True)
            widget.installEventFilter(self)

        # The battlegrounds' music, taken out of the game in the background the first time.
        self.music_files = zone_music.pvp_file_ids()
        self.music_now: tuple | None = None
        self.music_check = 0.0
        if zone_music.missing(self.music_files) and ctx.client():
            threading.Thread(target=zone_music.extract_missing, args=(ctx.client(), self.music_files),
                             daemon=True).start()
        self._update_clock()

    # -- layout and controls -----------------------------------------------------------------

    def _build_controls(self) -> None:
        self.controls = QWidget(self)
        self.controls.setObjectName("controls")
        self.controls.setStyleSheet(
            f"#controls {{ background: rgba(0,0,0,200); border-top: 1px solid {theme.BORDER}; }}"
            f"QPushButton {{ background: rgba(255,255,255,18); color: {theme.TEXT}; border: 1px solid {theme.BORDER};"
            "border-radius: 3px; padding: 4px 10px; font-size: 11pt; }"
            f"QPushButton:checked {{ color: {theme.GOLD}; border-color: {theme.GOLD}; }}"
            "QPushButton, QPushButton:hover, QPushButton:pressed, QPushButton:checked { border-image: none; }"
            f"QLabel {{ color: {theme.MUTED}; font-size: 10pt; }}")
        row = QHBoxLayout(self.controls)
        row.setContentsMargins(16, 8, 16, 8)
        row.setSpacing(6)
        self.play_button = QPushButton()
        self.play_button.setFixedWidth(44)
        self.play_button.clicked.connect(self.toggle_pause)
        row.addWidget(self.play_button)
        self.speed_buttons = []
        for speed in SPEEDS:
            button = QPushButton(f"{speed}×")
            button.setCheckable(True)
            button.clicked.connect(lambda _=False, s=speed: self.set_speed(s))
            row.addWidget(button)
            self.speed_buttons.append((speed, button))
        self.music_button = QPushButton("♪")
        self.music_button.setCheckable(True)
        self.music_button.setFixedWidth(40)
        self.music_button.clicked.connect(self.toggle_music)
        row.addWidget(self.music_button)
        row.addStretch(1)
        row.addWidget(QLabel(tr("race.hint")))
        for button in [self.play_button, self.music_button] + [b for _, b in self.speed_buttons]:
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.controls_effect = QGraphicsOpacityEffect(self.controls)
        self.controls_effect.setOpacity(0.0)
        self.controls.setGraphicsEffect(self.controls_effect)
        self.controls_idle = CONTROLS_IDLE + FADE_SECONDS
        self.controls.hide()
        self._sync_controls()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._layout()

    def _layout(self) -> None:
        w, h = self.width(), self.height()
        self.strip.setGeometry(0, 0, w, STRIP_HEIGHT)
        self.clock.setGeometry(0, 4, w, STRIP_HEIGHT - 26)
        self.sub.setGeometry(0, STRIP_HEIGHT - 24, w, 18)
        half = (w - DIVIDER) // 2
        body = h - STRIP_HEIGHT
        if len(self.panels) == 2:
            self.panels[0].setGeometry(0, STRIP_HEIGHT, half, body)
            self.panels[1].setGeometry(half + DIVIDER, STRIP_HEIGHT, w - half - DIVIDER, body)
        self.divider.setGeometry(half, STRIP_HEIGHT, DIVIDER, body)
        self.controls.setGeometry(0, h - CONTROLS_HEIGHT, w, CONTROLS_HEIGHT)
        if self.result is not None:
            self.result.setGeometry(self.rect())

    def _sync_controls(self) -> None:
        playing = not self.paused and self.result is None
        self.play_button.setText("❚❚" if playing else "▶")
        for speed, button in self.speed_buttons:
            button.setChecked(speed == self.speed)
        self.music_button.setChecked(self.sound.config.music)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.MouseMove:
            self.wake_controls()
        return False

    def wake_controls(self) -> None:
        self.controls_idle = 0.0
        if not self.controls.isVisible():
            self.controls.show()
            self.controls.raise_()
            self.unsetCursor()

    def _age_controls(self, dt: float) -> None:
        if self.controls.isVisible() and self.controls.underMouse():
            self.controls_idle = 0.0
        self.controls_idle += dt
        if not self.controls.isVisible():
            return
        if self.controls_idle < CONTROLS_IDLE:
            opacity = min(1.0, self.controls_effect.opacity() + dt / FADE_SECONDS * 2)
        else:
            opacity = max(0.0, 1 - (self.controls_idle - CONTROLS_IDLE) / FADE_SECONDS)
        self.controls_effect.setOpacity(opacity)
        if opacity <= 0.0:
            self.controls.hide()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.close()
            return
        self.wake_controls()
        if key == Qt.Key.Key_Space:
            self.toggle_pause()
        elif Qt.Key.Key_1 <= key <= Qt.Key.Key_4:
            self.set_speed(SPEEDS[key - Qt.Key.Key_1])
        elif key == Qt.Key.Key_M:
            self.toggle_music()
        else:
            super().keyPressEvent(event)

    def toggle_pause(self) -> None:
        if self.result is not None:
            self.restart()
            return
        self.paused = not self.paused
        self._sync_controls()

    def set_speed(self, speed: int) -> None:
        self.speed = speed
        for panel in self.panels:
            panel.speed = speed             # (its marker's and flights' animations)
        self._sync_controls()

    def toggle_music(self) -> None:
        config = self.sound.config
        config.music = not config.music
        config.save()
        if config.music:
            self._start_music()
        else:
            self.sound.music.stop()
        self._sync_controls()

    def _music_paths(self) -> tuple | None:
        found = tuple(zone_music.paths(self.music_files))
        return found or None

    def _start_music(self) -> None:
        self.music_now = self._music_paths()
        self.sound.music.start(tracks=list(self.music_now) if self.music_now else None)

    def _update_music(self, dt: float) -> None:
        """Changes from the built-in theme to the battlegrounds' music once its files are there."""
        self.music_check += dt
        if self.music_check < MUSIC_CHECK or not self.sound.music.active:
            return
        self.music_check = 0.0
        wanted = self._music_paths()
        if wanted and wanted != self.music_now:
            self.music_now = wanted
            self.sound.music.play(list(wanted))

    # -- lifecycle -------------------------------------------------------------------------

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._layout()
        if not self.timer.isActive() and not self.elapsed.isValid():
            self.elapsed.start()
            self.timer.start()
            self._start_music()

    def closeEvent(self, event) -> None:
        self.timer.stop()
        self.sound.music.stop()
        for panel in self.panels:
            panel.close()                   # (releases its route's large pictures)
        super().closeEvent(event)

    def restart(self) -> None:
        """The race again from the start line."""
        if self.result is not None:
            self.result.hide()
            self.result.deleteLater()
            self.result = None
        self.r = 0.0
        self.finish_wait = None
        self.paused = False
        for panel, runner in zip(self.panels, self.race.runners):
            panel.race_target = float(runner.start)
            panel.seek(runner.start)
        self._update_clock()
        self._sync_controls()

    # -- the race ---------------------------------------------------------------------------

    def _tick(self) -> None:
        dt = min(0.1, self.elapsed.restart() / 1000)
        self.advance(dt)

    def advance(self, dt: float) -> None:
        """One step of real time dt: the race clock, then each half up to its moment."""
        self._age_controls(dt)
        self._update_music(dt)
        if self.result is not None:
            return
        if not self.started:
            self.started = all(p.intro is None for p in self.panels)
        if self.started and not self.paused and self.finish_wait is None:
            factor = STILL_FASTER if self.both_still() else 1.0
            self.r = min(self.race.length, self.r + self.speed * BASE_SPEED * dt * factor)
            if self.r >= self.race.length:
                self.finish_wait = 0.0
        for panel, runner in zip(self.panels, self.race.runners):
            panel.race_target = runner.time_at(self.r)
            panel.tick_at = time.perf_counter()
            panel.advance(dt)
        self._update_clock()
        if self.finish_wait is not None:
            self.finish_wait += dt
            if self.finish_wait >= FINISH_SECONDS:
                self._show_result()

    def both_still(self) -> bool:
        """Both characters stand still at the race clock's moment (the clock runs faster then)."""
        return all(p._still_at(p.t) is not None for p in self.panels)

    def _update_clock(self) -> None:
        text = clock_text(self.r)
        if text != self.clock.text():
            self.clock.setText(text)
        sub = self.levels_text
        if self.started and not self.paused and self.finish_wait is None and self.both_still():
            sub += "   ·   " + tr("race.both_still", factor=STILL_FASTER)
        if sub != self.sub.text():
            self.sub.setText(sub)

    def _show_result(self) -> None:
        self.result = RaceResult(self, self.ctx, self.race, self.r)
        self.result.again.clicked.connect(self.restart)
        self.result.close_button.clicked.connect(self.close)
        self.result.setGeometry(self.rect())
        self.result.show()
        self.result.raise_()
        self.controls.raise_()
        self._sync_controls()


# -- the result --------------------------------------------------------------------------------------------------

def _main_view(runner: Runner) -> int | None:
    """The map the runner spent most of the range on (its points' count)."""
    counts: dict[int, int] = {}
    for p in runner.route.points_in(runner.start, runner.end):
        view = runner.route.view_for(p)
        if view is not None and p.instance_id is None:
            counts[view] = counts.get(view, 0) + 1
    return max(counts, key=counts.get) if counts else None


def routes_picture(race: Race, size: QSize) -> QPixmap | None:
    """Both runs of the range on the world map, each in its class colour. A range spent where the world map shows
    nothing (Forever's islands in the sky) is drawn on the first runner's main map instead."""
    W, H = maps.ART_WIDTH, maps.ART_HEIGHT
    areas = [journey_art.bounds(r.route, r.start, r.end) for r in race.runners]
    areas = [a for a in areas if a is not None]
    if areas:
        area = areas[0]
        for other in areas[1:]:
            area = area.united(other)
        f = journey_art.frame(area, size)
        image = journey_art.background(f)
        view = maps.WORLD
        to_screen = lambda x, y: f.to_screen(x * W, y * H)   # noqa: E731
    else:
        view = _main_view(race.runners[0])
        art = find_art(view)
        if view is None or art is None:
            return None
        image = QImage(size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(QColor(theme.BG))
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(QRectF(0, 0, size.width(), size.height()), QImage(str(art)))
        p.fillRect(QRectF(0, 0, size.width(), size.height()), QColor(10, 8, 6, 120))
        p.end()
        to_screen = lambda x, y: QPointF(x * size.width(), y * size.height())   # noqa: E731
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    # Mine wide underneath, the friend's narrower on top: where both walked the same paths, both still show.
    for runner, line in zip(race.runners, (4.2, 2.0)):
        color = QColor(theme.class_color(runner.class_file))
        for seg in runner.route.segments(view, runner.start, runner.end):
            pts = [to_screen(x, y) for _, x, y in seg.points]
            if len(pts) < 2:
                continue
            path = QPainterPath(pts[0])
            for p in pts[1:]:
                path.lineTo(p)
            for width, c in ((line + 3, QColor(15, 9, 3, 170)), (line, color)):
                pen = QPen(c, width)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                if seg.taxi:
                    pen.setStyle(Qt.PenStyle.DashLine)
                painter.setPen(pen)
                painter.drawPath(path)
    painter.setPen(QPen(QColor(theme.BORDER), 1))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(QRectF(0.5, 0.5, size.width() - 1, size.height() - 1))
    painter.end()
    return QPixmap.fromImage(image)


def story(ctx, runner: Runner) -> journey_credits.Journey:
    """What the runner's range adds up to (the end credits' numbers)."""
    events = ctx.repo.events(runner.character_id, limit=1_000_000)
    deaths = death_spans(events, runner.route)
    return journey_credits.journey(runner.route, events, Levels(events), runner.start, runner.end, deaths)


class RaceResult(QWidget):
    """Over the race at its end: the winner, where the other stood, the story counts side by side, the playing
    time to each level for both, and both routes on the world map."""

    def __init__(self, parent: QWidget, ctx, race: Race, r: float):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        fonts = ", ".join(f'"{f}"' for f in theme.HEADING_FONTS)
        self.setStyleSheet(
            f"RaceResult {{ background: rgba(8,6,4,235); }} QLabel {{ background: transparent; color: {theme.TEXT}; }}"
            f"QLabel#Big {{ color: {theme.GOLD}; font-family: {fonts}; font-size: 30pt; }}"
            f"QLabel#Sub {{ color: {theme.MUTED}; font-family: {fonts}; font-size: 12pt; }}"
            f"QLabel#Head {{ color: {theme.GOLD}; font-family: {fonts}; font-size: 12pt; }}"
            f"QLabel#Name {{ font-family: {fonts}; font-size: 16pt; }}"
            f"QLabel#Cell {{ font-size: 11pt; }}"
            f"QLabel#Best {{ color: {theme.GOLD}; font-size: 11pt; font-weight: bold; }}")
        root = QVBoxLayout(self)
        root.setContentsMargins(48, 36, 48, 28)
        root.setSpacing(14)
        winner = race.winner()
        a, b = race.runners
        big = QLabel(tr("race.tie") if winner is None else tr("race.wins", name=race.runners[winner].name))
        big.setObjectName("Big")
        big.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(big)
        sub = QLabel(f"{tr('race.levels', a=race.level_from, b=race.level_to)}   ·   {clock_text(race.length)}")
        sub.setObjectName("Sub")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        root.addWidget(sub)

        body = QHBoxLayout()
        body.setSpacing(28)
        self.map = QLabel()
        self.map.setAlignment(Qt.AlignmentFlag.AlignCenter)
        picture = routes_picture(race, RESULT_MAP)
        if picture is not None:
            self.map.setPixmap(picture)
        body.addWidget(self.map, 3)

        side = QVBoxLayout()
        side.setSpacing(10)
        grid = QGridLayout()
        grid.setHorizontalSpacing(24)
        grid.setVerticalSpacing(6)
        stories = [story(ctx, runner) for runner in race.runners]
        for col, (runner, j) in enumerate(zip(race.runners, stories), start=1):
            name = QLabel(runner.name)
            name.setObjectName("Name")
            name.setStyleSheet(f"color: {theme.class_color(runner.class_file)};")
            grid.addWidget(name, 0, col, Qt.AlignmentFlag.AlignCenter)
            if runner.total <= r + 0.5:
                done = tr("race.finished", level=race.level_to, time=clock_text(runner.total))
            else:
                level, share = runner.standing(r, race.levels())
                done = tr("race.standing", level=level, percent=int(share * 100)) + "\n" + tr(
                    "race.behind", time=format_duration(runner.total - r))
            status = QLabel(done)
            status.setObjectName("Cell")
            status.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(status, 1, col, Qt.AlignmentFlag.AlignCenter)
        rows = [(tr("race.deaths"), [j.deaths for j in stories], min),
                (tr("race.quests"), [j.counts["quest_completed"] for j in stories], max),
                (tr("race.dungeons"), [len(j.dungeons) for j in stories], max),
                (tr("race.zones"), [len(j.zones) for j in stories], max)]
        for i, (label, values, best) in enumerate(rows, start=2):
            head = QLabel(label)
            head.setObjectName("Head")
            grid.addWidget(head, i, 0)
            self._cells(grid, i, values, best)
        side.addLayout(grid)

        heading = QLabel(tr("race.splits"))
        heading.setObjectName("Head")
        side.addWidget(heading)
        table = QWidget()
        splits = QGridLayout(table)
        splits.setHorizontalSpacing(24)
        splits.setVerticalSpacing(2)
        splits.setContentsMargins(0, 0, 12, 0)
        for col, text in enumerate((tr("race.level_col"), a.name, b.name)):
            cell = QLabel(text)
            cell.setObjectName("Head")
            splits.addWidget(cell, 0, col, Qt.AlignmentFlag.AlignCenter)
        rows_done = race.splits()
        for i, (level, ta, tb) in enumerate(rows_done, start=1):
            cell = QLabel(str(level))
            cell.setObjectName("Cell")
            splits.addWidget(cell, i, 0, Qt.AlignmentFlag.AlignCenter)
            self._cells(splits, i, [ta, tb], min, clock_text, start=1)
        splits.setRowStretch(len(rows_done) + 1, 1)      # rows at the top, close together
        scroll = QScrollArea()
        scroll.setWidget(table)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        side.addWidget(scroll, 1)
        body.addLayout(side, 2)
        root.addLayout(body, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.again = QPushButton(tr("race.again"))
        self.close_button = QPushButton(tr("race.close"))
        for button in (self.again, self.close_button):
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            buttons.addWidget(button)
        buttons.addStretch(1)
        root.addLayout(buttons)

    @staticmethod
    def _cells(grid: QGridLayout, row: int, values: list, best, text=str, start: int = 1) -> None:
        """A row's values, the better one in gold (none when equal or unknown)."""
        known = [v for v in values if v is not None]
        top = best(known) if len(known) == 2 and known[0] != known[1] else None
        for col, value in enumerate(values, start=start):
            cell = QLabel("–" if value is None else text(value))
            cell.setObjectName("Best" if top is not None and value == top else "Cell")
            grid.addWidget(cell, row, col, Qt.AlignmentFlag.AlignCenter)


def open_race(ctx, race: Race, speed: int = 4) -> RaceWindow:
    window = keep_open(RaceWindow(ctx, race, speed))
    window.showFullScreen()
    return window
