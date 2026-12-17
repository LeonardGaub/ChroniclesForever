"""Cinematic mode: a full-screen replay of the selected time range on the map.

- Opening: the replay starts over the whole map under the character's title (name, level, race, class) and the
  camera dives straight to where it begins; a jump on the timeline skips it.
- The route is painted up to the current moment: older parts thin and dim, the last 15 minutes brighter
  towards the marker, the newest minutes glowing; flight paths dashed with moving dashes. Its colours follow
  the choice in the settings (by level, by session, one colour), as in the addon (domain/route_colors.py).
- The marker shows the player in the class colour with an arrow in the direction of travel, a gryphon on flight
  paths and a portal inside dungeons. Each event leaves a pin on the map; screenshots leave a small polaroid.
- The camera follows the player calmly and zooms a little on its own: out on flight paths and fast stretches, in
  when a moment is close or the player stands still. On a zone change the new map fades in from black. A trip to
  the other continent (boat, zeppelin) is shown on the world map: the camera pulls back from the old zone, the
  player crosses the sea on a dashed arc, and the camera dives into the new zone.
  A vignette and letterbox bars frame the picture; the top bar names the character, the zone and the moment,
  the bottom bar holds the game's experience bar (ui/cinematic_hud.py).
- Events slide in as achievement alerts and flash a burst on the map (profession ranks too); level-ups get a large
  title. Quests are too many for alerts: where one was handed in, the game's yellow question mark pops up over the
  marker and rises away (several at once one after the other). The visual pieces are in ui/cinematic_fx.py.
- Screenshots: the big ones (domain/cinematic.is_big: the kinds chosen in the settings, option "cine_big_shots",
  level-ups by default) slow the replay down and pause it; the picture flies out from the marker as a large
  polaroid under an achievement banner (a level-up's waits until its title has been seen). All others play
  while the replay goes on, in two columns over the left and right edges of the map: each flashes where it was
  taken and flies from there to the top of a column under a small achievement banner; the ones before go under
  it (up to five a column), older ones fall off, and pictures fade after a while. A burst of them lands
  SIDE_GAP apart. The camera keeps the marker away from a column while pictures stand there, and the alerts
  drop in at the top centre between them. A click on a side picture pauses and shows it large (click or Space
  goes on).
- Deaths: the replay slows down before one and holds a moment on a dark red title while the world turns grey
  (the game's spirit world). The body is a headstone; after the release the ghost is a pale wisp and the corpse
  run a pale dotted line. Back at the body the colour returns with rising light.
- Teleports (hearthstone, portals; domain/cinematic.teleports) fly: an arcane swirl where the player vanishes, the
  camera pulls back, a comet crosses the world map on a dotted arc and the camera dives in at the destination.
  The ghost's release to the graveyard flies the same way as a pale wisp.
- Islands in the sky (maps.SKY_ISLANDS, Zephras Isle): the game places them nowhere on the world
  map, so trips there go through the clouds instead of across it. The player rises while the camera pulls back
  and clouds close in from the edges to the middle (a portal up starts with the arcane swirl); under the closed
  clouds the map changes, then they part from the middle outward over the destination while the camera and
  the player come down (ui/cinematic_fx.py CloudCover).
- Time of day (domain/daylight.py, option "cine_daylight"): the map is tinted by the recorded local time: a pink
  dawn, an orange dusk and a cold blue night.
- End credits (ui/cinematic_credits.py, option "cine_credits"): at the end the camera pulls back over the whole
  route, the map dims, the music changes to the chosen theme and credits roll with what the journey added up to
  (domain/credits.py) while the screenshots drift by.
- Breaks without route points (logouts, long pauses) are skipped. The replay slows down shortly before each
  screenshot it pauses for and gets back to speed afterwards. Standstills (AFK, waiting) play normally, much
  faster or are skipped (option; the moments inside them are still shown).
- Music: the adventure music from the game (wow/zone_music.py: one outdoor theme after another, every other one
  from the character's people's lands, the next at the level-up that begins a new chapter), or the music chosen
  in the settings (option "cine_music").
- Controls (play/pause, speeds, standstills, music, video export, a timeline with marks for events and
  screenshots) appear while the mouse moves and fade out after a moment without movement; the mouse pointer
  hides with them.
- Keys: Space pause/continue (at the end: start again), 1-4 speed, Right: next moment, Left: 5 minutes back,
  S: standstills, M: music on/off, Esc: close.
- Sound (ui/sound.py): music fades in with the window and out when it closes; level-ups play a fanfare (the music
  ducks under it), screenshots a shutter, alerts a chime (achievements and discoveries their own sound), deaths a
  bell, coming back to life the resurrection and teleports their sound; the game's own sounds where taken.
- Ambience (option "cine_ambience"): under the music, the game's ambience of the zone or dungeon the player is in,
  by day or night. A place's ambience plays only once the replay has stayed there AMBIENCE_SETTLE seconds, so
  passing through zones quickly keeps the one playing; the change is a slow crossfade.
- Flight paths: at take-off the faction's mount calls (gryphon or wind rider) and its wings beat with the marker's
  (softer after the first beats); the wind rises under the ambience while flying and dies away after landing,
  where a glide is heard after a longer flight. A short flight (a hop of a minute or two) is one call and one gust:
  the wind blows at least WIND_HOLD seconds and the landing is left out; connecting flights call once.
  Every flight is flown at one steady speed along its course, FLIGHT_SPEED world map pixels a second at 4×,
  twice as fast at 8×, half as fast at 2×: a long flight takes longer than a short hop, however the game
  recorded its points. Only big screenshots and deaths slow it down; its zones do not count as visits.
- The video export (ui/cinematic_export.py) runs the same window off screen, frame by frame.
- Opening it (the Kino page, the home screen, the Chronik) fades the window in from black (option "ui_motion").
"""

from __future__ import annotations

import bisect
import dataclasses
import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QElapsedTimer, QEvent, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen, QPixmap, QRegion
from PySide6.QtWidgets import (QGraphicsOpacityEffect, QGraphicsPathItem, QGraphicsScene, QGraphicsView, QHBoxLayout,
                               QLabel, QPushButton, QToolTip, QWidget)

from ..domain import credits as journey_credits
from ..domain import daylight, maps
from ..domain.cinematic import (GAP_SKIP, Companions, Cue, Death, Levels, Teleport, build_cues, CUE_EVENT_TYPES,
                                big_kinds, death_spans, is_big, match_spans, played_time, still_spans, teleports)
from ..domain import event_types
from ..domain.experience import Experience
from ..domain.route import Route, Timeline
from ..domain.route_colors import RouteColors, zone_colors
from ..i18n import format_datetime, format_duration, tr
from ..wow import game_sounds, zone_music
from ..wow.map_art import find_art
from . import cinematic_gl, icons, motion, theme, world_art
from .world_art import WorldArt
from .cinematic_credits import CreditsOverlay
from .cinematic_hud import XpBar
from .cinematic_log import CinemaLog
from .cinematic_fx import (ARCANE_COLOR, FADE_SECONDS, GHOST_COLOR, AchievementToast, CinemaFrame, CinemaView,
                           CloudCover, CompanionItem, LEFT, MarkerItem, PhotoOverlay, Pin, PinsItem, RIGHT, RouteItem,
                           SideShots, SIDE_WIDTH, SkyItem, TitleCard, clamp,
                           ease_in, ease_in_out, ease_out, geo_mix, lerp_point, scatter, smooth, with_alpha)
from .image_loader import ImageLoader
from .screenshots import file_exists, load_thumbnail

W, H = maps.ART_WIDTH, maps.ART_HEIGHT
TICK_MS = 33              # drawn by the processor (the video export, without OpenGL) ...
GPU_TICK_MS = 16          # ... and by the graphics card (ui/cinematic_gl.py): the screen's 60 frames a second
IDLE_MARGIN = 0.004        # seconds before the next tick that the route stops drawing ahead
PREPARE_AHEAD = 1.5        # real seconds before a teleport that its flight's route layers are drawn ahead
COARSE_STEP = 3.5          # ... with a coarse one each this factor of zoom on the way (under cinematic_fx.RUSH_BLOWUP)
COARSE_BASE = 2.5          # ... from the whole map's layer's scale (cinematic_fx.WORLD_LAYER_SCALE) up
BASE_SPEED = 60            # game seconds per real second at 1x
OPEN_FADE_MS = 650         # the window fading in when opened
SPEEDS = (1, 2, 4, 10)
ZOOM = 2.4                 # camera zoom relative to the whole map
FOLLOW_SECONDS = 0.45      # time constant of the camera following the marker
KEEP_INSIDE = 0.3          # the marker stays within this share of the picture's width/height from its centre
ZOOM_OUT_TAXI = 0.78       # dynamic zoom (share of ZOOM): on flight paths ...
ZOOM_OUT_FAST = 0.87       # ... at most this far out while the marker races across the picture ...
ZOOM_IN_CLOSE = 1.07       # ... and a little in when a moment is close, or while standing still or dead
ZOOM_SECONDS = 2.6         # time constant of zoom changes: slow, so the picture stays calm ...
ZOOM_OUT_SECONDS = 1.8     # ... a little quicker zooming out, so a flight is soon seen from higher up
FAST_FROM, FAST_TO = 0.12, 0.45   # marker speed (picture widths per second) where zooming out begins / is full
CALM_SPEED = 10            # from this speed (×) the camera is calmer: the zoom holds at ZOOM_OUT_FAST (but on
CALM_SLOWER = 2.0          # flights, standstills and deaths), changes this many times slower, and a city's frame
CALM_FRAME = 36.0          # is at least this wide (world units; cities are 21-31, zones 60-230; wider shows the
                           # coarse world art around a city)
CLOSE_SECONDS = 2.5        # real seconds before a moment in which the camera moves in
STILL_MODES = ("normal", "fast", "skip")
STILL_FASTER = 8           # standstills run this many times faster in "fast" mode
STILL_NOTE = 2.4           # seconds a skipped standstill is named
DEATH_SECONDS = 3.2        # the death title
COMPANION_SLACK = 120      # a companion is shown only while their route has a point this close in time
DEATH_HOLD = 1.4           # real seconds the replay holds at a death
GREY_IN, GREY_OUT = 0.9, 1.6   # seconds for the colour to drain at a death and to return on coming back
TOAST_SECONDS = 4.0
LEVEL_SECONDS = 3.6
LEVEL_HOLD = 2.8           # a screenshot right after a level-up waits this long into the level-up title
LEVEL_DUCK = 3.8           # seconds the music stays lowered under the level-up fanfare
PHOTO_SECONDS = 5.5
MAX_TOASTS = 3
CONTROLS_IDLE = 2.5        # seconds without mouse movement before the controls fade out
CONTROLS_HEIGHT = 58
SLOW_SECONDS = 1.5         # real seconds before a big screenshot (or a death) in which the replay slows down
SLOW_MIN = 0.2             # share of the speed right before it
RAMP_SECONDS = 1.0         # real seconds to get back to speed after it
# Screenshots in the columns at the sides (ui/cinematic_fx.py SideShots).
SIDE_GAP = 1.5             # real seconds at least between two pictures landing (a burst of them waits its turn)
SIDE_KEEP_INSIDE = 0.12    # the marker stays this close to the middle (share of the width) towards a column
SIDE_KEEP_SECONDS = 0.8    # time constant of the camera making room for a column
ZONE_SECONDS = 2.0         # real seconds a zone stays on screen at least: the replay slows down through short
ZONE_MIN_SPEED = 1         # visits, but never below this speed (×), and not for visits shorter than ZONE_BLIP
ZONE_BLIP = 30             # game seconds; a step into a zone and back is part of the visit around it
ZONE_AHEAD = 0.6           # real seconds of look-ahead, so the replay is slow already when the next zone comes
ZONE_EASE_IN, ZONE_EASE_OUT = 0.25, 0.9   # time constants of slowing down for a short visit / speeding up after
FLIGHT_SPEED = 40.0        # world map pixels per real second a flight path covers at FLIGHT_AT× (scales with the
FLIGHT_AT = 4              # chosen speed); a flight the world map cannot measure takes FLIGHT_SECONDS there
FLIGHT_SECONDS = 3.0
DEATH_COLOR = QColor("#ff3333")
# Trips to the other continent (boat, zeppelin, portal), shown on the world map.
VOYAGE_OUT, VOYAGE_TRAVEL, VOYAGE_IN = 1.0, 1.8, 1.0   # out to the world map, across the sea, into the zone
VOYAGE_GAP = 10 * 60       # a continent change after a longer break fades in from black instead
CROSS_SECONDS = 0.4        # crossfade from the last picture to the new place (a cut)
VOYAGE_LINE = QColor(232, 226, 208, 220)
# The seamless world map (ui/world_art.py): one picture of every zone. Places it does not show (Forever's islands
# in the sky) keep their own map; so does every place if the world art is missing.
FRAME_SECONDS = 3.0        # time constant of the view following the size of the zone the player is in
CUT_JUMP = 0.5             # a step longer than this share of the picture's width cuts (crossfade): a break
# Flights on the seamless map: (out, across, in) seconds and the arc's bulge (share of the distance) per kind.
FLIGHTS = {"sea": (VOYAGE_OUT, VOYAGE_TRAVEL, VOYAGE_IN, 0.3), "teleport": (0.75, 0.9, 0.85, 0.2),
           "spirit": (0.6, 0.8, 0.7, 0.15)}
FLIGHT_MARGIN = 1.5        # a teleport's flight shows both ends with this much room
# Trips to and from an island in the sky (maps.SKY_ISLANDS), through the clouds.
SKY_RISE, SKY_FALL = 1.1, 1.8   # real seconds: up into the clouds, down out of them over the destination
SKY_HOLD = 0.25            # real seconds the closed clouds stay over the new map before they part
SKY_LIFT = 0.16            # share of the picture's height the player rises and comes down through
SKY_HIGH = 0.4             # the camera comes down from this share of its scale over the destination
SKY_MARKER = 1.8           # the marker's size high up (it shrinks as the player comes down)
LIGHT_SECONDS = 1.2        # time constant of the light following the time of day
OUTRO_SECONDS = 5.0        # the camera pulling back over the whole route at the end
CREDITS_MUSIC = (4.0, 3.5)   # seconds the adventure music fades out and the credits' theme in
OUTRO_MARGIN = 1.3
INTRO_HOLD = 1.2           # real seconds the opening shows the whole map under the character's title ...
INTRO_DIVE = 2.4           # ... and the camera then takes to dive to where the replay starts
# Sound beds and flight sounds (ui/sound.py).
AMBIENCE_SETTLE = 2.5      # real seconds a place's ambience must be wanted before it plays (quick passes keep the old)
AMBIENCE_UNDER_WIND = 0.35  # the ambience's share while the wind blows
WIND_HOLD = 1.6            # real seconds the wind blows at least: a short flight is one gust
CALL_GAP = 6.0             # real seconds after a landing in which a take-off is not called again (connecting flights)
LAND_AFTER = 2.0           # real seconds a flight lasts at least before its landing is heard


@dataclass
class _FlightPath:
    """A flight on flight paths, from its first taxi point to the first point after landing: the distance flown
    (world map pixels) at each time the route changes its course, so the replay can fly it at one speed whatever
    the recorded points' spacing."""
    times: list[float]
    distances: list[float]      # rising (equal while the route holds a point)

    @property
    def begin(self) -> float:
        return self.times[0]

    @property
    def end(self) -> float:
        return self.times[-1]

    @property
    def length(self) -> float:
        return self.distances[-1]

    def distance_at(self, t: float) -> float:
        i = min(max(0, bisect.bisect_right(self.times, t) - 1), len(self.times) - 2)
        a, b = self.times[i], self.times[i + 1]
        f = clamp((t - a) / (b - a)) if b > a else 1.0
        return self.distances[i] + (self.distances[i + 1] - self.distances[i]) * f

    def time_at(self, d: float) -> float:
        """The time the flight has come d far (the latest one, so holds on a point are passed at once)."""
        i = bisect.bisect_right(self.distances, d) - 1
        if i < 0:
            return self.begin
        if i >= len(self.times) - 1:
            return self.end
        d0, d1 = self.distances[i], self.distances[i + 1]
        return self.times[i] + (self.times[i + 1] - self.times[i]) * (d - d0) / (d1 - d0)


@dataclass
class _Voyage:
    """A flight on the seamless world map (a trip to the other continent, a teleport, the ghost's release): out
    from the old zone until both ends are in view, the player crossing on an arc, into the new zone."""
    to_view: int
    start: QPointF              # camera centre: where the old zone's view is ...
    over_center: QPointF        # ... both ends ...
    end: QPointF                # ... where the new zone's view will be
    start_scale: float
    over_scale: float
    end_scale: float
    origin: QPointF             # the player before the trip ...
    target: QPointF             # ... and after
    line: QGraphicsPathItem | None = None
    age: float = 0.0
    kind: str = "sea"           # a key of FLIGHTS: the sea crossing, a teleport, the ghost's release

    @property
    def out(self) -> float:
        return FLIGHTS[self.kind][0]

    @property
    def across(self) -> float:
        return FLIGHTS[self.kind][1]

    @property
    def life(self) -> float:
        return sum(FLIGHTS[self.kind][:3])

    def camera(self) -> tuple[float, QPointF]:
        """(scale, centre) at the current age; scales change geometrically so the zoom feels even."""
        # Close to a zone the camera stays on its view (it leaves late and arrives early), so the coarse maps
        # around the zone are only seen from afar.
        if self.age < self.out:
            f = self.age / self.out
            return (geo_mix(self.start_scale, self.over_scale, ease_in_out(f)),
                    lerp_point(self.start, self.over_center, ease_in_out((f - 0.35) / 0.65)))
        if self.age < self.out + self.across:
            return self.over_scale, self.over_center
        f = (self.age - self.out - self.across) / (self.life - self.out - self.across)
        return (geo_mix(self.over_scale, self.end_scale, ease_in_out(f)),
                lerp_point(self.over_center, self.end, ease_in_out(f / 0.65)))

    def travelled(self) -> float:
        return ease_in_out((self.age - self.out) / self.across)

    def arc(self, f: float) -> QPointF:
        """A point of the crossing (0: start, 1: arrival), on an arc bulging northwards like a ship's course."""
        a, b = self.origin, self.target
        lift = math.hypot(b.x() - a.x(), b.y() - a.y()) * FLIGHTS[self.kind][3]
        c = QPointF((a.x() + b.x()) / 2, min(a.y(), b.y()) - lift)
        u = 1 - f
        return QPointF(u * u * a.x() + 2 * u * f * c.x() + f * f * b.x(),
                       u * u * a.y() + 2 * u * f * c.y() + f * f * b.y())

    def marker(self) -> QPointF:
        return self.arc(self.travelled())

    def update_line(self) -> None:
        """Draws the crossing so far."""
        if self.line is not None:
            f = self.travelled()
            path = QPainterPath(self.origin)
            for k in range(1, 41):
                path.lineTo(self.arc(f * k / 40))
            self.line.setPath(path)


@dataclass
class _SkyTrip:
    """A trip to or from an island in the sky (maps.SKY_ISLANDS): the player rises into the clouds while the
    camera pulls back, the map changes under the closed clouds, and they part over the destination while the
    camera comes down and the player with it. The island needs no place on the world map."""
    to_view: int
    portal: bool                # up to the island through a portal (else flying down from it)
    origin: QPointF             # the player before the trip, on the old map
    start: QPointF              # the camera's centre and scale before the trip
    start_scale: float
    target: QPointF | None = None   # the player after the trip, once the new map is shown
    end: QPointF | None = None      # the camera's centre and scale there
    end_scale: float = 1.0
    age: float = 0.0


class TimelineBar(QWidget):
    """The replay's timeline, as the addon's map slider: a band per zone (dark in dungeons), collapsed breaks
    (dark marks), coloured marks for events and white ones for screenshots; a thin gold line shows the played
    part. Click or drag to jump; hovering names the event, or the zone and moment under the cursor."""

    MARGIN = 10

    def __init__(self, on_seek, zone_name=None):
        super().__init__()
        self.on_seek = on_seek
        self.zone_name = zone_name      # (map_id, instance_id) -> name, for the hover text
        self.timeline: Timeline | None = None
        self.cues: list[Cue] = []
        self.bands: list[tuple[float, float, QColor, int | None, int | None]] = []   # values, colour, zone ids
        self.value = 0.0
        self.setMouseTracking(True)
        self.setMinimumHeight(30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_data(self, timeline: Timeline, cues: list[Cue], runs=()) -> None:
        self.timeline, self.cues = timeline, cues
        color = zone_colors(runs)
        self.bands = [(timeline.to_value(r.start), timeline.to_value(r.to), QColor(color(r)), r.map_id,
                       r.instance_id) for r in runs]
        self.update()

    def band_at(self, value: float):
        return next((b for b in self.bands if b[0] <= value <= b[1]), None)

    def set_value(self, value: float) -> None:
        if value != self.value:
            self.value = value
            self.update()

    def x_of(self, value: float) -> float:
        total = self.timeline.total if self.timeline else 1.0
        return self.MARGIN + value / total * max(1, self.width() - 2 * self.MARGIN)

    def value_at(self, x: float) -> float:
        total = self.timeline.total if self.timeline else 1.0
        share = (x - self.MARGIN) / max(1, self.width() - 2 * self.MARGIN)
        return max(0.0, min(1.0, share)) * total

    def cue_at(self, x: float) -> Cue | None:
        if not self.timeline:
            return None
        best, best_d = None, 6.0
        for cue in self.cues:
            d = abs(self.x_of(self.timeline.to_value(cue.time)) - x)
            if d <= best_d:
                best, best_d = cue, d
        return best

    def paintEvent(self, event) -> None:
        if not self.timeline:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        mid = self.height() / 2 + 5
        left, right = self.x_of(0), self.x_of(self.timeline.total)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 45))
        painter.drawRoundedRect(QRectF(left, mid - 3, right - left, 6), 3, 3)
        for a, b, color, _, _ in self.bands:
            x0, x1 = self.x_of(a), self.x_of(b)
            if x1 - x0 >= 0.5:
                c = QColor(color)
                c.setAlphaF(0.9)
                painter.setBrush(c)
                painter.drawRect(QRectF(x0, mid - 3, x1 - x0, 6))
        x = self.x_of(self.value)
        painter.setBrush(QColor(theme.GOLD))
        painter.drawRect(QRectF(left, mid + 4, max(0.0, x - left), 2))
        painter.setBrush(QColor(0, 0, 0, 230))
        for value in self.timeline.breaks():
            painter.drawRect(QRectF(self.x_of(value) - 1, mid - 5, 2, 10))
        for cue in self.cues:
            cx = self.x_of(self.timeline.to_value(cue.time))
            if cue.kind == "screenshot":
                painter.setBrush(QColor("#ffffff"))
                painter.drawRect(QRectF(cx - 3, mid - 15, 6, 6))
            else:
                painter.setBrush(QColor(cue.color))
                painter.drawRect(QRectF(cx - 1, mid - 14, 2, 9))
        painter.setBrush(QColor(theme.GOLD))
        painter.setPen(QPen(QColor("black"), 1.5))
        painter.drawEllipse(QPointF(x, mid), 7, 7)
        painter.end()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.timeline:
            self.on_seek(self.timeline.to_time(self.value_at(event.position().x())))

    def mouseMoveEvent(self, event) -> None:
        if not self.timeline:
            return
        x = event.position().x()
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.on_seek(self.timeline.to_time(self.value_at(x)))
            return
        cue = self.cue_at(x)
        if cue:
            text = f"{cue.glyph or '📷'}  {cue.text}\n{format_datetime(cue.time)}"
        else:
            value = self.value_at(x)
            text = format_datetime(int(self.timeline.to_time(value)))
            band = self.band_at(value)
            zone = self.zone_name(band[3], band[4]) if band and self.zone_name else None
            if zone:
                text = f"{zone}\n{text}"
        QToolTip.showText(event.globalPosition().toPoint(), text, self)




def _faded(widget: QWidget) -> QGraphicsOpacityEffect:
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(0.0)
    widget.setGraphicsEffect(effect)
    return effect


class CinematicWindow(QWidget):
    def __init__(self, ctx, character_id: str, start: int, end: int, speed: int = 4, colors: str = "level",
                 sound=None, exporting: bool = False, still: str | None = None, driven: bool = False):
        """sound: what plays the music and effects (default ctx.sound; the video export passes its recorder).
        exporting: driven frame by frame off screen, without controls or a timer of its own.
        still: how standstills play (STILL_MODES; default: the choice kept in the settings).
        driven: one half of a race (ui/cinematic_race.py): the race window ticks it and sets the moment it plays
        to (race_target); it never pauses or holds on its own, shows every screenshot at the side, has no controls,
        music, ambience, end title or credits, and its top bar names only the character and the level."""
        super().__init__(None, Qt.WindowType.Window)
        self.setWindowTitle(tr("cine.title"))
        # Black for its children as before; the window itself paints nothing: the map view covers all of it (and
        # the letterbox bars the rest), and filling a 4K window black under it each frame cost ~3 ms.
        self.setStyleSheet(f"QWidget {{ background: black; color: {theme.TEXT}; }} "
                           "CinematicWindow { background: transparent; }")
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.ctx = ctx
        self.character_id = character_id
        self.exporting = exporting
        self.driven = driven
        self.race_target = float(start)     # driven: the moment the race clock has reached
        repo = ctx.repo
        self.sound = sound or ctx.sound
        self.route = Route.load(repo, character_id)
        # Quests are no cues, but a quest screenshot names its quest.
        events = repo.events(character_id, types=CUE_EVENT_TYPES + ("quest_completed",), limit=1_000_000)
        # Who the player was grouped with (addon 0.16.0); friends whose routes the app knows walk along.
        self.companions = Companions(s for s in repo.group_stretches(character_id) if s[1] >= start and s[0] <= end)
        self.cues: list[Cue] = build_cues(events, repo.screenshots(character_id, only_files=True), start, end,
                                          self.companions)
        self.cue_times = [c.time for c in self.cues]
        self.quest_times = sorted(e.occurred_at for e in events
                                  if e.event_type == "quest_completed" and start <= e.occurred_at <= end)
        self.deaths: list[Death] = [d for d in death_spans(events, self.route) if d.revived >= start and d.time <= end]
        self.ghost_spans = [(d.released, d.revived) for d in self.deaths if d.released is not None]
        self.teleports: list[Teleport] = teleports(self.route, self.deaths, start, end)
        self.teleport_departs = [tp.depart for tp in self.teleports]
        self.prepared_for = None            # the coming flight the route's layers are drawn ahead for (_look_ahead)
        self.scanned_to: float | None = None   # ... looked for up to this time
        self.scan_zone = None               # ... (zone, end) of the last point looked at
        char = repo.character(character_id)
        self.char_name = char.name if char else ""
        self.char_color = theme.class_color(char.class_file if char else None)
        self.race = char.race_file if char else None      # the adventure music favours its people's lands
        self.levels = Levels(events, char.level if char else None)
        self.experience = Experience(self.levels, repo.metrics(character_id),
                                     lambda a, b: played_time(self.route, a, b), char.xp if char else None)
        self.color_mode = colors
        self.colors = RouteColors(colors, self.levels, [s["started_at"] for s in repo.sessions(character_id)])
        self.start, self.end = start, max(end, start + 1)
        self.speed = speed if speed in SPEEDS else 4
        self.still_spans = still_spans(self.route, self.start, self.end)
        self.still_starts = [a for a, _ in self.still_spans]
        # Battlegrounds and arenas: jumped over, only their result is shown (addon 0.16.0).
        self.match_spans = match_spans(events, self.route, self.start, self.end)
        self.match_starts = [a for a, _, _ in self.match_spans]
        mode = "normal" if driven else still or ctx.config.extra.get("cine_still")
        self.still_mode = mode if mode in STILL_MODES else "fast"
        self.t = float(self.route.next_time_after(start - 1) or start)
        self.rendered_t = self.t            # the moment of the last picture (teleports crossed since then fly)
        self.cue_index = bisect.bisect_left(self.cue_times, self.t)
        self.zone_visits = self._zone_visits()
        self.zone_visit_starts = [a for a, _, _ in self.zone_visits]
        self.flights = self._flight_paths()
        self.flight_starts = [f.begin for f in self.flights]
        self.zone_share = 1.0               # share of the chosen speed short zone visits allow (smoothed)
        self._update_zone_share(0.0, now=True)
        self.paused = False
        self.ended = False
        self.view_map: int | None = None
        # Seamless: the whole world is one scene (view_map WORLD); the zone the player is in only sets the
        # caption, the music and how much the view shows (frame_size: the zone's size in world units, followed
        # slowly so crossing into a bigger or smaller zone zooms calmly).
        self.seamless = world_art.available()
        self.world: WorldArt | None = None
        self.zone_now: int | None = None
        self.frame_size: tuple[float, float] | None = None
        self.world_cut = False              # the camera jumped: city maps show or go at once, without fading
        self.route_item: RouteItem | None = None
        self.pins: PinsItem | None = None
        # Maps shown before, kept for coming back to them (an island in the sky and back, a jump on the
        # timeline): map -> (route, pins, the world's pictures if they can be kept). See _reset_scene.
        self._kept: dict[int, tuple[RouteItem, PinsItem, WorldArt | None]] = {}
        self.camera: QPointF | None = None
        self.last_head: QPointF | None = None
        self.zoom = 1.0                     # dynamic zoom, a share of ZOOM
        self.screen_speed = 0.0             # how fast the marker crosses the picture (widths per second, smoothed)
        self.frame_dt = 0.0                 # real time of the current step (camera smoothing)
        self.hold = 0.0                     # real seconds the replay waits (at a death)
        self.daylight = ctx.config.flag("cine_daylight")
        self.credits_on = ctx.config.flag("cine_credits") and not driven
        self.sky: SkyItem | None = None
        self.light = daylight.light_at(self.t) if self.daylight else daylight.DAY   # the time of day (smoothed)
        self.credits: CreditsOverlay | None = None
        self.outro: list | None = None      # [scale, centre at the end, scale, centre over the whole route, age]
        self.intro: float | None = 0.0      # the opening dive's age (None once it is over or skipped by a jump)
        self._art: dict[int, QPixmap] = {}
        self._soft: dict[int, QPixmap | None] = {}
        self._thumbs: dict[str, QPixmap | None] = {}
        # Pictures are decoded in worker threads while playing (at once for the video export): the pins'
        # polaroids show blank until theirs arrives, a side picture lands once it is there.
        self.images = ImageLoader(self) if not exporting else None
        self._thumb_pins: dict[str, list[Pin]] = {}           # pins waiting for their picture
        self._side_pictures: dict[str, QPixmap | None] = {}   # decoded for landing (absent: still decoding)
        self._side_pending: set[str] = set()

        # Adventure music: the files of the range's chapters come out of the game in the background (the export
        # takes them first); until a chapter's files are there, the music playing goes on. ("zone" is the
        # option's value from when the music followed the zone.)
        self.adventure_music = ctx.config.extra.get("cine_music", "zone") == "zone" and not driven
        self.music_now: tuple[Path, ...] | None = None
        first, last = (zone_music.chapter(self.levels.at(t)) for t in (self.start, self.end))
        chapters = range(first, last + 1)
        music_files = list(dict.fromkeys(
            f for c in chapters for f in zone_music.adventure_file_ids(c, self.race))) if self.adventure_music else []
        # The zones' ambience (day and night) the same way.
        self.ambience_on = ctx.config.flag("cine_ambience") and not driven
        self.ambience_now: tuple[Path, ...] | None = None     # playing
        self.ambience_next: tuple[Path, ...] | None = None    # wanted, for ambience_wait seconds
        self.ambience_wait = 0.0
        self._ambience_paths: dict[tuple[int, ...], tuple[Path, ...]] = {}
        self._music_paths: dict[tuple[int, ...], tuple[Path, ...]] = {}
        places = {(r.map_id, r.instance_id) for r in self.route.zone_runs(self.start, self.end)}
        ambience_files = list(dict.fromkeys(
            f for m, i in places for night in (False, True)
            for f in zone_music.ambience_file_ids(m, i, night))) if self.ambience_on else []
        files = music_files + ambience_files
        if zone_music.missing(files) and ctx.client():
            if exporting:
                zone_music.extract_missing(ctx.client(), files)
            else:
                threading.Thread(target=zone_music.extract_missing, args=(ctx.client(), files),
                                 daemon=True).start()
        # Flight paths: the state the sounds follow (real seconds).
        self.flying = False
        self.flight_age = 0.0               # since take-off
        self.since_landing = math.inf
        self.wind_left = 0.0                # the wind blows at least this much longer
        self.wind_on = False

        # The window's map is drawn by the graphics card where it can be (the video export draws it as before).
        self.view = CinemaView(self, gpu=not exporting and ctx.config.flag("cine_gpu") and cinematic_gl.available())
        self.tick_ms = GPU_TICK_MS if self.view.gpu else TICK_MS
        # logs/cinematic.log (problems on other PCs); not for a race's halves (one file, and the race window ticks)
        self.diag = CinemaLog(self) if not exporting and not driven else None
        if self.diag is not None and self.view.gpu:
            self.view.viewport().frameSwapped.connect(self.diag.swapped)
        stage = self.overlays = self.view.overlay_stage(self)   # the overlays' parent (the window, or drawn in)
        self.view.setScene(QGraphicsScene(self.view))
        self.view.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setInteractive(False)
        self.view.setFrameShape(QGraphicsView.Shape.NoFrame)
        self.view.setBackgroundBrush(QColor("black"))
        self.view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.marker = MarkerItem()
        self.marker.color = QColor(self.char_color)
        self.marker.flyer = "wyvern" if char and char.faction == "Horde" else "gryphon"
        self.marker.mount_icon = self._mount_icon(events)
        self.companion_marks = self._companion_marks(repo, character_id)

        # The last picture of the old map, fading out over the new one (crossfade).
        self.snapshot = QLabel(stage)
        self.snapshot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.snapshot_effect = _faded(self.snapshot)
        self.snapshot_age = CROSS_SECONDS
        self.snapshot.hide()
        self.voyage: _Voyage | None = None
        self.sky_trip: _SkyTrip | None = None
        self.clouds = CloudCover(stage)

        # Black cover for map changes (fades out), then the vignette and letterbox bars.
        self.cover = QWidget(stage)
        self.cover.setStyleSheet("background: black;")
        self.cover_effect = _faded(self.cover)
        self.cover_age = FADE_SECONDS * 2
        self.frame = CinemaFrame(stage)
        # Screenshots: the big kinds large in the middle while the replay pauses, the others in the columns at the
        # sides while it goes on.
        self.big = frozenset() if driven else big_kinds(ctx.config.extra)   # a race never pauses
        self.side = SideShots(stage)
        self.side_queue: list[Cue] = []     # pictures waiting to land (a burst lands SIDE_GAP apart)
        self.side_gap = SIDE_GAP            # real seconds since the last one landed
        self.keep = [KEEP_INSIDE, KEEP_INSIDE]   # how far the marker may stray left / right of the middle
        self.enlarged = False               # a side picture shown large in the middle (clicked)

        # In the top bar: the character on the left, zone and moment on the right; the experience bar below.
        fonts = ", ".join(f'"{f}"' for f in theme.HEADING_FONTS)
        self.caption = QLabel(stage)
        self.caption.setStyleSheet(f"background: transparent; font-family: {fonts}; font-size: 16pt;")
        self.place = QLabel(stage)
        self.place.setStyleSheet(f"background: transparent; font-family: {fonts}; font-size: 14pt;")
        self.place.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        for label in (self.caption, self.place):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.xp_bar = XpBar(stage)
        self.caption_effects = [_faded(self.caption), _faded(self.place), _faded(self.xp_bar)]
        if driven:                          # a race's half: name and level only
            self.place.hide()
            self.xp_bar.hide()

        self.toasts: list[AchievementToast] = []
        self.title = TitleCard(stage)
        # Under the top bar: "fast-forward" while a standstill runs faster, or the standstill just skipped.
        self.still_label = QLabel(stage)
        self.still_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.still_label.setStyleSheet(
            f"background: rgba(0,0,0,150); color: {theme.MUTED}; border: 1px solid rgba(201,162,74,90);"
            f"border-radius: 3px; padding: 3px 10px; font-family: {fonts}; font-size: 11pt;")
        self.still_effect = _faded(self.still_label)
        self.still_note = 0.0               # seconds left showing a skipped standstill
        self.still_label.hide()
        self.photo = PhotoOverlay(stage, PHOTO_SECONDS)
        self.photo_on = False
        self.pending_photo: Cue | None = None
        self._build_controls()
        self.view.stage_effects()                   # (drawn into the map by the graphics card: see CinemaView)

        self.ramp = RAMP_SECONDS
        self.tick_at: float | None = None   # time.perf_counter() of the last tick (the route draws ahead till the next)
        self.idle_pending = False
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(self.tick_ms)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)   # a coarse timer ticks every 31 or 47 ms on Windows
        self.timer.timeout.connect(self._tick)
        # Mouse movement anywhere shows the controls.
        for widget in (self, self.view, self.view.viewport(), self.controls):
            widget.setMouseTracking(True)
            widget.installEventFilter(self)
        self._sync_controls()
        self._render()

    def _build_controls(self) -> None:
        self.controls = QWidget(self)
        self.controls.setObjectName("controls")
        self.controls.setStyleSheet(
            f"#controls {{ background: rgba(0,0,0,200); border-top: 1px solid {theme.BORDER}; }}"
            f"QPushButton {{ background: rgba(255,255,255,18); color: {theme.TEXT}; border: 1px solid {theme.BORDER};"
            "border-radius: 3px; padding: 4px 10px; font-size: 11pt; }"
            f"QPushButton:checked {{ color: {theme.GOLD}; border-color: {theme.GOLD}; }}"
            "QPushButton, QPushButton:hover, QPushButton:pressed, QPushButton:checked, QPushButton:disabled {"
            " border-image: none; }"                     # the app skin's button pictures stay out of the film"
            f"QLabel {{ background: transparent; color: {theme.MUTED}; font-size: 10pt; }}")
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
        self.still_button = QPushButton()
        self.still_button.clicked.connect(self.cycle_still)
        row.addWidget(self.still_button)
        self.music_button = QPushButton("♪")
        self.music_button.setCheckable(True)
        self.music_button.setFixedWidth(40)
        self.music_button.clicked.connect(self.toggle_music)
        row.addWidget(self.music_button)
        self.export_button = QPushButton(tr("cine.export"))
        self.export_button.setToolTip(tr("cine.export_tip"))
        self.export_button.clicked.connect(self.export_video)
        row.addWidget(self.export_button)
        row.addSpacing(10)
        self.bar = TimelineBar(self._seek_from_bar, self._zone_name)
        self.bar.set_data(self.route.timeline(self.start, self.end, GAP_SKIP), self.cues,
                          self.route.zone_runs(self.start, self.end))
        row.addWidget(self.bar, 1)
        self.clock_label = QLabel()
        self.clock_label.setMinimumWidth(130)
        row.addWidget(self.clock_label)
        self.keys_label = QLabel(tr("cine.hint"))
        self.keys_label.setToolTip(tr("cine.keys_tip"))
        self.keys_label.setMaximumWidth(220)
        row.addWidget(self.keys_label)
        for widget in [self.play_button, self.still_button, self.music_button, self.export_button] + [
                b for _, b in self.speed_buttons]:
            widget.setFocusPolicy(Qt.FocusPolicy.NoFocus)   # Space stays with the window
        self.controls_effect = _faded(self.controls)
        self.controls_idle = CONTROLS_IDLE + FADE_SECONDS   # hidden until the mouse moves
        self.controls.hide()

    # -- lifecycle -----------------------------------------------------------------------

    def start_playback(self) -> None:
        self.clock.start()
        self.timer.start()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.diag is not None:
            self.diag.sizes("shown")
            handle = self.windowHandle()
            if handle is not None and not getattr(self, "_diag_screen", False):
                self._diag_screen = True
                handle.screenChanged.connect(lambda *_: self.diag.sizes("moved to another screen"))
        self.view.show_stage()
        self._layout()
        self._apply_zoom()
        if not self.timer.isActive() and not self.clock.isValid() and not self.driven:
            if not self.exporting:
                self.start_playback()
            self.music_now = self._wanted_music()
            self.sound.music.start(tracks=list(self.music_now) if self.music_now else None)
            self._update_ambience(0.0, now=True)

    def closeEvent(self, event) -> None:
        self.timer.stop()
        if self.diag is not None:
            self.diag.close()
        if not self.driven:                 # (the race window has the music)
            self.sound.music.stop()
            self.sound.ambience.want(None)
            self.sound.wind.want(None)
        for route_item in [self.route_item] + [kept[0] for kept in self._kept.values()]:
            if route_item is not None:
                route_item.release()                # (its layers' pictures are large)
        super().closeEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.diag is not None:
            self.diag.sizes("resized")
        self._layout()
        self._apply_zoom()

    def _layout(self) -> None:
        r = self.rect()
        if self.overlays is not self:
            self.overlays.resize(r.size())
        for widget in (self.view, self.snapshot, self.clouds, self.cover, self.frame, self.side, self.title,
                       self.photo):
            widget.setGeometry(r)
        self.side.area = self.picture_area()
        if self.credits is not None:
            self.credits.setGeometry(r)
            self.credits.area = self.picture_area()
        self.title.setGeometry(0, int(r.height() * 0.5 - r.height() * 0.2), r.width(), int(r.height() * 0.3))
        self.controls.setGeometry(0, r.height() - CONTROLS_HEIGHT, r.width(), CONTROLS_HEIGHT)
        self._layout_bars()
        self._layout_toasts()
        self._layout_still()

    def _layout_still(self) -> None:
        """At the bottom centre, over the bottom bar (the alerts take the top centre)."""
        self.still_label.adjustSize()
        bar = CinemaFrame.target_bar(self.width(), self.height())
        self.still_label.move((self.width() - self.still_label.width()) // 2,
                              self.height() - bar - 14 - self.still_label.height())

    def _layout_bars(self) -> None:
        """The bars' contents, fading in with the bars: character, zone and moment in the top bar, the experience
        bar in the bottom one (at the game's own size, a little larger on big windows). They stay inside the
        window: a child reaching past its edge keeps Windows from showing the window over the whole screen."""
        r = self.rect()
        full = CinemaFrame.target_bar(r.width(), r.height())
        for label in (self.caption, self.place):
            label.adjustSize()
        self.caption.move(32, max(4, (full - self.caption.height()) // 2))
        self.place.move(max(0, r.width() - 32 - self.place.width()), max(4, (full - self.place.height()) // 2))
        width = int(min(XpBar.WIDTH * clamp(full / 72, 0.9, 2.2), r.width() - 64))
        height = XpBar.height_for(width)
        self.xp_bar.setGeometry((r.width() - width) // 2, r.height() - full + int(full * 0.22), width, height)
        for effect in self.caption_effects:
            effect.setOpacity(self.frame.progress ** 2)
        # The map is not drawn under the letterbox bars (a quarter of the window, opaque black over it).
        bar = self.frame.bar()
        if self.view.gpu:
            pass                                    # (drawn by the graphics card: the bars are drawn into it)
        elif bar > 0:
            self.view.setMask(QRegion(0, bar, r.width(), max(1, r.height() - 2 * bar)))
        else:
            self.view.clearMask()

    def _layout_toasts(self) -> None:
        r = self.rect()
        w = int(min(470, max(340, r.width() * 0.3)))
        h = int(max(80, min(100, r.height() * 0.095)))
        y = CinemaFrame.target_bar(r.width(), r.height()) + 18
        for toast in self.toasts:           # top centre, between the columns of screenshots
            toast.resize(w, h)
            toast.place_at((r.width() - w) / 2, y)
            y += h + 6

    def picture_area(self) -> QRectF:
        """The window between the letterbox bars."""
        bar = CinemaFrame.target_bar(self.width(), self.height())
        return QRectF(0, bar, self.width(), self.height() - 2 * bar)

    # -- keys ------------------------------------------------------------------------------

    def keyPressEvent(self, event) -> None:
        if self.driven:
            event.ignore()                  # the race window's keys
            return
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
        elif key == Qt.Key.Key_S:
            self.cycle_still()
        elif key == Qt.Key.Key_Right:
            if self.cue_index < len(self.cues):
                self.seek(self.cues[self.cue_index].time - 1)
        elif key == Qt.Key.Key_Left:
            self.seek(max(self.start, self.t - 300))
        else:
            super().keyPressEvent(event)

    def seek(self, t: float) -> None:
        self.intro = None
        self.t = float(max(self.start, min(self.end, t)))
        self.cue_index = bisect.bisect_left(self.cue_times, self.t)
        self.prepared_for = self.scanned_to = self.scan_zone = None
        self.ended = False
        self.ramp = RAMP_SECONDS
        self.hold = 0.0
        self._update_zone_share(0.0, now=True)
        self.view.set_grey(1.0 if self._death_at(self.t) else 0.0)
        self.still_note = 0.0
        self.title.hide()
        self._stop_credits()
        self._hide_photo()
        self.pending_photo = None
        self.side.clear()
        self.side_queue.clear()
        self._side_pictures.clear()
        self.side_gap = SIDE_GAP
        if self.voyage is not None and self.voyage.line is not None:
            self.view.scene().removeItem(self.voyage.line)
        self.voyage = None
        self.sky_trip = None
        self.clouds.set_amount(0.0)
        self.marker.setScale(1.0)
        self.snapshot.hide()
        for toast in self.toasts:            # they belong to another moment
            self._drop_toast(toast)
        self.toasts.clear()
        if self.pins:
            self.pins.clear_bursts()
        self._render(jump=True)
        self.xp_bar.snap()
        self._update_light(0.0, now=True)
        self._update_music()
        self._update_ambience(0.0, now=True)

    def _seek_from_bar(self, t: float) -> None:
        self.wake_controls()
        self.seek(t)

    def toggle_pause(self) -> None:
        if self.enlarged:                   # a picture shown large: Space goes on
            self._close_enlarged()
            return
        if self.ended:
            self.paused = False
            self.seek(self.start)
        else:
            self.paused = not self.paused
        self._sync_controls()

    def set_speed(self, speed: int) -> None:
        self.speed = speed
        self._update_zone_share(0.0, now=True)
        self._sync_controls()

    def toggle_music(self) -> None:
        """Music on/off; the choice is kept in the settings."""
        config = self.sound.config
        config.music = not config.music
        config.save()
        if config.music:
            self.music_now = self._wanted_music()
            self.sound.music.start(tracks=list(self.music_now) if self.music_now else None)
        else:
            self.sound.music.stop()
        self._sync_controls()

    def cycle_still(self) -> None:
        """Standstills: normal, faster, skipped; the choice is kept in the settings."""
        self.still_mode = STILL_MODES[(STILL_MODES.index(self.still_mode) + 1) % len(STILL_MODES)]
        self.ctx.config.extra["cine_still"] = self.still_mode
        self.ctx.config.save()
        self._sync_controls()

    def export_video(self) -> None:
        """Pauses and offers to save the replay as a video (ui/cinematic_export.py)."""
        from .cinematic_export import ExportDialog
        if not self.ended:
            self.paused = True
        self._sync_controls()
        ExportDialog(self, self.ctx, self.character_id, self.start, self.end, self.speed, self.color_mode).exec()

    def _sync_controls(self) -> None:
        self.still_button.setText(tr(f"cine.still.{self.still_mode}"))
        self.still_button.setToolTip(tr("cine.still_tip"))
        self.music_button.setChecked(self.sound.config.music)
        self.music_button.setToolTip(tr("cine.music_off") if self.sound.config.music else tr("cine.music_on"))
        playing = not self.paused and not self.ended
        self.play_button.setText("❚❚" if playing else "▶")
        self.play_button.setToolTip(tr("map.pause") if playing else tr("map.play"))
        for speed, button in self.speed_buttons:
            button.setChecked(speed == self.speed)

    # -- controls visibility -------------------------------------------------------------

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.MouseMove:
            self.wake_controls()
        elif (event.type() == QEvent.Type.MouseButtonPress and obj is not self.controls
              and event.button() == Qt.MouseButton.LeftButton):
            pos = event.position().toPoint()
            self._clicked(QPointF(obj.mapTo(self, pos) if obj is not self else pos))
        return False

    def wake_controls(self) -> None:
        """Shows the controls (and the mouse pointer) again; they fade out after CONTROLS_IDLE seconds."""
        if self.driven:
            return                          # (the race window's controls)
        self.controls_idle = 0.0
        if not self.controls.isVisible():
            self.controls.show()
            self.controls.raise_()
            self.unsetCursor()
            self.view.viewport().unsetCursor()

    def _age_controls(self, dt: float) -> None:
        if self.controls.isVisible() and self.controls.underMouse():
            self.controls_idle = 0.0        # stays while the pointer is on it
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
            self.setCursor(Qt.CursorShape.BlankCursor)
            self.view.viewport().setCursor(Qt.CursorShape.BlankCursor)

    # -- playback --------------------------------------------------------------------------

    def _tick(self) -> None:
        self.tick_at = time.perf_counter()
        raw = self.clock.restart() / 1000 if self.clock.isValid() else self.tick_ms / 1000
        if self.diag is not None:
            self.diag.tick(raw)
        dt = min(0.1, raw)
        self.advance(dt)

    def _route_painted(self) -> None:
        """After the route's paint, the rest of the frame's time goes to drawing its layers ahead (work)."""
        if not self.idle_pending:
            self.idle_pending = True
            QTimer.singleShot(0, self._route_work)

    def _route_work(self) -> None:
        self.idle_pending = False
        if self.route_item is not None and self.tick_at is not None:
            self.route_item.work(self.tick_at + self.tick_ms / 1000 - IDLE_MARGIN)

    def advance(self, dt: float) -> None:
        """One step of real time dt (seconds): animations and overlays, then the replay unless a picture is
        shown or the replay holds (at a death)."""
        self.frame_dt = dt
        if self.view.gpu:
            self.view.viewport().update()           # the overlays are drawn into the map's picture
        self._age_overlays(dt)
        self._update_grey(dt)
        self._update_light(dt)
        self._update_music()
        self._update_ambience(dt)
        self._update_flight_sounds(dt)
        if not self.paused and not self.photo_on:
            self._advance_side(dt)
        if self.photo_on:
            if not self.photo.advance(dt):
                self._hide_photo()
            return
        if self.pending_photo is not None:
            if not self._title_busy():
                cue, self.pending_photo = self.pending_photo, None
                self._show_photo(cue)
            return                          # held at the screenshot's moment meanwhile
        if self.voyage is not None:
            self._travel(dt)
            return
        if self.sky_trip is not None:
            self._sky_travel(dt)
            return
        if self.intro is not None:
            self._advance_intro(dt)
            return
        if self.hold > 0:
            self.hold = max(0.0, self.hold - dt)
            self._render()                  # the camera settles meanwhile
            return
        if self.ended:
            self._advance_credits(dt)
            return
        if self.paused:
            return
        self.ramp += dt
        self._update_zone_share(dt)
        before = self.t
        flight = self._flight_at(self.t)
        if self.driven:
            # A race's half plays to where the race clock stands (after a flight across the world map it catches
            # up at once).
            t = max(self.t, min(self.end, self.race_target))
        elif flight is not None:
            flown = FLIGHT_SPEED * self.speed / FLIGHT_AT * dt * self.pace(flight)   # world map pixels
            t = flight.time_at(flight.distance_at(self.t) + flown)
        else:
            t = self.t + self.speed * BASE_SPEED * dt * self.pace()
        if not self.driven:
            t = self._skip_gap(t)
            t = self._skip_still(t)
            t = self._skip_match(t)
        while self.cue_index < len(self.cues) and self.cues[self.cue_index].time <= t:
            cue = self.cues[self.cue_index]
            self.cue_index += 1
            if cue.kind == "screenshot" and not is_big(cue, self.big):
                self._queue_side(cue)       # at the side: the replay goes on
                continue
            if cue.kind == "screenshot":
                t = cue.time               # a big one: stop exactly there while the picture is shown
                self.t = t
                self._render()
                if self._title_busy():
                    self.pending_photo = cue   # the level-up title first, then its picture
                else:
                    self._show_photo(cue)
                break
            self._show_cue(cue)
            if cue.event_type == "player_died" and not self.driven:
                t = max(self.t, cue.time)  # hold right there
                break
        if t >= self.end:
            t, self.ended = self.end, True
        self.t = t
        self._crossings(before, t)
        self._render()
        self._look_ahead()
        if self.ended:
            self._finish()

    def pace(self, flight: _FlightPath | None = None) -> float:
        """Share of the chosen speed: slower shortly before a big screenshot or a death, back to full speed
        after one; slower through short zone visits; much faster through a standstill ("fast" mode). On a flight
        (share of its own steady speed) only big screenshots and deaths count."""
        factor = min(1.0, SLOW_MIN + (1 - SLOW_MIN) * self.ramp / RAMP_SECONDS)
        rate = self.speed * BASE_SPEED                     # game seconds per real second at full speed
        if flight is None:
            factor = min(factor, self.zone_share)
            if self.still_mode == "fast" and self._still_at(self.t) is not None:
                factor *= STILL_FASTER
        else:
            rate = (flight.end - flight.begin) / flight.length * FLIGHT_SPEED * self.speed / FLIGHT_AT
        upcoming = next((c for c in self.cues[self.cue_index:] if self._slows_for(c)), None)
        if upcoming is not None:
            window = rate * SLOW_SECONDS                    # game time covered in that time at full speed
            distance = upcoming.time - self.t
            if distance < window:
                factor = min(factor, SLOW_MIN + (1 - SLOW_MIN) * max(0.0, distance) / window)
        return factor

    def _slows_for(self, cue: Cue) -> bool:
        """A death, or a big screenshot (the replay pauses for it)."""
        return cue.event_type == "player_died" or is_big(cue, self.big)

    # -- zone visits -------------------------------------------------------------------------

    def _zone_visits(self) -> list[tuple[float, float, float]]:
        """Stretches of the range in one place as the caption names it (a zone, or a dungeon): (start, end,
        game seconds per real second at most there, so the place stays on screen for ZONE_SECONDS). Steps into
        a zone and straight back (shorter than ZONE_BLIP) belong to the visit around them."""
        route = self.route
        continents = {info["continent_id"] for info in route.map_infos.values()}
        entrance_views: dict[int, int | None] = {}
        visits: list[list] = []             # [place, start, end]
        for p in route.points_in(self.start, self.end):
            if p.taxi:
                continue                    # flying over zones is no visit (flights have their own pace)
            if p.instance_id is not None:
                if p.instance_id not in entrance_views:
                    entrance_views[p.instance_id] = route.view_for(p)
                place = (entrance_views[p.instance_id], p.instance_id)
            elif p.map_id in continents or p.x is None:      # only these need the search for their zone
                place = (route.view_for(p), None)
            else:
                place = (p.map_id, None)
            if place == (None, None):
                continue
            if visits and visits[-1][0] == place:
                continue
            begin = max(float(p.time), float(self.start))
            if visits:
                visits[-1][2] = begin
            visits.append([place, begin, float(self.end)])
        timeline = route.timeline(self.start, self.end, GAP_SKIP)
        played = lambda v: timeline.to_value(v[2]) - timeline.to_value(v[1])  # noqa: E731  (breaks left out)
        merged: list[list] = []
        for visit in visits:
            if len(merged) >= 2 and played(merged[-1]) < ZONE_BLIP and merged[-2][0] == visit[0]:
                merged.pop()
                merged[-1][2] = visit[2]
            else:
                merged.append(visit)
        if len(merged) < 2:
            return []
        floor = ZONE_MIN_SPEED * BASE_SPEED
        return [(v[1], v[2], math.inf if played(v) < ZONE_BLIP else max(floor, played(v) / ZONE_SECONDS))
                for v in merged]

    def _flight_paths(self) -> list[_FlightPath]:
        """The flights on flight paths in the range, each from its first taxi point to the next point after its
        last, measured on the world map as the replay shows it (route.glide). A flight it cannot measure is
        flown evenly in time, FLIGHT_SECONDS long at FLIGHT_AT×."""
        points = list(self.route.points_in(self.start, self.end))
        flights: list[_FlightPath] = []
        i = 0
        while i < len(points):
            if not points[i].taxi:
                i += 1
                continue
            first, to = i, points[i].end
            while i + 1 < len(points) and points[i + 1].taxi and points[i + 1].time - to <= GAP_SKIP:
                i += 1
                to = points[i].end
            if i + 1 < len(points) and points[i + 1].time - to <= GAP_SKIP:
                to = points[i + 1].time
            begin = points[first].time
            times = sorted({float(t) for p in points[first:i + 2] for t in (p.time, p.end) if begin <= t <= to}
                           | {float(begin), float(to)})
            flights.append(self._measure_flight(times))
            i += 1
        return flights

    def _measure_flight(self, times: list[float]) -> _FlightPath:
        spots = [self.route.glide(t, maps.WORLD) for t in times]
        xys = [self.route.project(*s, maps.WORLD) if s else None for s in spots]
        if len(times) < 2 or None in xys:
            return _FlightPath([times[0], max(times[-1], times[0] + 1)], [0.0, FLIGHT_SPEED * FLIGHT_SECONDS])
        distances = [0.0]
        for a, b in zip(xys, xys[1:]):
            distances.append(distances[-1] + math.hypot((b[0] - a[0]) * W, (b[1] - a[1]) * H))
        if distances[-1] <= 0:
            distances[-1] = FLIGHT_SPEED * FLIGHT_SECONDS
        return _FlightPath(times, distances)

    def _flight_at(self, t: float) -> _FlightPath | None:
        i = bisect.bisect_right(self.flight_starts, t) - 1
        return self.flights[i] if i >= 0 and t < self.flights[i].end else None

    def _update_zone_share(self, dt: float, now: bool = False) -> None:
        """Lets the share of the chosen speed drift towards what the visits now and just ahead allow (down
        quickly before a short visit, back up gently after it); at once after a jump or a new speed."""
        rate = self.speed * BASE_SPEED
        horizon = self.t + rate * ZONE_AHEAD
        cap = math.inf
        i = max(0, bisect.bisect_right(self.zone_visit_starts, self.t) - 1)
        while i < len(self.zone_visits) and self.zone_visits[i][0] <= horizon:
            if self.zone_visits[i][1] > self.t:
                cap = min(cap, self.zone_visits[i][2])
            i += 1
        target = min(1.0, cap / rate)
        if now:
            self.zone_share = target
            return
        tau = ZONE_EASE_IN if target < self.zone_share else ZONE_EASE_OUT
        self.zone_share += (target - self.zone_share) * smooth(dt, tau)

    # -- battlegrounds and arenas ---------------------------------------------------------------

    def _match_at(self, t: float) -> tuple[float, float, str] | None:
        i = bisect.bisect_right(self.match_starts, t) - 1
        if i >= 0 and t < self.match_spans[i][1]:
            return self.match_spans[i]
        return None

    def _skip_match(self, t: float) -> float:
        """A match is jumped over, up to its end or the next moment inside it (its result, its screenshot)."""
        span = self._match_at(t)
        if span is None:
            return t
        target = span[1]
        if self.cue_index < len(self.cues):
            target = min(target, max(t, self.cues[self.cue_index].time - 1))
        if target > t:
            self.still_note = STILL_NOTE
            self.still_label.setText(tr("cine.match_skipped", name=span[2],
                                        time=format_duration(int(span[1] - span[0]))))
            self._layout_still()
        return max(t, target)

    # -- standstills -------------------------------------------------------------------------

    def _still_at(self, t: float) -> tuple[float, float] | None:
        i = bisect.bisect_right(self.still_starts, t) - 1
        if i >= 0 and t < self.still_spans[i][1]:
            return self.still_spans[i]
        return None

    def _skip_still(self, t: float) -> float:
        """In "skip" mode a standstill is jumped over, up to its end or the next moment inside it."""
        if self.still_mode != "skip":
            return t
        span = self._still_at(t)
        if span is None:
            return t
        target = span[1]
        if self.cue_index < len(self.cues):
            target = min(target, max(t, self.cues[self.cue_index].time - 1))
        if target > t:
            self.still_note = STILL_NOTE
            self.still_label.setText(tr("cine.still_skipped", time=format_duration(int(span[1] - span[0]))))
            self._layout_still()
        return max(t, target)

    def _update_still(self, dt: float) -> None:
        """The note under the top bar: fast-forward through a standstill, or the standstill just skipped."""
        self.still_note = max(0.0, self.still_note - dt)
        span = self._still_at(self.t) if self.still_mode == "fast" and not self.ended else None
        show = self.still_note > 0 or span is not None
        if span is not None and self.still_note <= 0:
            text = tr("cine.still_fast", factor=STILL_FASTER, time=format_duration(int(span[1] - span[0])))
            if text != self.still_label.text():
                self.still_label.setText(text)
                self._layout_still()
        opacity = self.still_effect.opacity()
        opacity = min(1.0, opacity + dt / FADE_SECONDS) if show else max(0.0, opacity - dt / FADE_SECONDS)
        self.still_effect.setOpacity(opacity)
        self.still_label.setVisible(opacity > 0)

    # -- deaths ------------------------------------------------------------------------------

    def _death_at(self, t: float) -> Death | None:
        return next((d for d in self.deaths if d.dead(t)), None)

    def _crossings(self, before: float, t: float) -> None:
        """Light where the ghost appears at the graveyard, and where the player comes back to life; a question
        mark popping up where a quest was handed in."""
        if not self.pins or not self.marker.isVisible():
            return
        for _ in range(bisect.bisect_right(self.quest_times, t) - bisect.bisect_right(self.quest_times, before)):
            self.pins.quest(self.marker.pos())
        for d in self.deaths:
            if d.released is not None and before < d.released <= t:
                self.pins.burst(self.marker.pos(), GHOST_COLOR, "spirit")
            if before < d.revived <= t:
                self.pins.burst(self.marker.pos(), QColor(theme.GOLD), "revive")
                self.sound.play("revive")

    def _update_grey(self, dt: float) -> None:
        dead = self._death_at(self.t) is not None
        grey = self.view.grey
        grey = min(1.0, grey + dt / GREY_IN) if dead else max(0.0, grey - dt / GREY_OUT)
        self.view.set_grey(grey)

    # -- music -------------------------------------------------------------------------------

    def _wanted_music(self) -> tuple[Path, ...] | None:
        """The adventure chapter's music at the current level (None: the music chosen in the settings). Until its
        files are there, the music playing goes on."""
        if not self.adventure_music:
            return None
        files = zone_music.adventure_file_ids(zone_music.chapter(self.levels.at(self.t)), self.race)
        found = self._music_paths.get(files)
        if found is None:
            found = tuple(zone_music.paths(files))
            if len(found) == len(files):
                self._music_paths[files] = found      # all there: no need to look again
        return found or self.music_now

    def _update_music(self) -> None:
        """Changes to the next chapter's music at the level-up that begins it (fading under its fanfare)."""
        if not self.adventure_music or not self.sound.music.active or self.credits is not None:
            return
        wanted = self._wanted_music()
        if wanted != self.music_now:
            self.music_now = wanted
            self.sound.music.play(list(wanted) if wanted else None)

    # -- ambience and flights -----------------------------------------------------------------

    def _wanted_ambience(self) -> tuple[Path, ...] | None:
        """The ambience of the place at the current moment, by day or night (None: none, or not taken yet)."""
        if not self.ambience_on or self.credits is not None or self.ended:
            return None
        point = self.route.point_at(int(self.t))
        if point is None:
            return self.ambience_next
        files = zone_music.ambience_file_ids(self.route.view_for(point), point.instance_id, daylight.night(self.t))
        if files not in self._ambience_paths:
            found = tuple(zone_music.paths(files))
            if len(found) < len(files):
                return None                 # still coming out of the game
            self._ambience_paths[files] = found
        return self._ambience_paths[files] or None

    def _update_ambience(self, dt: float, now: bool = False) -> None:
        """Changes the ambience once the replay has stayed AMBIENCE_SETTLE seconds where another one is wanted (at
        once after a jump)."""
        wanted = self._wanted_ambience()
        if wanted != self.ambience_next:
            self.ambience_next, self.ambience_wait = wanted, 0.0
        else:
            self.ambience_wait += dt
        if self.ambience_next != self.ambience_now and (now or self.ambience_wait >= AMBIENCE_SETTLE):
            self.ambience_now = self.ambience_next
            self.sound.ambience.want(list(self.ambience_now) if self.ambience_now else None)

    def _set_flying(self, taxi: bool, jump: bool) -> None:
        """Take-off and landing on a flight path (a jump only changes the state): the mount's call unless it just
        landed from a connecting flight, a gust of wind, and a glide at the end of a longer flight."""
        if taxi == self.flying:
            return
        self.flying = taxi
        if taxi:
            self.marker.take_off()
            self.flight_age = 0.0
            if not jump:
                self.wind_left = WIND_HOLD
                if self.since_landing >= CALL_GAP:
                    self.sound.play("wind_rider_call" if self.marker.flyer == "wyvern" else "gryphon_call")
        else:
            if not jump and self.flight_age >= LAND_AFTER:
                self.sound.play("wing_glide")
            self.since_landing = 0.0

    def _update_flight_sounds(self, dt: float) -> None:
        """The wings beat with the marker's (only while the replay moves), the wind blows while flying (and at
        least WIND_HOLD after a take-off), and the ambience steps back under it."""
        moving = not (self.paused or self.ended or self.photo_on or self.hold > 0)
        if self.flying:
            self.flight_age += dt
        else:
            self.since_landing += dt
        self.wind_left = max(0.0, self.wind_left - dt)
        for cycle in self.marker.pop_beats():
            if moving:
                self.sound.play("wing_flap" if cycle == 0 else "wing_flap_soft")
        blowing = self.ambience_on and self.credits is None and (self.flying and moving or self.wind_left > 0)
        if blowing != self.wind_on:
            self.wind_on = blowing
            wind = game_sounds.loop_path("wind")
            self.sound.wind.want([wind] if blowing and wind else None)
        self.sound.ambience.set_under(1 - (1 - AMBIENCE_UNDER_WIND) * self.sound.wind.fade)

    def _skip_gap(self, t: float) -> float:
        """Time without points (logout, a long break) is skipped."""
        times = self.route.times
        i = bisect.bisect_right(times, self.t) - 1
        if 0 <= i < len(times) - 1:
            a, b = self.route.points[i], self.route.points[i + 1]
            if t > a.end and b.time - a.end > GAP_SKIP:
                return max(t, float(b.time)) if t < b.time else t
        return t

    # -- scene -----------------------------------------------------------------------------

    def _render(self, jump: bool = False) -> None:
        before, self.rendered_t = self.rendered_t, self.t
        point = self.route.point_at(int(self.t))
        if point is None:
            return
        zone = self.route.view_for(point)
        if not jump and self._start_sky_trip(zone, point):
            return
        # Places the world map does not show (Forever's own islands) keep their own map.
        if self.seamless and maps.world_rect(zone, self.route.map_infos) is not None:
            if self.view_map != maps.WORLD:
                self._show_world()
                jump = True
            if not jump and self._start_teleport(before):
                return
            if zone is not None and zone != self.zone_now:
                if not jump and self.zone_now is not None and self._start_world_voyage(self.zone_now, zone, point):
                    return
                self.zone_now = zone
            spot = self.route.glide(self.t, maps.WORLD)
        else:
            if zone is not None and zone != self.view_map:
                self._switch_map(zone)
                jump = True
            spot = self.route.glide(self.t)
        xy = self.route.project(*spot, self.view_map) if spot and self.view_map is not None else None
        head = QPointF(xy[0] * W, xy[1] * H) if xy else None
        if (self.view_map == maps.WORLD and head is not None and self.last_head is not None and not jump
                and math.hypot(head.x() - self.last_head.x(), head.y() - self.last_head.y()) * self._scale()
                > CUT_JUMP * self.view.viewport().width()):
            self._take_snapshot()           # a teleport: cut to the new place under a crossfade
            jump = True
        if self.route_item:
            self.route_item.set_time(self.t, head if point.instance_id is None else None)
        if self.pins:
            self.pins.set_time(self.t, animate=not jump)
        death = self._death_at(self.t)
        self.marker.set_mode("dungeon" if point.instance_id is not None else "taxi" if point.taxi
                             else ("ghost" if death.ghost(self.t) else "dead") if death
                             else "mount" if point.mounted else "walk")
        self._set_flying(self.marker.mode == "taxi", jump)
        if head is not None:
            moved = 0.0
            if self.last_head is not None and not jump:
                self.marker.aim(head.x() - self.last_head.x(), head.y() - self.last_head.y())
                moved = math.hypot(head.x() - self.last_head.x(), head.y() - self.last_head.y())
            self.last_head = head
            self.marker.setPos(head)
            self.marker.show()
            self._follow(head, moved, point.taxi, death is not None, jump)
        else:
            self.last_head = None
            self.marker.hide()
        self._place_companions()
        self._set_caption(zone, self.route.instance_name(point))
        self.bar.set_value(self.bar.timeline.to_value(self.t))
        self.clock_label.setText(format_datetime(int(self.t)))

    # -- companions and mounts -----------------------------------------------------------------

    @staticmethod
    def _mount_icon(events) -> QPixmap | None:
        """The medallion's icon while riding: the newest mount learned (its game icon), else a horse."""
        mounts = sorted((e for e in events if e.event_type == "mount_learned"), key=lambda e: e.occurred_at)
        for e in reversed(mounts):
            pixmap = icons.pixmap(event_types.icon_of(e))
            if pixmap is not None:
                return pixmap
        return icons.pixmap(event_types.get("mount_learned").icon)

    def _companion_marks(self, repo, character_id: str) -> list[tuple[list[tuple[int, int]], Route, CompanionItem]]:
        """For each companion whose character is in the app (a friend's cloud backup, or an alt): when they were
        grouped with the player, their route and their marker."""
        spans: dict[str, list[tuple[int, int]]] = {}
        for a, b, members in self.companions.stretches:
            for m in members:
                if m.get("guid"):
                    spans.setdefault(m["guid"], []).append((a, b))
        if not spans:
            return []
        known = repo.characters_by_guid()
        marks = []
        for guid, times in spans.items():
            other = known.get(guid)
            if other is None or other.character_id == character_id:
                continue
            route = Route.load(repo, other.character_id)
            if route.points:
                item = CompanionItem(other.name, QColor(theme.class_color(other.class_file)))
                item.hide()
                marks.append((times, route, item))
        return marks

    def _place_companions(self) -> None:
        """Companions stand where their own route has them, while they are in the player's group."""
        t = self.t
        for times, route, item in self.companion_marks:
            spot = None
            if any(a <= t <= b for a, b in times):
                p = route.point_at(int(t))
                if p and p.instance_id is None and p.time - COMPANION_SLACK <= t <= p.end + COMPANION_SLACK:
                    spot = route.glide(t, maps.WORLD if self.view_map == maps.WORLD else None)
            xy = route.project(*spot, self.view_map) if spot and self.view_map is not None else None
            if xy:
                item.setPos(QPointF(xy[0] * W, xy[1] * H))
                item.show()
            else:
                item.hide()

    # -- camera ------------------------------------------------------------------------------

    def _scale(self, frame: tuple[float, float] | None = None) -> float:
        """View scale (screen pixels per map pixel) at the current zoom, for a frame of this size (default: the
        seamless view's frame, else the whole map)."""
        vw, vh = self.view.viewport().width(), self.view.viewport().height()
        if frame is None and self.view_map == maps.WORLD:
            frame = self.frame_size
        fw, fh = frame or (W, H)
        return min(vw / fw, vh / fh) * ZOOM * self.zoom

    def _zone_frame(self, zone: int | None) -> tuple[float, float] | None:
        """A zone's size on the seamless world map (world units). From CALM_SPEED on, a city's frame is widened to
        CALM_FRAME: crossed in a blink at that speed, the camera whipped across it."""
        rect = maps.world_rect(zone, self.route.map_infos)
        if not rect:
            return None
        w, h = (rect[2] - rect[0]) * W, (rect[3] - rect[1]) * H
        if self.speed >= CALM_SPEED and w < CALM_FRAME:
            w, h = CALM_FRAME, h * CALM_FRAME / w
        return w, h

    def _follow_frame(self, jump: bool) -> None:
        """The seamless view's frame drifts towards the size of the zone the player is in (in log space, so
        growing and shrinking feel alike)."""
        target = self._zone_frame(self.zone_now)
        if target is None:
            return
        if jump or self.frame_size is None:
            self.frame_size = target
            return
        k = smooth(self.frame_dt, FRAME_SECONDS)
        self.frame_size = tuple(geo_mix(a, b, k) for a, b in zip(self.frame_size, target))

    def _follow(self, head: QPointF, moved: float, taxi: bool, dead: bool, jump: bool) -> None:
        """Moves the camera calmly after the marker, keeping it near the middle, and lets the zoom drift towards
        what is happening: out on flight paths and fast stretches, in when a moment is close or the player
        stands still or lies dead. Both change slowly (time constants), so the picture stays calm."""
        dt = self.frame_dt
        if self.view_map == maps.WORLD:
            self._follow_frame(jump or self.camera is None)
        scale = self._scale()
        if dt > 0 and not jump:
            width = max(1, self.view.viewport().width())
            speed = moved * scale / width / dt            # picture widths per second
            self.screen_speed += (speed - self.screen_speed) * smooth(dt, 1.0)
        calm = self.speed >= CALM_SPEED
        if taxi:
            target = ZOOM_OUT_TAXI
        elif calm and not dead and self._still_at(self.t) is None:
            # At 10x the marker nearly always races and a moment is nearly always close: following both made the
            # zoom breathe in and out all the time. It holds a little out instead.
            target = ZOOM_OUT_FAST
        elif self.screen_speed > FAST_FROM:
            target = 1 - (1 - ZOOM_OUT_FAST) * clamp((self.screen_speed - FAST_FROM) / (FAST_TO - FAST_FROM))
        elif dead or self._still_at(self.t) is not None or self._moment_close():
            target = ZOOM_IN_CLOSE
        else:
            target = 1.0
        if jump or self.camera is None:
            self.camera = QPointF(head)
            self.world_cut = True
        else:
            tau = ZOOM_OUT_SECONDS if target < self.zoom else ZOOM_SECONDS
            self.zoom += (target - self.zoom) * smooth(dt, tau * (CALM_SLOWER if calm else 1))
            self.camera = lerp_point(self.camera, head, smooth(dt, FOLLOW_SECONDS))
            # Never let the marker drift out of the middle of the picture.
            scale = self._scale()
            area = self.picture_area()
            # Less room towards a column while screenshots stand there.
            left = self.keep[LEFT] * area.width() / scale
            right = self.keep[RIGHT] * area.width() / scale
            max_dy = KEEP_INSIDE * area.height() / scale
            self.camera = QPointF(min(max(self.camera.x(), head.x() - right), head.x() + left),
                                  min(max(self.camera.y(), head.y() - max_dy), head.y() + max_dy))
        self._apply_zoom()

    def _moment_close(self) -> bool:
        """True when the next moment comes within CLOSE_SECONDS of real time at the current pace."""
        if self.cue_index >= len(self.cues):
            return False
        return self.cues[self.cue_index].time - self.t < self.speed * BASE_SPEED * CLOSE_SECONDS

    def _switch_map(self, view: int, fade: bool = True) -> None:
        """Shows a map of its own, for a place the seamless world map does not show (fade: in from black)."""
        if self.diag is not None:
            self.diag.write(f"map {view}")
        scene = self._reset_scene()
        self.view_map = view
        self.view.set_world_rect(QRectF(0, 0, W, H))
        pixmap = self._pixmap(view)
        if pixmap is not None:
            # Smooth: a pixmap item draws nearest-neighbour by default (the view's render hint does not reach
            # it), which looked pixelated at the replay's zoom.
            self.view.place(scene.addPixmap(pixmap)).setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        else:
            self.view.place(scene.addRect(QRectF(0, 0, W, H), QPen(QColor(theme.BORDER)), QBrush(QColor(theme.PANEL))))
        self._fill_scene(view, fade)

    def _reset_scene(self) -> QGraphicsScene:
        """The view's scene, emptied. The markers are kept across maps (clear() would delete them). So are the
        route and the pins of the map left, and the world's pictures where the graphics card draws them, for when
        the replay comes back to it (_fill_scene, _show_world): making a long journey's route anew held the
        replay for one to two seconds at every return from an island in the sky (2026-11-16)."""
        scene = self.view.scene()
        keep = [self.marker] + [mark[2] for mark in self.companion_marks]
        if self.view_map is not None and self.route_item is not None and self.pins is not None:
            world = self.world if self.view_map == maps.WORLD and self.world and self.world.keepable else None
            self.route_item.rest()
            self.pins.clear_bursts()
            self._kept[self.view_map] = (self.route_item, self.pins, world)
            keep += [self.route_item, self.pins]
            if world is not None:
                world.detach()
        for item in keep:
            if item.scene() is scene:
                scene.removeItem(item)
        self.route_item = self.pins = None
        scene.clear()
        self.view.scene_cleared()
        return scene

    def _fill_scene(self, view: int, fade: bool) -> None:
        """The route, pins, marker and light on the new map art; the camera starts over (fade: in from black)."""
        scene = self.view.scene()
        kept = self._kept.pop(view, None)
        if kept is not None:                    # shown before: its route and pins as they were
            self.route_item, self.pins = kept[0], kept[1]
        else:
            self.route_item = RouteItem(self.route.segments(view, self.start, self.end), self.colors,
                                        self.ghost_spans)
            if self.view.gpu:
                self.route_item.use_gpu()       # all of it each frame on the graphics card, no layers
            elif not self.exporting:            # the video export has no time between frames: it draws within them
                self.route_item.idle = True
                self.route_item.on_painted = self._route_painted
            self.pins = PinsItem(self._pins_for(view))
        self.view.add(self.route_item)
        self.view.add(self.pins)
        self.view.add(self.marker)
        for _, _, item in self.companion_marks:
            self.view.add(item)
        self._add_sky(scene)
        self.camera = None
        self.last_head = None
        self._apply_zoom()
        if fade:
            self.cover_age = 0.0
            self.cover_effect.setOpacity(1.0)

    def _show_world(self, fade: bool = True) -> None:
        """Shows the seamless world map: every zone at once, the route and pins of the whole range on it
        (fade: in from black)."""
        if self.diag is not None:
            self.diag.write("map world")
        scene = self._reset_scene()
        self.view_map = maps.WORLD
        self.zone_now = None
        self.frame_size = None
        self.view.set_world_rect(QRectF(-W, -H, 3 * W, 3 * H))   # room to centre anywhere
        kept = self._kept.get(maps.WORLD)
        if kept is not None and kept[2] is not None:    # shown before: its pictures back on the scene
            self.world = kept[2]
            self.world.attach(self.view.root())
        else:
            self.world = WorldArt(scene, background=not self.exporting, gpu=self.view.gpu, root=self.view.root())
            cities = {r.map_id for r in self.route.zone_runs(self.start, self.end) if r.map_id in maps.CITIES}
            for city in sorted(cities):
                rect = maps.world_rect(city, self.route.map_infos)
                pixmap = self._soft_pixmap(city)
                if rect is not None and pixmap is not None:
                    self.world.add_city(city, pixmap, QRectF(rect[0] * W, rect[1] * H, (rect[2] - rect[0]) * W,
                                                       (rect[3] - rect[1]) * H))
        self._fill_scene(maps.WORLD, fade)

    def _after_break(self, point) -> bool:
        """True when point follows a break longer than VOYAGE_GAP (or nothing): no trip is shown then."""
        j = bisect.bisect_right(self.route.times, point.time) - 1
        return j <= 0 or point.time - self.route.points[j - 1].end > VOYAGE_GAP

    def _flight_line(self, color: QColor, width: float, style: Qt.PenStyle) -> QGraphicsPathItem:
        """An empty line on the map for a flight's course, at screen width."""
        pen = QPen(color, width)
        pen.setCosmetic(True)
        pen.setStyle(style)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        line = self.view.place(self.view.scene().addPath(QPainterPath(), pen))
        line.setZValue(3)
        return line

    def _start_world_voyage(self, old: int, new: int, point) -> bool:
        """A trip to the other continent on the seamless map: the camera pulls back until the world is in view,
        the player crosses the sea on an arc, and the camera dives in again. False if it is none."""
        if not self._crosses_continents(old, new) or self._after_break(point):
            return False
        voyage = self._crossing(new, self.t)
        if voyage is None:
            return False
        voyage.line = self._flight_line(VOYAGE_LINE, 3, Qt.PenStyle.DashLine)
        self.marker.set_mode("walk")
        self.voyage = voyage
        self._prepare_route(self.voyage)
        self._travel(0.0)
        return True

    def _crosses_continents(self, old: int | None, new: int | None) -> bool:
        ca, cb = self.route.continent_or_self(old), self.route.continent_or_self(new)
        return ca != cb and ca in maps.CONTINENT_IN_WORLD and cb in maps.CONTINENT_IN_WORLD

    def _crossing(self, new: int, arrive: float) -> _Voyage | None:
        """The trip to zone new on the other continent, arriving at time arrive, from where the camera is now."""
        spot = self.route.glide(arrive, maps.WORLD)
        xy = self.route.project(*spot, maps.WORLD) if spot else None
        frame = self._zone_frame(new)
        if xy is None or frame is None or self.last_head is None or self.camera is None:
            return None
        target = QPointF(xy[0] * W, xy[1] * H)
        start, end = self._scale(), self._scale(frame)
        over = min(self._map_fit(), start, end)
        return _Voyage(new, QPointF(self.camera), QRectF(0, 0, W, H).center(), target, start, over, end,
                       QPointF(self.last_head), target)

    def _prepare_route(self, voyage: _Voyage) -> None:
        """The route's layers for the trip's views, drawn while it pulls back (or ahead, _look_ahead)."""
        if self.route_item is not None:
            self.route_item.prepare(self._flight_views(voyage))

    @staticmethod
    def _flight_views(voyage: _Voyage) -> list[tuple[float, QPointF, bool]]:
        """(scale, centre, coarse) of the views a trip's camera needs layers for: from high up, the destination,
        and on the way out and in coarse ones, which fill in around the sharper layer while the camera rushes
        past. The coarse ones' scales are steps of COARSE_STEP up from the whole map's layer, the same whatever the
        camera's zoom when the trip was seen coming (_look_ahead), so the ones drawn ahead are the ones asked for."""
        out_end, in_start = voyage.out, voyage.out + voyage.across
        path = [dataclasses.replace(voyage, age=voyage.life * k / 60, line=None).camera() for k in range(61)]
        ladder = [COARSE_BASE * COARSE_STEP ** k for k in range(1, 8)]
        ways = []
        for near, ages in ((voyage.start_scale, (0, out_end)), (voyage.end_scale, (in_start, voyage.life))):
            stretch = [(s, c) for k, (s, c) in enumerate(path) if ages[0] <= voyage.life * k / 60 <= ages[1]]
            way = []
            for scale in reversed(ladder):
                if not (stretch and voyage.over_scale < scale * COARSE_STEP and scale < near):
                    continue
                # Centred where the camera is halfway through the stretch this one fills in.
                _, center = min(stretch, key=lambda sc: abs(math.log(sc[0] / (scale * COARSE_STEP ** 0.5))))
                way.append((scale, center, True))
            ways.append(way)
        # In the order they are needed: on the way out, high up, the destination, on the way in.
        return ways[0] + [(voyage.over_scale, voyage.over_center, False), (voyage.end_scale, voyage.end, False)] \
            + ways[1][::-1]

    def _teleport_plan(self, tp: Teleport, origin: QPointF):
        """(zone, origin, target, start scale, scale from high up, end scale) of a teleport's flight from origin;
        None if the destination's frame is unknown."""
        zone = self.route.view_for(self.route.point_at(tp.arrive))
        frame = self._zone_frame(zone) or self.frame_size
        if frame is None:
            return None
        target = QPointF(tp.target[0] * W, tp.target[1] * H)
        area = self.picture_area()
        start, end = self._scale(), self._scale(frame)
        dx, dy = abs(target.x() - origin.x()), abs(target.y() - origin.y())
        fit = min(area.width() / max(1e-6, dx * FLIGHT_MARGIN), area.height() / max(1e-6, dy * FLIGHT_MARGIN))
        return zone, origin, target, start, min(start * 0.8, end * 0.8, fit), end

    def _look_ahead(self) -> None:
        """A teleport or a trip to the other continent coming within PREPARE_AHEAD real seconds: the route's layers
        for its flight are drawn ahead (in the time between frames), so the camera's fast pull-back finds them
        ready."""
        if self.route_item is None or self.view_map != maps.WORLD or self.last_head is None or self.camera is None:
            return
        horizon = self.t + self.speed * BASE_SPEED * PREPARE_AHEAD
        i = bisect.bisect_left(self.teleport_departs, self.t)
        if i < len(self.teleports) and self.teleport_departs[i] <= horizon:
            if self.prepared_for != ("teleport", i):
                self.prepared_for = ("teleport", i)
                tp = self.teleports[i]
                plan = self._teleport_plan(tp, QPointF(self.last_head))
                if plan is not None:
                    zone, origin, target, start, over, end = plan
                    self._prepare_route(_Voyage(zone, QPointF(self.camera), lerp_point(origin, target, 0.5), target,
                                                start, over, end, origin, target,
                                                kind="spirit" if tp.spirit else "teleport"))
            return
        # The points coming into the horizon since the last frame: a step onto the other continent?
        scanned, self.scanned_to = self.scanned_to, horizon
        for p in self.route.points_in(max(self.t, scanned if scanned is not None else self.t), horizon):
            zone = self.route.view_for(p)
            last, self.scan_zone = self.scan_zone, (zone, p.end)
            if (last is not None and zone is not None and last[0] is not None and zone != last[0]
                    and p.time - last[1] <= VOYAGE_GAP and self._crosses_continents(last[0], zone)
                    and self.prepared_for != ("sea", p.time)):
                self.prepared_for = ("sea", p.time)
                voyage = self._crossing(zone, p.time)
                if voyage is not None:
                    self._prepare_route(voyage)
                return

    def _start_teleport(self, before: float) -> bool:
        """A teleport left between the last picture and now flies (seamless map): the camera pulls back until
        both ends are in view, the player crosses on a dotted arc and the camera dives in at the destination.
        False if none was crossed."""
        i = bisect.bisect_left(self.teleport_departs, before)
        if i >= len(self.teleports) or self.teleport_departs[i] >= self.t:
            return False
        tp = self.teleports[i]
        if self.camera is None or self.last_head is None:
            return False
        plan = self._teleport_plan(tp, QPointF(self.last_head))
        if plan is None:
            return False
        zone, origin, target, start, over, end = plan
        kind = "spirit" if tp.spirit else "teleport"
        color = GHOST_COLOR if tp.spirit else ARCANE_COLOR
        line = self._flight_line(with_alpha(color, 210), 2.6, Qt.PenStyle.DotLine)
        self.voyage = _Voyage(zone, QPointF(self.camera), lerp_point(origin, target, 0.5), target, start, over, end,
                              origin, target, line, kind=kind)
        self._prepare_route(self.voyage)
        self.t = self.rendered_t = float(tp.arrive)
        self.marker.set_mode("ghost" if tp.spirit else "flight")
        if self.pins:
            self.pins.burst(origin, color, "teleport")
        if not tp.spirit:
            self.sound.play("teleport")
        self._travel(0.0)
        return True

    # -- islands in the sky ----------------------------------------------------------------

    def _start_sky_trip(self, zone: int | None, point) -> bool:
        """Starts a trip through the clouds when the replay has just crossed between an island in the sky and the
        rest of the world (a portal up, or flying down). False if it is none or follows a long break."""
        here = self.zone_now if self.view_map == maps.WORLD else self.view_map
        if zone is None or here is None or zone == here or (zone in maps.SKY_ISLANDS) == (here in maps.SKY_ISLANDS):
            return False
        if self._after_break(point) or self.camera is None or self.last_head is None:
            return False
        portal = zone in maps.SKY_ISLANDS
        self.sky_trip = _SkyTrip(zone, portal, QPointF(self.last_head), QPointF(self.camera), self._scale())
        self.t = self.rendered_t = float(point.time)
        self.marker.set_mode("flight" if portal else "walk")
        if portal:
            if self.pins:
                self.pins.burst(QPointF(self.last_head), ARCANE_COLOR, "teleport")
            self.sound.play("teleport")
        self._sky_travel(0.0)
        return True

    def _map_fit(self) -> float:
        """The scale at which a whole map fills the picture (a zone map is never seen past its edges)."""
        area = self.picture_area()
        return min(area.width() / (W * 0.96), area.height() / (H * 0.96))

    def _sky_travel(self, dt: float) -> None:
        trip = self.sky_trip
        trip.age += dt
        lift = SKY_LIFT * self.picture_area().height()          # screen pixels
        if trip.age < SKY_RISE:
            f = trip.age / SKY_RISE
            self.clouds.set_amount(ease_in_out(f))
            scale = trip.start_scale * math.exp(math.log(SKY_HIGH) * 0.5 * ease_in_out(f))
            center = trip.start
            if self.view_map != maps.WORLD:
                scale = max(scale, min(trip.start_scale, self._map_fit()))
                center = lerp_point(trip.start, QPointF(W / 2, H / 2), ease_in_out(f) * 0.5)
            head = QPointF(trip.origin.x(), trip.origin.y() - lift / scale * ease_in(f))
            self._sky_frame(scale, center, head, 1 + (SKY_MARKER - 1) * ease_in(f))
            return
        if trip.target is None:
            self._sky_arrive(trip)
            trip.age = SKY_RISE             # the time spent loading the new map is not part of the parting
        f = clamp((trip.age - SKY_RISE - SKY_HOLD) / SKY_FALL)
        if f >= 1:
            self._sky_land(trip)
            return
        # Closed over the new map for a moment, then parting slowly at first: the change is never seen.
        self.clouds.set_amount(1 - clamp(f / 0.85) ** 1.3)
        e = ease_out(f)
        high = trip.end_scale * SKY_HIGH
        center = trip.end
        if self.view_map != maps.WORLD:
            high = max(high, min(trip.end_scale, self._map_fit()))
            center = lerp_point(QPointF(W / 2, H / 2), trip.end, clamp(e / 0.7))
        scale = geo_mix(high, trip.end_scale, e)
        head = QPointF(trip.target.x(), trip.target.y() - lift / scale * (1 - e))
        self._sky_frame(scale, center, head, SKY_MARKER - (SKY_MARKER - 1) * e)

    def _sky_frame(self, scale: float, center: QPointF, head: QPointF, size: float) -> None:
        before = self.marker.pos()
        self.marker.setPos(head)
        self.marker.setScale(size)
        self.marker.aim(head.x() - before.x(), head.y() - before.y())
        self.marker.show()
        self._set_view(scale, center)

    def _sky_arrive(self, trip: _SkyTrip) -> None:
        """Under the closed clouds: the destination's map, the player's place and the camera's view there."""
        self.clouds.set_amount(1.0)
        to = trip.to_view
        if self.seamless and maps.world_rect(to, self.route.map_infos) is not None:
            if self.view_map != maps.WORLD:
                self._show_world(fade=False)
            self.zone_now = to
            self.frame_size = self._zone_frame(to)
            spot = self.route.glide(self.t, maps.WORLD)
        else:
            self._switch_map(to, fade=False)
            spot = self.route.glide(self.t)
        xy = self.route.project(*spot, self.view_map) if spot else None
        trip.target = QPointF(xy[0] * W, xy[1] * H) if xy else QPointF(W / 2, H / 2)
        trip.end_scale = self._scale()
        trip.end = trip.target if self.view_map == maps.WORLD else self._zone_camera(trip.target)
        if self.route_item:
            self.route_item.set_time(self.t, None)
        if self.pins:
            self.pins.set_time(self.t, animate=False)
        self.marker.set_mode("flight" if trip.portal else "walk")
        self._set_caption(to, None)

    def _sky_land(self, trip: _SkyTrip) -> None:
        self.sky_trip = None
        self.clouds.set_amount(0.0)
        self.marker.setScale(1.0)
        if trip.portal and self.pins:
            self.pins.burst(trip.target, ARCANE_COLOR, "arrive")
        self.camera = None
        self._render(jump=True)

    # -- time of day -----------------------------------------------------------------------

    def _add_sky(self, scene: QGraphicsScene) -> None:
        self.sky = SkyItem()
        self.view.add(self.sky)
        self.sky.set_light(self.light or (1.0, 1.0, 1.0))

    def _update_light(self, dt: float, now: bool = False) -> None:
        """Lets the light drift towards the time of day at the current moment (at once after a jump)."""
        target = daylight.light_at(self.t) if self.daylight else daylight.DAY
        if now or self.light is None:
            self.light = target
        else:
            k = smooth(dt, LIGHT_SECONDS)
            self.light = tuple(a + (b - a) * k for a, b in zip(self.light, target))
        if self.sky is not None:
            self.sky.set_light(self.light)
        self.clouds.set_light(self.light)

    # -- the end ---------------------------------------------------------------------------

    def _finish(self) -> None:
        """The replay has reached its end: the credits roll (or the end title shows with the playing time)."""
        self._sync_controls()
        if self.driven:
            return                                  # the race window shows the result
        self.side_queue.clear()
        self._side_pictures.clear()
        self.side.fade_all()                        # the credits show their own pictures
        if self.credits_on and self._start_credits():
            return
        # Playing time in the range, breaks left out (as the level-up title's time since the level before).
        played = played_time(self.route, self.start, self.end)
        self.title.show_text(tr("cine.end"), life=10**9, subtitle=tr("cine.end_played", time=format_duration(played)))

    def _start_credits(self) -> bool:
        events = self.ctx.repo.events(self.character_id, limit=1_000_000)
        shots = [c.path for c in self.cues if c.kind == "screenshot" and c.path]
        journey = journey_credits.journey(self.route, events, self.levels, self.start, self.end, self.deaths,
                                          self.teleports, len(shots), self.still_spans)
        title, sections = journey_credits.sections(
            journey, self.char_name or tr("cine.title"), self.start, self.end,
            lambda m: self._zone_name(m, None) or "?", lambda i: self._zone_name(None, i) or "?")
        if not sections:
            return False
        self.still_note = 0.0                       # no standstill note over the credits
        if self.title.isVisible():                  # a last level-up or death title makes way
            self.title.life = min(self.title.life, self.title.age + FADE_SECONDS)
        step = max(1, len(shots) // 12 + (1 if len(shots) % 12 else 0))
        self.credits = CreditsOverlay(self.overlays, title, sections, shots[::step])
        self.credits.setGeometry(self.rect())
        self.credits.start(self.picture_area())
        self.controls.raise_()
        self._start_outro()
        if self.adventure_music and self.sound.music.active:
            self.music_now = None
            self.sound.music.play(None, CREDITS_MUSIC)   # the music chosen in the settings (the built-in theme)
        self._update_ambience(0.0, now=True)        # the ambience fades out under the credits
        return True

    def _advance_intro(self, dt: float) -> None:
        """The opening: the whole map under the character's title, then the camera dives to where the replay
        starts (the camera there is already set by the first picture), and the replay begins."""
        if self.intro == 0.0:
            level = self.levels.at(self.t)
            char = self.ctx.repo.character(self.character_id)
            details = (tr("char.details", level=level, race=char.race_name or "", cls=char.class_name or "").strip()
                       if char and level else "")
            self.title.show_text(self.char_name, INTRO_HOLD + INTRO_DIVE * 0.4, heading="Journey Forever",
                                 subtitle=details)
        self.intro += dt
        if self.camera is None or self.intro >= INTRO_HOLD + INTRO_DIVE:
            self.intro = None
            self.ramp = 0.0                 # set off gently
            self._apply_zoom()
            return
        end = self._scale()
        area = self.picture_area()
        start = min(max(area.width() / W, area.height() / H), end)   # the whole map, filling the picture
        f = ease_in_out((self.intro - INTRO_HOLD) / INTRO_DIVE)
        scale = geo_mix(start, end, f)
        # Straight in: the start's place on the screen moves evenly to the middle while the camera zooms.
        off = (QPointF(W / 2, H / 2) - self.camera) * (start * (1 - f) / scale)
        self._set_view(scale, self.camera + off)

    def _start_outro(self) -> None:
        """The camera pulls back until the whole replayed route is in view."""
        if self.route_item is None or not self.route_item.segs:
            return
        xs = [p.x() for seg in self.route_item.segs for p in seg[1]]
        ys = [p.y() for seg in self.route_item.segs for p in seg[1]]
        if not xs:
            return
        area = self.picture_area()
        bw, bh = max(1.0, max(xs) - min(xs)), max(1.0, max(ys) - min(ys))
        start = self._scale()
        whole = self._map_fit()                     # never past the map's edges
        end = min(start, max(whole, min(area.width() / (bw * OUTRO_MARGIN), area.height() / (bh * OUTRO_MARGIN))))
        here = self.view.to_world(QPointF(self.view.viewport().rect().center()))
        center = QPointF((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
        if self.view_map == maps.WORLD:             # the view stays on the world map
            center = self._clamp_to_map(center, end, area)
        self.outro = [start, QPointF(here), end, center, 0.0]

    def _advance_credits(self, dt: float) -> None:
        if self.credits is not None:
            self.credits.advance(dt)
        if self.outro is not None and self.outro[4] < OUTRO_SECONDS:
            self.outro[4] += dt
            a, ca, b, cb, age = self.outro
            f = ease_in_out(age / OUTRO_SECONDS)
            self._set_view(geo_mix(a, b, f), lerp_point(ca, cb, f))

    def _stop_credits(self) -> None:
        if self.credits is not None:
            self.credits.hide()
            self.credits.deleteLater()
            self.credits = None
        self.outro = None

    def credits_seconds(self) -> float:
        """Seconds the credits take (0 without them): the video export keeps going that long after the end."""
        return self.credits.duration() + 0.5 if self.credits is not None else 0.0

    # -- zone changes ----------------------------------------------------------------------

    def _take_snapshot(self) -> None:
        began = time.perf_counter()
        picture = self.view.picture()
        if self.diag is not None:
            self.diag.write(f"crossfade picture {picture.width()}x{picture.height()} px "
                            f"(scaling {picture.devicePixelRatioF():g}) in {(time.perf_counter() - began) * 1000:.0f} ms")
            self.diag.sizes("  with")
        self.snapshot.setPixmap(picture)
        self.snapshot.setGeometry(self.view.geometry())
        self.snapshot_age = 0.0
        self.snapshot_effect.setOpacity(1.0)
        self.snapshot.show()

    def _zone_camera(self, head: QPointF) -> QPointF:
        """Where a zone view centred on head really centres: the view stops at the map's edges."""
        return self._clamp_to_map(head, self._scale(), self.view.viewport().rect())

    @staticmethod
    def _clamp_to_map(center: QPointF, scale: float, screen) -> QPointF:
        """center moved so a view of screen's size (pixels) at scale shows nothing past the map's edges (centred
        where the map is smaller than the view)."""
        half_w, half_h = screen.width() / scale / 2, screen.height() / scale / 2
        x = min(max(center.x(), half_w), W - half_w) if W > 2 * half_w else W / 2
        y = min(max(center.y(), half_h), H - half_h) if H > 2 * half_h else H / 2
        return QPointF(x, y)

    def _travel(self, dt: float) -> None:
        voyage = self.voyage
        voyage.age += dt
        if voyage.age >= voyage.life:
            self.voyage = None
            if voyage.line is not None:
                self.view.scene().removeItem(voyage.line)
            if voyage.kind != "sea" and self.pins:
                self.pins.burst(voyage.target, GHOST_COLOR if voyage.kind == "spirit" else ARCANE_COLOR, "arrive")
            self.zone_now = voyage.to_view       # already there, on the same map
            self.frame_size = None
            self.camera = None
            self._render(jump=True)
            return
        scale, center = voyage.camera()
        voyage.update_line()
        before = self.marker.pos()
        self.marker.setPos(voyage.marker())
        self.marker.aim(self.marker.x() - before.x(), self.marker.y() - before.y())
        self._set_view(scale, center)

    def _pins_for(self, view: int) -> list[Pin]:
        """A pin for each cue that happened on this map (inside a dungeon: at its entrance)."""
        pins = []
        for cue in self.cues:
            spot = self.route.glide(cue.time)
            xy = self.route.project(*spot, view) if spot else None
            if xy is None:
                continue
            photo = cue.kind == "screenshot"
            if photo and not self._has_thumb(cue.path):
                continue
            tilt = (scatter(cue.time) & 0xFF) / 255 * 16 - 8
            pin = Pin(cue.time, QPointF(xy[0] * W, xy[1] * H), cue.glyph or "•", QColor(cue.color),
                      self._thumbs.get(cue.path) if photo else None, tilt,
                      None if photo else icons.of_event(cue.icon, cue.event_type), photo)
            if photo and pin.thumb is None:
                self._thumb_pins.setdefault(cue.path, []).append(pin)
            pins.append(pin)
        return pins

    def _has_thumb(self, path: str | None) -> bool:
        """Whether a screenshot's pin picture is (or will be) there; starts decoding it if needed."""
        if path in self._thumbs:
            return self._thumbs[path] is not None
        if self.images is None:
            self._thumbs[path] = load_thumbnail(path, QSize(96, 60), fill=True)
            return self._thumbs[path] is not None
        if not file_exists(path):
            self._thumbs[path] = None
            return False
        if path not in self._thumb_pins:
            self._thumb_pins[path] = []
            self.images.request(path, lambda image, path=path: self._thumb_loaded(path, image), QSize(96, 60),
                                fill=True)
        return True

    def _thumb_loaded(self, path: str, image) -> None:
        thumb = QPixmap.fromImage(image) if image is not None else None
        self._thumbs[path] = thumb
        for pin in self._thumb_pins.pop(path, []):
            pin.thumb = thumb
        if self.pins is not None:
            self.pins.update()

    def _soft_pixmap(self, view: int) -> QPixmap | None:
        """A map's art fading out towards its edges, to lie on a coarser map without showing its frame."""
        if view not in self._soft:
            pixmap = self._pixmap(view)
            self._soft[view] = world_art.soft_edges(pixmap) if pixmap is not None else None
        return self._soft[view]

    def _pixmap(self, view: int) -> QPixmap | None:
        if view not in self._art:
            art = find_art(view)
            pixmap = QPixmap(str(art)) if art else QPixmap()
            if not pixmap.isNull() and (pixmap.width() != W or pixmap.height() != H):
                pixmap = pixmap.scaled(W, H, Qt.AspectRatioMode.IgnoreAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
            self._art[view] = pixmap
        pixmap = self._art[view]
        return None if pixmap.isNull() else pixmap

    def _apply_zoom(self) -> None:
        vw, vh = self.view.viewport().width(), self.view.viewport().height()
        if vw <= 0 or vh <= 0 or self.voyage is not None or self.sky_trip is not None or self.intro is not None:
            return
        self._set_view(self._scale(), self.camera)

    def _set_view(self, scale: float, center: QPointF | None) -> None:
        """Shows the map at scale (screen pixels per map pixel) around center (None: where it is)."""
        self.view.set_camera(scale, center)
        self._update_world(scale)

    def _update_world(self, scale: float) -> None:
        """The seamless map's detail for the view as it is now. A flight's destination city fades in while the
        camera dives in (not after landing, close up on the coarse tiles), and a cut shows it at once."""
        if self.world is not None and self.view_map == maps.WORLD:
            zone, voyage = self.zone_now, self.voyage
            if voyage is not None and voyage.age >= voyage.out + voyage.across:
                zone = voyage.to_view
            self.world.update(self.view.visible_world(), scale,
                              zone, 0.0 if self.world_cut else self.frame_dt)
        self.world_cut = False

    def _zone_name(self, map_id: int | None, instance_id: int | None) -> str | None:
        if instance_id is not None:
            return self.route.instance_name(instance_id)
        if map_id is None:
            return None
        return maps.zone_name(map_id, self.route.map_infos)

    def _set_caption(self, zone: int | None, dungeon: str | None) -> None:
        zone_name = self._zone_name(zone, None) or ""
        level = self.levels.at(self.t)
        left = f"<span style='color:{self.char_color}; font-weight:bold'>{self.char_name}</span>"
        if level:
            left += f"<br><span style='color:{theme.MUTED}; font-size:11pt'>{tr('cine.level', level=level)}</span>"
        self.xp_bar.set_target(*self.experience.values(self.t))
        where = (f"<span style='color:{theme.GOLD}'>{dungeon}</span><span style='color:{theme.MUTED}'>  ·  "
                 f"{zone_name}</span>") if dungeon else f"<span style='color:#e6c77a'>{zone_name}</span>"
        right = f"{where}<br><span style='color:{theme.MUTED}; font-size:11pt'>{format_datetime(int(self.t))}</span>"
        changed = False
        for label, text in ((self.caption, left), (self.place, right)):
            if text != label.text():
                label.setText(text)
                changed = True
        if changed:
            self._layout_bars()

    # -- overlays --------------------------------------------------------------------------

    def _show_cue(self, cue: Cue) -> None:
        if self.pins and self.marker.isVisible():
            kind = "level" if cue.kind == "level" else "death" if cue.event_type == "player_died" else "event"
            color = QColor(theme.GOLD) if kind == "level" else DEATH_COLOR if kind == "death" else QColor(cue.color)
            self.pins.burst(self.marker.pos(), color, kind)
        if cue.kind == "level" and cue.level is not None:
            self.title.show_text(tr("cine.level", level=cue.level), LEVEL_SECONDS, heading=tr("cine.banner.level_up"),
                                 subtitle=self._level_subtitle(cue), tone="level")
            if self.sound.play("level_up"):
                self.sound.music.duck(LEVEL_DUCK)
            return
        if cue.event_type == "player_died":
            # A moment of silence: the replay holds on a dark red title while the colour drains away.
            self.title.show_text(self.char_name or tr("cine.banner.player_died"), DEATH_SECONDS,
                                 heading=tr("cine.banner.player_died"),
                                 subtitle="  ·  ".join(p for p in (cue.cause, cue.place) if p), tone="death")
            if not self.driven:             # (a race goes on)
                self.hold = DEATH_HOLD
            self.ramp = 0.0
            if self.sound.play("death"):
                self.sound.music.duck(DEATH_HOLD + 1.5)
            return
        self.sound.play({"achievement_earned": "achievement", "zone_discovered": "discovery"}.get(cue.event_type,
                                                                                                "event"))
        if cue.has_screenshot:
            return                          # its picture follows, under a banner that says the same
        toast = AchievementToast(self.overlays, cue, TOAST_SECONDS)
        self.toasts.append(toast)
        while len(self.toasts) > MAX_TOASTS:
            self._drop_toast(self.toasts.pop(0))
        self._layout_toasts()
        toast.show()
        for widget in (self.title, self.photo, self.controls):
            if widget.isVisible():
                widget.raise_()

    def _level_subtitle(self, cue: Cue) -> str:
        """Where, and the playing time since the level before (breaks left out)."""
        parts = [cue.place] if cue.place else []
        i = bisect.bisect_left(self.levels.times, cue.time)
        if i > 0 and not self.driven:       # (a race's half is narrow, and its clock says it)
            took = played_time(self.route, self.levels.times[i - 1], cue.time)
            if took >= 60:
                parts.append(tr("cine.level_took", time=format_duration(took), level=self.levels.levels[i - 1]))
        return "  ·  ".join(parts)

    def _title_busy(self) -> bool:
        """True while a level-up or death title has not been shown for LEVEL_HOLD seconds yet."""
        return self.title.isVisible() and self.title.age < LEVEL_HOLD and self.title.life <= LEVEL_SECONDS

    def _show_photo(self, cue: Cue) -> None:
        """A big screenshot: the replay pauses while it flies out from where it was taken, large in the middle."""
        if self.title.isVisible() and self.title.life <= LEVEL_SECONDS:
            self.title.life = min(self.title.life, self.title.age + FADE_SECONDS)   # makes way for the picture
        if self._show_large(cue, self._spot_on_screen(cue.time), PHOTO_SECONDS):
            self.sound.play("screenshot")

    def _show_large(self, cue: Cue, origin: QPointF, life: float) -> bool:
        """The picture large in the middle for life seconds, flying out from origin; False if it cannot be read."""
        pixmap = QPixmap(cue.path)
        if pixmap.isNull():
            return False
        area = self.picture_area()
        # Big enough for the polaroid at its largest, small enough to draw quickly at every frame.
        pixmap = pixmap.scaled(int(area.width() * 0.75), int(area.height() * 0.95), Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
        self.photo.show_cue(cue, pixmap, origin, area)
        self.photo.life = life
        self.photo_on = True
        self.controls.raise_()
        return True

    def _hide_photo(self) -> None:
        if self.photo_on:
            self.ramp = 0.0                 # get back to speed gently
        self.photo_on = False
        self.enlarged = False
        self.photo.life = PHOTO_SECONDS
        self.photo.hide()

    # -- screenshots in the columns at the sides ----------------------------------------------------

    def _queue_side(self, cue: Cue) -> None:
        self.side_queue.append(cue)
        if (self.images is not None and cue.path and cue.path not in self._side_pictures
                and cue.path not in self._side_pending):
            self._side_pending.add(cue.path)
            width = self._side_width()
            self.images.request(cue.path, lambda image, path=cue.path: self._side_loaded(path, image),
                                QSize(width, width))

    def _side_loaded(self, path: str, image) -> None:
        self._side_pending.discard(path)
        if any(c.path == path for c in self.side_queue):       # not after a jump emptied the queue
            self._side_pictures[path] = QPixmap.fromImage(image) if image is not None else None

    def _advance_side(self, dt: float) -> None:
        """Ages the side pictures and lets the next waiting one land (SIDE_GAP after the one before); the
        camera makes room towards a column while pictures stand there."""
        self.side.advance(dt)
        self.side_gap += dt
        while self.side_queue and self.side_gap >= SIDE_GAP:
            landed = self._land_side(self.side_queue[0])
            if landed is None:
                break                       # its picture is still being decoded
            self.side_queue.pop(0)
            if landed:
                self.side_gap = 0.0
        for column in (LEFT, RIGHT):
            target = SIDE_KEEP_INSIDE if self.side.occupied(column) else KEEP_INSIDE
            self.keep[column] += (target - self.keep[column]) * smooth(dt, SIDE_KEEP_SECONDS)

    def _side_width(self) -> int:
        return int(self.width() * SIDE_WIDTH * self.devicePixelRatioF() * 1.1)

    def _land_side(self, cue: Cue) -> bool | None:
        """The picture flies from where it was taken to a column; False if its file cannot be read, None while
        it is still being decoded."""
        if self.images is None:
            pixmap = load_thumbnail(cue.path, QSize(self._side_width(), self._side_width()))
        elif cue.path in self._side_pictures:
            pixmap = self._side_pictures[cue.path]
            if not any(c.path == cue.path for c in self.side_queue[1:]):
                del self._side_pictures[cue.path]               # no other picture waiting needs it
        else:
            return None
        if pixmap is None:
            return False
        self.side.add(cue, pixmap, self._spot_on_screen(cue.time))
        self.sound.play("screenshot")
        return True

    def _spot_on_screen(self, t: float) -> QPointF:
        """Where the player was at t, on the screen (the marker, or the middle, if that is out of view)."""
        area = self.picture_area()
        spot = self.route.glide(t)
        xy = self.route.project(*spot, self.view_map) if spot and self.view_map is not None else None
        if xy is not None:
            point = self.view.from_world(QPointF(xy[0] * W, xy[1] * H))
            if area.contains(point):
                return point
        if self.marker.isVisible():
            point = self.view.from_world(self.marker.pos())
            if area.contains(point):
                return point
        return area.center()

    def _clicked(self, pos: QPointF) -> None:
        """A click on a side picture pauses and shows it large in the middle; another click goes on."""
        if self.driven:
            return                          # a race never pauses one half
        if self.enlarged:
            self._close_enlarged()
            return
        card = self.side.hit(pos) if self.side.isVisible() and not self.photo_on else None
        if card is not None and self._show_large(card.cue, self.side.screen_rect(card).center(), 10.0 ** 9):
            self.enlarged = True            # until the next click

    def _close_enlarged(self) -> None:
        """The large picture flies back to its column (its banner first)."""
        if self.photo_on and self.enlarged:
            self.photo.life = min(self.photo.life, self.photo.age + PhotoOverlay.FLY * 1.4 + 0.1)

    @staticmethod
    def _drop_toast(toast: AchievementToast) -> None:
        # Hidden first: the video export never returns to the event loop, so deleteLater alone would leave
        # the alert standing in the picture for the rest of the video.
        toast.hide()
        toast.deleteLater()

    def _age_overlays(self, dt: float) -> None:
        self.clouds.advance(dt)
        for toast in list(self.toasts):
            if not toast.advance(dt):
                self.toasts.remove(toast)
                self._drop_toast(toast)
                self._layout_toasts()
        self.title.advance(dt)
        self.xp_bar.advance(dt)
        self._update_still(dt)
        if self.frame.advance(dt):
            self._layout_bars()
            self._layout_still()
        self.marker.tick(dt)
        if self.route_item:
            self.route_item.advance_phase(dt)
        if self.pins:
            self.pins.tick(dt)
        if self.snapshot.isVisible():
            self.snapshot_age += dt
            self.snapshot_effect.setOpacity(max(0.0, 1 - self.snapshot_age / CROSS_SECONDS))
            if self.snapshot_age >= CROSS_SECONDS:
                self.snapshot.hide()
        if self.cover_age < FADE_SECONDS * 2:
            self.cover_age += dt
            self.cover_effect.setOpacity(max(0.0, 1 - self.cover_age / FADE_SECONDS))
        self._age_controls(dt)


_open: list[QWidget] = []


def keep_open(window: QWidget) -> QWidget:
    """Keeps a top-level window alive while it is open (it has no parent that would)."""
    _open.append(window)
    window.destroyed.connect(lambda *_: _open.remove(window) if window in _open else None)
    return window


def open_cinematic(ctx, character_id: str, start: int, end: int, speed: int = 4) -> CinematicWindow:
    """The cinematic mode for [start, end] in full screen, coloured as chosen in the settings; it fades in."""
    window = keep_open(CinematicWindow(ctx, character_id, start, end, speed, ctx.map_colors))
    if motion.enabled(ctx.config):
        window.setWindowOpacity(0.0)
        fade = QPropertyAnimation(window, b"windowOpacity", window)
        fade.setDuration(OPEN_FADE_MS)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.Type.InOutQuad)
        fade.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)
    window.showFullScreen()
    return window
