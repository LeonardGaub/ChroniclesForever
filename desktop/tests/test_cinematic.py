"""Cinematic mode: cue script, teleport breaks and gliding in the route, and a headless run of the window."""

import dataclasses
import math
import os

import pytest
from conftest import event as E

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402

from forever_chronicle.domain.cinematic import Levels, banner, build_cues  # noqa: E402
from forever_chronicle.i18n import tr  # noqa: E402
from forever_chronicle.domain.route import Route  # noqa: E402
from forever_chronicle.storage.repository import PositionPoint  # noqa: E402
from forever_chronicle.ui import cinematic as cine  # noqa: E402
from forever_chronicle.ui.cinematic import CinematicWindow  # noqa: E402


def P(t, x=0.5, y=0.5, map_id=1413):
    return PositionPoint(t, None, map_id, x, y, None, False)


def test_route_breaks_at_teleports_and_glides():
    route = Route([P(0, 0.1), P(2, 0.11), P(4, 0.9), P(6, 0.91)])
    assert len(route.segments(1413)) == 2, "a step faster than any mount is a teleport"
    assert route.glide(1) == (1413, pytest.approx(0.105), 0.5), "the marker moves along a connected line"
    assert route.glide(3)[1] in (0.11, 0.9), "no gliding across a teleport"


def test_cues_and_levels(tmp_path):
    shot = tmp_path / "WoWScrnShot_101426_120000.jpg"
    QImage(40, 30, QImage.Format.Format_RGB32).save(str(shot))
    events = [E(100, "level_up", level=5), E(200, "quest_completed", title="x"), E(300, "player_died"),
              E(400, "level_up", level=6)]
    shots = [{"captured_at": 105, "requested_at": 100, "file_path": str(shot), "trigger_type": "level",
              "first_event_id": "e100"},
             {"captured_at": 305, "requested_at": 300, "file_path": str(tmp_path / "missing.jpg"),
              "trigger_type": "death", "first_event_id": "e300"}]
    cues = build_cues(events, shots, 0, 350)
    assert [(c.time, c.kind) for c in cues] == [(100, "level"), (105, "screenshot"), (300, "event")]
    assert cues[0].level == 5 and cues[1].path == str(shot), "quests are left out, missing files too"
    assert cues[0].has_screenshot and not cues[2].has_screenshot,         "an event knows its screenshot is shown (no toast), not when the file is missing"
    assert (cues[1].heading, cues[1].title, cues[1].level) == (tr("cine.banner.level_up"), tr("cine.level", level=5), 5), \
        "the screenshot's banner names what happened"
    assert banner(None, "manual") == (tr("cine.banner.screenshot"), tr("trigger.manual"), "")
    assert (cues[2].heading, cues[2].event_type) == (tr("cine.banner.player_died"), "player_died"),         "event cues carry their toast's banner"
    levels = Levels(events, current=9)
    assert (levels.at(50), levels.at(100), levels.at(399), levels.at(500)) == (4, 5, 5, 6)
    assert Levels([], current=9).at(50) == 9


def test_cinematic_window_plays_with_screenshots(app, ctx, imported, tmp_path, monkeypatch):
    cid = ctx.repo.list_characters()[0].character_id
    points = ctx.repo.positions(cid)
    start, end = points[0].time, max(p.end for p in points)

    # A screenshot file for a moment within the route.
    shot = tmp_path / "shot.png"
    image = QImage(320, 200, QImage.Format.Format_RGB32)
    image.fill(QColor("#336699"))
    image.save(str(shot))
    row = next(r for r in ctx.repo.screenshots(cid, only_files=True))
    ctx.repo.set_screenshot_file(cid, row["screenshot_id"], str(shot), "matched")
    shot_time = row["captured_at"] or row["requested_at"]
    if not start <= shot_time <= end:
        start = min(start, shot_time)

    # Every kind large, so the replay pauses for the screenshot (tests/test_cinematic_shots.py: the side columns).
    from forever_chronicle.domain.cinematic import SHOT_KINDS
    ctx.config.extra["cine_big_shots"] = list(SHOT_KINDS)
    window = CinematicWindow(ctx, cid, start, end, speed=10)
    window.resize(1200, 800)
    window.show()
    window.timer.stop()                          # drive it by hand
    assert any(c.kind == "screenshot" for c in window.cues)
    before = window.route_item.painted() if window.route_item else 0
    saw_photo = False
    for _ in range(2000):
        window.advance(0.1)
        saw_photo = saw_photo or window.photo_on
        if window.ended:
            break
    assert window.ended and saw_photo, "plays to the end and pauses for the screenshot"
    assert "screenshot" in ctx.sound.played, "the picture comes with a shutter sound"
    assert ctx.sound.music.active, "the music plays while the window is open"
    assert window.route_item.painted() > before
    image = QImage(400, 300, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    window.view.scene().render(painter)          # exercises the route painting
    painter.end()
    assert window.pins.shown, "events leave pins on the map"
    window.images.wait()                         # the polaroids' pictures are decoded in the background
    assert any(pin.thumb is not None for pin in window.pins.pins), "a screenshot leaves a small polaroid"
    event = next((c for c in window.cues if c.kind == "event" and c.event_type != "player_died"), None)
    if event:
        window._show_cue(dataclasses.replace(event, has_screenshot=True))
        assert not window.toasts, "no toast when the event's screenshot follows with the same banner"
        window._show_cue(dataclasses.replace(event, has_screenshot=False))
        assert window.toasts and window.pins.bursts, "an event slides in as a toast and flashes on the map"
        first = window.toasts[0]
        for _ in range(cine.MAX_TOASTS):
            window._show_cue(dataclasses.replace(event, has_screenshot=False))
        assert first not in window.toasts and first.isHidden(), \
            "pushed out: hidden at once (the video export never gets to deleteLater)"
    level = next((c for c in window.cues if c.kind == "level"), None)
    if level:
        ctx.sound.played.clear()
        ctx.sound._last.clear()
        window._show_cue(level)
        assert list(ctx.sound.played) == ["level_up"] and ctx.sound.music.duck_left > 0,             "a level-up plays the fanfare and lowers the music under it"
    death = next((c for c in window.cues if c.event_type == "player_died"), None)
    if death:
        window.toasts.clear()
        window._show_cue(death)
        assert window.title.tone == "death" and window.hold > 0 and not window.toasts, \
            "a death holds the replay on a dark red title instead of a toast"
        window.hold = 0.0
    window.seek(start)
    assert not window.ended and window.t == start
    assert not window.toasts and not window.pins.bursts, "a jump clears toasts and bursts of another moment"

    # Controls: hidden until the mouse moves, gone again after a moment without movement.
    assert not window.controls.isVisible()
    window.wake_controls()
    assert window.controls.isVisible()
    for _ in range(int((3 + 1) / 0.1)):
        window.advance(0.1)
    assert not window.controls.isVisible(), "controls fade out without mouse movement"
    window.toggle_pause()
    assert window.paused and window.play_button.text() == "▶"
    before = window.t
    window.advance(1.0)
    assert window.t == before, "paused"
    window.toggle_pause()
    window.set_speed(10)
    assert [b.isChecked() for _, b in window.speed_buttons] == [False, False, False, True]
    target = (start + end) / 2
    window._seek_from_bar(target)
    assert window.t == target and window.bar.value == pytest.approx(window.bar.timeline.to_value(target))

    # Slower shortly before a screenshot, full speed far from it.
    shot_cue = next(c for c in window.cues if c.kind == "screenshot")
    window.seek(shot_cue.time - 5)
    near = window.pace()
    window.still_mode = "normal"            # far from it: full speed, unless standing still
    window.seek(shot_cue.time - 10 * 60 * 10)
    assert near < 0.5 and (window.pace() == 1.0 or window.t < start + 1), (near, window.pace())

    # A screenshot right after a level-up waits until the level-up title has been seen.
    from forever_chronicle.domain.cinematic import Cue
    from forever_chronicle.ui.cinematic import LEVEL_HOLD
    t0 = int(shot_cue.time) - 600
    window.seek(t0)
    window.paused = False
    level = Cue(t0, "level", "x", "▲", "#ffd100", level=7, event_type="level_up")
    window.cues = window.cues[:window.cue_index] + [
        dataclasses.replace(shot_cue, time=t0 + 1)] + window.cues[window.cue_index:]
    window.cue_times = [c.time for c in window.cues]
    window._show_cue(level)
    window.advance(0.1)
    assert window.pending_photo is not None and not window.photo_on, "the picture waits for the title"
    held = window.t
    waited = 0.1
    while not window.photo_on and waited < 10:
        window.advance(0.1)
        waited += 0.1
    assert window.photo_on and waited >= LEVEL_HOLD - 0.2 and window.t == held, (waited, window.t, held)
    window.seek(start)

    # M turns the music off and on; the choice is kept.
    window.toggle_music()
    assert not ctx.config.music and not ctx.sound.music.active and not window.music_button.isChecked()
    window.toggle_music()
    assert ctx.config.music and ctx.sound.music.active and window.music_button.isChecked()
    window.close()
    assert not ctx.sound.music.active, "the music fades out with the window"


def test_timeline_collapses_breaks():
    route = Route([P(0), P(100), P(1000), P(1100)])
    tl = route.timeline(0, 1100, gap=300)
    assert tl.total == 200 and tl.breaks() == [100]
    assert tl.to_value(1050) == 150 and tl.to_time(150) == 1050 and tl.to_value(500) == 100


def test_route_colors_match_the_addon():
    from forever_chronicle.domain.route_colors import RouteColors, zone_colors, hex_color, PALETTE, ROUTE, TAXI

    levels = Levels([E(100, "level_up", level=5), E(200, "level_up", level=6)])
    by_level = RouteColors("level", levels, [0, 150])
    assert by_level.at(50) == hex_color(PALETTE[3]), "level 4 before the first level-up"
    assert by_level.at(150) == hex_color(PALETTE[4]) and by_level.at(250) == hex_color(PALETTE[5])
    assert by_level.at(150, taxi=True) == hex_color(TAXI) == "#69ccf0", "flight paths stay blue"
    assert by_level.runs([90, 110, 120, 210]) == [(0, 2, "#ffffff"), (2, 3, "#ff9e1a")], \
        "a line takes the colour of the moment it ends at"
    by_session = RouteColors("session", levels, [150, 0])
    assert (by_session.key_at(10), by_session.key_at(160)) == (1, 2)
    assert RouteColors("plain", levels, []).at(150) == hex_color(ROUTE) == "#ffd100"
    assert RouteColors("bogus", levels, []).mode == "level"

    from types import SimpleNamespace
    seg = SimpleNamespace(taxi=False, points=[(50, 0, 0), (120, 0, 0), (250, 0, 0)])
    assert [label for _, label in by_level.legend([seg])] == [tr("cine.level", level=n) for n in (4, 5, 6)], \
        "the legend lists levels reached inside a segment, not only at its ends"
    assert len(by_session.legend([seg])) == 2

    route = Route([P(0, map_id=1), P(10, map_id=1), P(20, map_id=2),
                   PositionPoint(30, None, None, None, None, 48, False), P(40, map_id=1)])
    runs = route.zone_runs(0, 40)
    assert [(r.start, r.map_id, r.instance_id) for r in runs] == [(0, 1, None), (20, 2, None), (30, None, 48),
                                                                   (40, 1, None)]
    color = zone_colors(runs)
    assert color(runs[0]) == color(runs[3]) == "#9e7840" and color(runs[1]) == "#54854d"
    assert color(runs[2]) == "#382e47", "dungeons are dark"


def test_voyage_camera_and_crossing():
    from PySide6.QtCore import QPointF
    from forever_chronicle.ui.cinematic import VOYAGE_OUT, VOYAGE_TRAVEL, _Voyage

    v = _Voyage(1420, QPointF(10, 20), QPointF(50, 50), QPointF(90, 80), 8.0, 1.0, 4.0,
                QPointF(0, 100), QPointF(200, 100))
    assert v.camera() == (pytest.approx(8.0), QPointF(10, 20)) and v.marker() == QPointF(0, 100),         "starts where the old zone's view is"
    v.age = VOYAGE_OUT + VOYAGE_TRAVEL / 2
    assert v.camera() == (1.0, QPointF(50, 50)), "both continents in view while crossing"
    assert v.marker().y() < 100 and v.marker().x() == pytest.approx(100), "the crossing bulges northwards"
    v.age = v.life
    scale, center = v.camera()
    assert scale == pytest.approx(4.0) and center == QPointF(90, 80) and v.marker() == QPointF(200, 100),         "ends exactly where the new zone's view takes over"


def test_short_zone_visits_slow_the_replay_down():
    from types import SimpleNamespace

    def zone(a, b, map_id):
        return [P(t, 0.5, 0.5, map_id) for t in range(a, b, 5)]

    # A long visit, a step into another zone and back, three quick zones, then a long visit again.
    points = (zone(0, 3000, 1) + zone(3000, 3010, 2) + zone(3010, 6000, 1) + zone(6000, 6120, 3)
              + zone(6120, 6400, 4) + zone(6400, 6420, 5) + zone(6420, 12000, 6))
    window = SimpleNamespace(route=Route(points), start=0, end=12000, speed=10, t=0.0)
    window._zone_visits = lambda: cine.CinematicWindow._zone_visits(window)
    window._update_zone_share = lambda dt, now=False: cine.CinematicWindow._update_zone_share(window, dt, now)
    visits = window._zone_visits()
    assert [(a, b) for a, b, _ in visits] == [(0, 6000), (6000, 6120), (6120, 6400), (6400, 6420),
                                              (6420, 12000)], "the step into zone 2 and back is no visit"
    rate = 10 * cine.BASE_SPEED
    assert visits[0][2] > rate and visits[-1][2] > rate, "long visits play at the chosen speed"
    assert visits[1][2] == cine.BASE_SPEED, "never slower than 1×"
    assert visits[2][2] == pytest.approx(280 / cine.ZONE_SECONDS), "each zone stays on screen for a while"
    assert visits[3][2] == math.inf, "too short to be readable at any speed: not slowed down"

    window.zone_visits, window.zone_visit_starts = visits, [a for a, _, _ in visits]
    window.zone_share = 1.0
    window._update_zone_share(0.0, now=True)
    assert window.zone_share == 1.0
    window.t = 6000 - rate * cine.ZONE_AHEAD / 2
    window._update_zone_share(0.0, now=True)
    assert window.zone_share == pytest.approx(1 / 10), "slow already shortly before the next zone"
    window.t = 7000
    window._update_zone_share(0.1)
    assert 0.1 < window.zone_share < 0.5, "back to speed gently"


def test_flights_fly_at_one_speed_along_their_course():
    from types import SimpleNamespace

    class Flat(Route):                      # a zone's coordinates stand for the world map's
        def project(self, map_id, x, y, view):
            return (x, y) if x is not None else None

    def taxi(t, x, until=None, map_id=1):
        return dataclasses.replace(P(t, x, 0.5, map_id), until=until, taxi=True)

    # On foot; a flight recorded unevenly (steps of one to three seconds, a hold on one point); on foot in another
    # zone; a short hop; on foot again.
    flight = [taxi(600, 0.10), taxi(602, 0.11), taxi(603, 0.13), taxi(606, 0.14, until=620), taxi(622, 0.20),
              taxi(640, 0.30)]
    points = ([P(t, 0.1, 0.5, 1) for t in range(0, 600, 5)] + flight + [P(642, 0.3, 0.5, 2), P(990, 0.3, 0.5, 2)]
              + [taxi(1000, 0.30, map_id=2), taxi(1010, 0.32, map_id=2)] + [P(1012, 0.32, 0.5, 3), P(3000, 0.32, 0.5, 3)])
    window = SimpleNamespace(route=Flat(points), start=0, end=3000, speed=4, t=0.0, ramp=10.0, still_mode="play",
                             cues=[], cue_index=0, zone_share=0.1)
    window._measure_flight = lambda times: cine.CinematicWindow._measure_flight(window, times)
    flights = cine.CinematicWindow._flight_paths(window)
    assert [(f.begin, f.end) for f in flights] == [(600, 642), (1000, 1012)], "to the first point after landing"
    first = flights[0]
    assert first.length == pytest.approx(0.2 * cine.W)
    assert first.time_at(first.distance_at(610)) == 620, "a hold on a point is passed at once"

    speed = cine.FLIGHT_SPEED * window.speed / cine.FLIGHT_AT
    dt, t, steps, xs = 0.05, 600.0, 0, []
    while t < first.end:
        t = first.time_at(first.distance_at(t) + speed * dt)
        xs.append(window.route.glide(t, cine.maps.WORLD)[1] * cine.W)
        steps += 1
    moved = [b - a for a, b in zip(xs, xs[1:-1])]
    assert moved and all(m == pytest.approx(speed * dt) for m in moved), "the same distance in every frame"
    assert steps == pytest.approx(first.length / speed / dt, abs=1), "a flight's time follows its length"
    assert cine.CinematicWindow.pace(window, first) == 1.0, "short zone visits do not slow a flight down"

    unknown = Route(flight + [P(642, 0.3, 0.5, 2)])
    window.route, window.start, window.end = unknown, 600, 642
    measured = cine.CinematicWindow._flight_paths(window)[0]
    assert measured.length / cine.FLIGHT_SPEED == cine.FLIGHT_SECONDS, \
        "a flight off the world map takes FLIGHT_SECONDS at FLIGHT_AT×"

    window.route, window.start, window.end = Flat(points), 0, 3000
    visits = cine.CinematicWindow._zone_visits(window)
    assert [a for a, _, _ in visits] == [0, 642, 1012], "flying over a zone is no visit"


def test_deaths_from_the_route():
    from forever_chronicle.domain.cinematic import NO_ROUTE_DEATH, SPIRIT_HEALER, death_spans

    # Unknown zone geometry: one map unit is 0.1 continent widths (route.UNKNOWN_ZONE_SCALE).
    corpse_run = [P(90, 0.49), P(100, 0.5), P(110, 0.5), P(128, 0.5),
                  P(130, 0.8, 0.8),                                  # released: the graveyard, far away at once
                  P(150, 0.7, 0.7), P(170, 0.6, 0.6), P(190, 0.52, 0.52), P(200, 0.45)]
    d = death_spans([E(100, "player_died")], Route(corpse_run))[0]
    assert (d.time, d.released, d.revived) == (100, 130, 190), "back to life on reaching the body"
    assert d.dead(150) and d.ghost(150) and d.dead(110) and not d.ghost(110) and not d.dead(190)

    rezzed = [P(290, 0.3), P(300, 0.3), P(320, 0.3), P(340, 0.35), P(350, 0.4)]
    d = death_spans([E(300, "player_died")], Route(rezzed))[0]
    assert (d.released, d.revived) == (None, 340), "brought back where the body lay: alive on moving on"

    healer = [P(90, 0.5), P(100, 0.5), P(128, 0.5), P(130, 0.8, 0.8), P(200, 0.82, 0.8), P(400, 0.9, 0.8)]
    d = death_spans([E(100, "player_died")], Route(healer))[0]
    assert (d.released, d.revived) == (130, 130 + SPIRIT_HEALER), "never walked back: the spirit healer"

    dungeon = [P(90, 0.5), PositionPoint(100, 120, None, None, None, 36, False), P(150, 0.5, 0.2),
               PositionPoint(250, 300, None, None, None, 36, False)]
    d = death_spans([E(110, "player_died")], Route(dungeon))[0]
    assert (d.released, d.revived) == (150, 250), "out of the dungeon to the graveyard, and back in"

    assert death_spans([E(5000, "player_died")], Route(corpse_run))[0].revived == 5000 + NO_ROUTE_DEATH


def test_standstills():
    from forever_chronicle.domain.cinematic import STILL_EDGE, still_spans

    afk = [P(t, 0.5) for t in range(0, 302, 2)]                                     # 5 minutes on one spot
    walk = [P(310 + t, 0.6 + t * 0.002) for t in range(0, 60, 2)]
    short = [P(400 + t, 0.9) for t in range(0, 60, 2)]                                # a minute only
    spans = still_spans(Route(afk + walk + short), 0, 1000)
    assert spans == [(0 + STILL_EDGE, 300 - STILL_EDGE)], spans
    assert still_spans(Route(afk), 100, 200) == [(100 + STILL_EDGE, 200 - STILL_EDGE)], "cut to the range"
    long_point = [PositionPoint(0, 500, 1413, 0.5, 0.5, None, False), P(510, 0.6)]
    assert still_spans(Route(long_point), 0, 600) == [(STILL_EDGE, 500 - STILL_EDGE)], "one point standing long"
    hunt = [P(t, 0.5 + (0.004 if t % 4 else 0)) for t in range(0, 302, 2)]        # 5 minutes running round a camp
    assert still_spans(Route(hunt), 0, 400) == [], "fighting round one camp: always moving"
    step = [P(t, 0.5 + (0.0001 if t >= 150 else 0)) for t in range(0, 302, 2)]     # one step after 2.5 minutes
    assert still_spans(Route(step), 0, 400) == [(STILL_EDGE, 148 - STILL_EDGE), (150 + STILL_EDGE, 300 - STILL_EDGE)], \
        "a single step ends a standstill"


def test_ghost_route_and_grey_view(app):
    from types import SimpleNamespace

    from PySide6.QtWidgets import QGraphicsScene

    from forever_chronicle.domain.route_colors import RouteColors
    from forever_chronicle.ui.cinematic_fx import GHOST_COLOR, CinemaView, RouteItem

    seg = SimpleNamespace(taxi=False, points=[(t, 0.1 * i, 0.1) for i, t in enumerate((0, 10, 20, 30, 40))])
    item = RouteItem([seg], RouteColors("plain", Levels([]), []), ghost_spans=[(15, 30)])
    times, _, _, runs, line_colors = item.segs[0]
    assert [c == GHOST_COLOR for c in line_colors[1:]] == [False, True, True, False], \
        "lines ending inside the ghost span are the corpse run"
    assert [(a, b) for a, b, _ in runs] == [(0, 1), (1, 3), (3, 4)]

    view = CinemaView()
    scene = QGraphicsScene()
    scene.addRect(0, 0, 400, 300, brush=QColor("#d02020"))
    view.setScene(scene)
    view.resize(200, 150)
    view.show()
    red = view.grab().toImage().pixelColor(100, 75)
    view.set_grey(1.0)
    grey = view.grab().toImage().pixelColor(100, 75)
    assert red.saturation() > 200 and grey.saturation() < 90, (red.name(), grey.name())
    assert grey.blue() >= grey.red(), "the spirit world's light is cold"
    view.close()


def test_zone_music_table_and_cache(tmp_path, monkeypatch):
    from forever_chronicle.wow import zone_music

    monkeypatch.setenv("FOREVER_CHRONICLE_HOME", str(tmp_path))
    durotar = zone_music.entry(1411)
    assert durotar and durotar["day"] and durotar["night"], "the table in git knows Durotar's music"
    assert zone_music.entry(None, 36), "the Deadmines have their own"
    assert zone_music.entry(1411, 99999) == durotar, "a dungeon without music keeps the zone's"
    assert all(zone_music.adventure_file_ids(c) for c in range(len(zone_music.ADVENTURE))), "every theme is there"
    themes = [zone_music.adventure_file_ids(c) for c in range(len(zone_music.ADVENTURE))]
    assert len(set(themes)) == len(themes), "each theme is music of its own"
    assert zone_music.adventure_file_ids(len(themes)) == themes[0], "the themes start again"
    assert zone_music.adventure_file_ids(0, "Goblin") == themes[0], "an unknown race: the common themes"
    for race, zones in zone_music.RACE_THEMES.items():
        assert all(zone_music.entry(z) for z in zones), f"{race}: every theme is in the table"
    undead = [zone_music.adventure_file_ids(c, "Scourge") for c in range(13)]
    lands = {tuple(zone_music.entry(z)["day"]) for z in zone_music.RACE_THEMES["Scourge"]}
    assert undead[0] == tuple(zone_music.entry(1420)["day"]), "the undead start with Tirisfal"
    assert [m in lands for m in undead] == [c % 2 == 0 for c in range(13)], "every other theme is undead"
    assert all(a != b for a, b in zip(undead, undead[1:])), "never the same theme twice in a row"
    assert [zone_music.chapter(lv) for lv in (None, 1, 7, 8, 59, 60)] == [0, 0, 0, 1, 12, 12]
    widths = [b - a for a, b in zip(zone_music.CHAPTER_LEVELS, zone_music.CHAPTER_LEVELS[1:])]
    assert widths == sorted(widths, reverse=True) and widths[0] > widths[-1], "chapters get shorter"
    files = list(themes[0] + themes[1])

    cache = zone_music.cache_dir()
    cache.mkdir(parents=True)
    (cache / f"{files[0]}.mp3").write_bytes(b"ID3")
    assert zone_music.paths(files[:2]) == [cache / f"{files[0]}.mp3"]
    assert zone_music.missing(files[:2]) == [files[1]]
    assert zone_music.extract_missing(None, files) == 0, "without the game nothing is taken"


def test_cinematic_deaths_standstills_and_music(app, ctx, imported, tmp_path, monkeypatch):
    from forever_chronicle.domain.cinematic import Cue, Death
    from forever_chronicle.wow import zone_music

    cid = ctx.repo.list_characters()[0].character_id
    points = ctx.repo.positions(cid)
    start, end = points[0].time, max(p.end for p in points)
    # The adventure music's files (the game is not there in tests).
    cache = zone_music.cache_dir()
    cache.mkdir(parents=True)
    race = ctx.repo.character(cid).race_file
    assert race == "Tauren"
    for c in range(2 * len(zone_music.ADVENTURE)):
        for fdid in zone_music.adventure_file_ids(c, race):
            (cache / f"{fdid}.mp3").write_bytes(b"ID3")

    window = CinematicWindow(ctx, cid, start, end, speed=4)
    assert window.race == race
    window.resize(900, 600)
    window.show()
    window.timer.stop()
    assert window.music_now and all(p.parent == cache for p in window.music_now), "adventure music from the game"
    assert set(ctx.sound.music.tracks) == set(window.music_now)
    # A new chapter's music begins at its level-up, and only there.
    window.levels = Levels([E(window.t + 100, "level_up", level=8), E(window.t + 200, "level_up", level=9)])
    window.seek(window.t + 50)
    chapter_0 = window.music_now
    assert chapter_0 == tuple(zone_music.paths(zone_music.adventure_file_ids(0, race)))
    window.seek(window.t + 100)
    assert window.music_now == tuple(zone_music.paths(zone_music.adventure_file_ids(1, race))) != chapter_0
    player = ctx.sound.music
    assert sorted(player.pending or player.tracks) == sorted(window.music_now), "the player has the next theme"
    window.seek(window.t + 100)
    assert window.music_now == tuple(zone_music.paths(zone_music.adventure_file_ids(1, race))), "level 9: same chapter"

    # A death: the replay holds, the world turns grey, the marker lies as a headstone, then walks as a ghost.
    t = int(window.t) + 200
    window.deaths = [Death(t, t + 30, t + 120)]
    window.cues = [Cue(t, "event", "x", "✝", "#ff3333", event_type="player_died")]
    window.cue_times = [t]
    window.seek(t - 100)
    window.still_mode = "normal"
    for _ in range(400):
        window.advance(0.05)
        if window.hold > 0:
            break
    assert window.hold > 0 and window.t == t and window.title.tone == "death"
    for _ in range(int(cine.DEATH_HOLD / 0.05) - 2):
        window.advance(0.05)
    assert window.t == t and window.view.grey > 0.5, "held while the colour drains"
    assert window.marker.mode in ("dead", "dungeon", "taxi")
    window.seek(t + 60)
    assert window.view.grey == 1.0 and window.marker.mode in ("ghost", "dungeon", "taxi")
    window.seek(t + 200)
    assert window.view.grey == 0.0, "alive again: colour back"

    # Standstills: faster, skipped (up to the next moment), normal.
    span = (window.t + 10, window.t + 3000)
    window.still_spans, window.still_starts = [span], [span[0]]
    window.cues, window.cue_times, window.cue_index = [], [], 0
    window.seek(span[0] + 1)
    window.still_mode = "fast"
    fast = window.pace()
    window.still_mode = "normal"
    assert fast == pytest.approx(window.pace() * cine.STILL_FASTER)
    window.still_mode = "skip"
    window.paused = False
    window.advance(0.05)
    assert window.t >= span[1] and window.still_note > 0, "skipped, and named"
    window.cycle_still()
    assert window.still_mode == "normal" and ctx.config.extra["cine_still"] == "normal"

    # City maps on the seamless map: the destination's fades in during a flight's dive; a cut shows it at once.
    class World:
        def update(self, visible, scale, zone, dt):
            self.zone, self.dt = zone, dt
    saved = window.world, window.view_map, window.zone_now, window.voyage
    window.world, window.view_map, window.zone_now = World(), cine.maps.WORLD, 1413
    window.frame_dt = 0.05
    a, b = QPointF(0, 0), QPointF(100, 0)
    window.voyage = cine._Voyage(1454, a, a, b, 1, 0.5, 1, a, b, kind="teleport")
    window._update_world(1.0)
    assert window.world.zone == 1413, "pulling back and across: still the old place"
    window.voyage.age = window.voyage.out + window.voyage.across
    window._update_world(1.0)
    assert (window.world.zone, window.world.dt) == (1454, 0.05), "diving in: the destination city fades in"
    window.voyage, window.world_cut = None, True
    window._update_world(1.0)
    assert window.world.dt == 0.0 and not window.world_cut, "after a cut: at once"
    window.world, window.view_map, window.zone_now, window.voyage = saved
    assert window.still_button.text() == tr("cine.still.normal")

    # The camera zooms gently, never beyond its limits.
    window.seek(start)
    for _ in range(40):
        window.advance(0.1)
    assert cine.ZOOM_OUT_TAXI - 1e-6 <= window.zoom <= cine.ZOOM_IN_CLOSE + 1e-6
    window.close()


def test_death_cause_from_the_recap():
    from forever_chronicle.domain import event_types
    hogger = E(300, "player_died", killer="Hogger", damage=1234, overkill=37)
    killed_by = tr("evt.player_died.killed_by", killer="Hogger")
    assert event_types.death_cause(hogger) == killed_by and event_types.describe(hogger) == killed_by
    assert event_types.detail(hogger) == tr("evt.player_died.blow_overkill", how=tr("evt.player_died.melee"),
                                            damage=f"1{tr('common.thousands_sep')}234", overkill="37")
    fall = E(400, "player_died", environment="falling", damage=900)
    assert event_types.describe(fall) == tr("evt.player_died.env.falling")
    plain = E(500, "player_died")
    assert event_types.describe(plain) == tr("evt.player_died.text") and event_types.detail(plain) == ""
    cues = build_cues([hogger, plain], [], 0, 1000)
    assert [c.cause for c in cues] == [killed_by, ""], "the death title names the killer"


def test_profession_progress_comes_as_a_toast():
    learned = E(100, "profession_learned", name="Tailoring", icon=136249)
    rank = E(200, "profession_rank", name="Tailoring", maxRank=150)
    cues = build_cues([learned, rank], [], 0, 1000)
    assert [(c.kind, c.event_type) for c in cues] == [("event", "profession_learned"), ("event", "profession_rank")]
    assert (cues[0].heading, cues[0].title, cues[0].icon) == (tr("cine.banner.profession_learned"), "Tailoring", 136249)
    assert (cues[1].heading, cues[1].title) == (tr("cine.banner.profession_rank"),
                                                f"Tailoring: {tr('rank.journeyman')}")


def _window(ctx):
    cid = ctx.repo.list_characters()[0].character_id
    points = ctx.repo.positions(cid)
    window = CinematicWindow(ctx, cid, points[0].time, max(p.end for p in points), speed=4)
    window.resize(900, 600)
    window.show()
    window.timer.stop()
    window.intro = None
    return window


def test_cinematic_quest_pops(app, ctx, imported):
    # The question mark pops up where each quest was handed in, several one after the other.
    window = _window(ctx)
    t = window.t
    window.quest_times = [t + 10, t + 10, t + 11, t + 500]
    window._crossings(t, t + 20)
    quests = [b for b in window.pins.bursts if b.kind == "quest"]
    assert len(quests) == 3 and quests[0].age == 0 > quests[1].age > quests[2].age, "one after the other"
    assert len({q.shift for q in quests}) == 3, "side by side"
    for _ in range(5):
        window.pins.tick(0.2)
    image = QImage(400, 300, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    window.view.scene().render(painter)
    painter.end()
    window._crossings(t + 20, t + 30)
    assert len([b for b in window.pins.bursts if b.kind == "quest"]) == 3, "nothing handed in meanwhile"
    window.close()


def test_cinematic_ambience_and_flights(app, ctx, imported, tmp_path, monkeypatch):
    from forever_chronicle.domain import daylight
    from forever_chronicle.wow import game_sounds, zone_music
    window = _window(ctx)

    # Ambience: the place's own, by day or night, once its files are there.
    point = window.route.point_at(int(window.t))
    files = zone_music.ambience_file_ids(window.route.view_for(point), point.instance_id, daylight.night(window.t))
    if files:
        assert window._wanted_ambience() is None, "not taken from the game yet"
        cache = zone_music.cache_dir()
        cache.mkdir(parents=True, exist_ok=True)
        for fdid in files:
            (cache / f"{fdid}.ogg").write_bytes(b"OggS")
        assert window._wanted_ambience() == tuple(zone_music.paths(files))
    # A quick pass through another place keeps the ambience playing; a stay changes it.
    a, b = (tmp_path / "a.ogg",), (tmp_path / "b.ogg",)
    wanted = [a]
    monkeypatch.setattr(window, "_wanted_ambience", lambda: wanted[0])
    window._update_ambience(0.0, now=True)
    assert window.ambience_now == a and ctx.sound.ambience.tracks == list(a)
    wanted[0] = b
    for _ in range(3):
        window._update_ambience(cine.AMBIENCE_SETTLE / 4)
    wanted[0] = a
    window._update_ambience(0.1)
    assert window.ambience_now == a, "a quick pass through another zone keeps the ambience"
    wanted[0] = b
    for _ in range(6):
        window._update_ambience(cine.AMBIENCE_SETTLE / 4)
    assert window.ambience_now == b and b[0] in (ctx.sound.ambience.pending or ctx.sound.ambience.tracks)

    # Flight paths: the mount's call and wing beats, the wind, a glide at the landing.
    wind = tmp_path / "wind.wav"
    monkeypatch.setattr(game_sounds, "loop_path", lambda name: wind)
    call = "wind_rider_call" if window.marker.flyer == "wyvern" else "gryphon_call"
    played = ctx.sound.played
    played.clear()
    ctx.sound._last.clear()
    clock = [0.0]                                    # the sound's clock follows the replay's steps
    monkeypatch.setattr(ctx.sound, "now", lambda: clock[0])

    def fly(seconds: float) -> None:
        for _ in range(round(seconds / 0.1)):
            clock[0] += 0.1
            window.marker.tick(0.1)
            window._update_flight_sounds(0.1)

    window._set_flying(True, jump=False)
    window.marker.set_mode("taxi")
    assert list(played) == [call]
    fly(2.0)
    assert played.count("wing_flap") == 3 and "wing_flap_soft" not in played, "the first beats, with the marker's"
    assert ctx.sound.wind.target == 1.0 and ctx.sound.wind.tracks == [wind]
    ctx.sound.wind.step(1.0)
    window._update_flight_sounds(0.0)
    assert ctx.sound.ambience.under == pytest.approx(cine.AMBIENCE_UNDER_WIND), "the ambience steps back"
    fly(2.0)
    assert "wing_flap_soft" in played, "later beats are softer"
    window._set_flying(False, jump=False)
    window.marker.set_mode("walk")
    assert played[-1] == "wing_glide", "a longer flight glides in"
    window._update_flight_sounds(0.1)
    assert not window.wind_on and ctx.sound.wind.target == 0.0, "the wind dies away"

    # A connecting flight is not called again, and a short one is one gust without a landing.
    played.clear()
    ctx.sound._last.clear()
    window._set_flying(True, jump=False)
    window._update_flight_sounds(0.1)
    window._set_flying(False, jump=False)
    window._update_flight_sounds(0.1)
    assert call not in played and "wing_glide" not in played
    assert window.wind_on, "the gust blows on after the short flight"
    for _ in range(int(cine.WIND_HOLD / 0.1) + 1):
        window._update_flight_sounds(0.1)
    assert not window.wind_on
    window._set_flying(True, jump=True)
    assert not played or played[-1] != call, "a jump into a flight is no take-off"
    window.close()


def test_old_route_layer_is_never_shown_blown_up(app):
    """Zooming in on and on (the dive after a teleport) never shows the old route's cached layer from far out,
    enlarged and blurred: the shown one serves only up to LAYER_STOPGAP, and a sharp one follows once the camera
    slows down."""
    from types import SimpleNamespace

    from PySide6.QtWidgets import QGraphicsScene, QGraphicsView

    from forever_chronicle.domain.route_colors import RouteColors
    from forever_chronicle.ui.cinematic_fx import LAYER_STOPGAP, RouteItem

    pts = [(t, 0.3 + 0.4 * t / 2000, 0.5 + 0.1 * math.sin(t / 50)) for t in range(0, 2000, 2)]
    item = RouteItem([SimpleNamespace(taxi=False, points=pts)], RouteColors("plain", Levels([]), []))
    scene = QGraphicsScene()
    scene.addItem(item)
    view = QGraphicsView(scene)
    view.resize(800, 500)
    view.show()
    item.set_time(1990, None)
    center = item.segs[0][1][800]

    def frame(scale):
        view.resetTransform()
        view.scale(scale, scale)
        view.centerOn(center)
        view.grab()

    scale = 0.3
    for _ in range(3):
        frame(scale)
    assert item.layer is not None, "held still: the old route is on a layer"
    for _ in range(40):
        scale *= 1.05                       # more than LAYER_RUSH per frame: no new layer is begun
        frame(scale)
        layer = item.layer
        assert layer is None or layer.ratio(view.viewportTransform()) <= LAYER_STOPGAP, \
            f"a layer from scale {layer.scale:.2f} shown at {scale:.2f}"
    for _ in range(2):
        frame(scale)
    assert item.layer is not None and abs(item.layer.ratio(view.viewportTransform()) - 1) < 0.01, \
        "steady again: a sharp layer at this zoom"
    view.close()


def test_old_flight_paths_are_cached_on_the_layer(app):
    """Old flight paths are on the layer (dashes standing still), so a frame no longer draws every flight ever taken;
    only the trail's dashes move."""
    from types import SimpleNamespace

    from PySide6.QtWidgets import QGraphicsScene, QGraphicsView

    from forever_chronicle.domain.route_colors import RouteColors
    from forever_chronicle.ui.cinematic_fx import RouteItem

    flight = [(t, 0.2 + 0.6 * t / 1000, 0.4) for t in range(0, 1000, 2)]
    walk = [(t, 0.8, 0.4 + 0.2 * (t - 5000) / 1000) for t in range(5000, 6000, 2)]
    item = RouteItem([SimpleNamespace(taxi=True, points=flight), SimpleNamespace(taxi=False, points=walk)],
                     RouteColors("plain", Levels([]), []))
    scene = QGraphicsScene()
    scene.addItem(item)
    view = QGraphicsView(scene)
    view.resize(800, 500)
    view.show()
    item.set_time(5990, None)              # the flight ended long before the trail (TRAIL_SECONDS) begins
    view.fitInView(item.boundingRect())
    view.grab()
    view.grab()
    layer = item.layer
    assert layer is not None and layer.done[0] == len(flight) - 1, "the whole old flight is on the layer"
    p = layer.to_layer.map(item.segs[0][1][250])
    near = [QColor.fromRgba(layer.lines.pixel(int(p.x() + dx), int(p.y()))).alpha() for dx in range(-12, 13)]
    assert max(near) > 0 and min(near) < max(near) / 2, "drawn there, dashed"
    view.close()


def test_old_route_layer_blits_only_what_is_on_screen(app, monkeypatch):
    """The layer reaches past the view, and the route covers little of it; drawing only its visible part, and of
    that only the blocks marked as drawn on, looks exactly like drawing all of it (also on a 1.5x screen, a little
    zoomed since it was drawn, where the blocks' edges fall between pixels)."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QTransform

    from forever_chronicle.ui import cinematic_fx
    from forever_chronicle.ui.cinematic_fx import _OldLayer

    monkeypatch.setattr(cinematic_fx, "LAYER_BLOCK", 16)   # (the view here is small)
    blocks = []
    real = _OldLayer._draw_blocks
    monkeypatch.setattr(_OldLayer, "_draw_blocks", lambda self, p, image, rects: (blocks.append(rects),
                                                                                    real(self, p, image, rects)))
    view = QTransform.fromScale(2.0, 2.0) * QTransform.fromTranslate(-150, -80)
    for dpr in (1.0, 1.5):
        layer = _OldLayer(view, QRectF(-100, -60, 600, 360), dpr, 1)
        layer.ready()
        p = QPainter(layer.lines)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setTransform(layer.to_layer)
        shapes = [(QRectF(60, 30, 40, 9), QColor(200, 120, 40, 160)), (QRectF(120, 70, 3, 50), QColor(40, 200, 90)),
                  (QRectF(131.3, 64.1, 33.3, 12.6), QColor(90, 60, 230, 200))]   # touching blocks, edges between pixels
        for rect, color in shapes:
            p.fillRect(rect, color)
            layer.mark(rect)
        p.end()

        def render(clipped: bool) -> QImage:
            image = QImage(round(400 * dpr), round(240 * dpr), QImage.Format.Format_ARGB32_Premultiplied)
            image.setDevicePixelRatio(dpr)
            image.fill(0)
            painter = QPainter(image)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.setWorldTransform(view * QTransform.fromScale(1.07, 1.07))   # a little zoomed since it was drawn
            if clipped:
                layer.draw(painter, layer.lines)
            else:
                painter.setWorldTransform(layer.from_layer * painter.worldTransform())
                painter.drawImage(0, 0, layer.lines)
            painter.end()
            return image

        a, b = render(True), render(False)
        assert blocks and len(blocks[-1]) >= 2, "only the marked blocks are blended"
        worst = max(abs(qa - qb) for y in range(0, a.height()) for x in range(0, a.width(), 2)
                    for qa, qb in zip(QColor.fromRgba(a.pixel(x, y)).getRgb(), QColor.fromRgba(b.pixel(x, y)).getRgb()))
        assert worst <= 2, f"the same picture (dpr {dpr})"


def test_a_moved_layer_takes_its_source_blocks_along(app):
    """A layer copied from another, moved by whole pixels, marks the blocks the copied route reaches."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QTransform

    from forever_chronicle.ui.cinematic_fx import LAYER_BLOCK, _OldLayer

    source = _OldLayer(QTransform.fromScale(2.0, 2.0), QRectF(0, 0, 800, 600), 1.0, 1)
    source.ready()
    source.mark(QRectF(100, 100, 2, 2))               # px 200..204 (+8 around): block (3, 3), px 192..255
    moved = _OldLayer.moved(source, QRectF(70, 20, 400, 300))
    moved.ready()
    moved.take_source()
    marked = {(i % moved.cols, i // moved.cols) for i, v in enumerate(moved.blocks) if v}
    # Moved 140 px left and 40 up, that block lands on px 52..115 and 152..215: two blocks each way.
    assert LAYER_BLOCK == 64 and marked == {(0, 2), (1, 2), (0, 3), (1, 3)}, marked


def _layer_with_shapes(dpr=1.0):
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QTransform

    from forever_chronicle.ui.cinematic_fx import _OldLayer

    layer = _OldLayer(QTransform.fromScale(2.0, 2.0), QRectF(0, 0, 640, 384), dpr, 1)
    layer.ready()
    for image in (layer.outline, layer.lines):
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setTransform(layer.to_layer)
        for rect, color in ((QRectF(20, 20, 30, 4), QColor(200, 120, 40, 160)),
                            (QRectF(150.3, 90.6, 9.1, 60.2), QColor(40, 200, 90, 230)),
                            (QRectF(280, 170, 30, 15), QColor(90, 60, 230, 200))):
            p.fillRect(rect, color)
            layer.mark(rect)
        p.end()
    return layer


def _pixels(image):
    return bytes(image.constBits())[:image.sizeInBytes()]


def test_a_let_go_layers_pictures_serve_the_next_one_cleared(app):
    """Making, clearing and freeing 4K-sized pictures stalled the window: a let-go layer's pictures serve the next
    layer of their size, with the blocks drawn on them cleared, so they are as clear as new ones."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QTransform

    from forever_chronicle.ui import cinematic_fx

    cinematic_fx.release_pictures()
    layer = _layer_with_shapes()
    assert set(_pixels(layer.lines)) != {0}
    del layer                                          # let go: its pictures are kept
    assert len(cinematic_fx._pool) == 1
    nxt = cinematic_fx._OldLayer(QTransform.fromScale(2.0, 2.0), QRectF(0, 0, 640, 384), 1.0, 1)
    nxt.ready()
    assert cinematic_fx._pool == [], "taken from the pool"
    assert set(_pixels(nxt.lines)) == {0} and set(_pixels(nxt.outline)) == {0}, "cleared"
    del nxt
    cinematic_fx.release_pictures()


def test_a_moved_layer_copies_only_the_blocks_drawn_on(app):
    """Copying only its source's blocks drawn on gives the same pictures as copying all of it (the rest is clear),
    also when the moved layer's pictures were another layer's before."""
    from PySide6.QtCore import QPointF, QRectF

    from forever_chronicle.ui import cinematic_fx
    from forever_chronicle.ui.cinematic_fx import _OldLayer

    for dpr in (1.0, 1.5):
        cinematic_fx.release_pictures()
        junk = _layer_with_shapes(dpr)                 # its pictures (drawn on) serve the moved layer below
        source = _layer_with_shapes(dpr)
        del junk
        moved = _OldLayer.moved(source, QRectF(70, 20, 320, 192))
        moved.take_source()
        for mine, theirs in ((moved.lines, source.lines), (moved.outline, source.outline)):
            whole = QImage(mine.size(), QImage.Format.Format_ARGB32_Premultiplied)
            whole.fill(0)
            whole.setDevicePixelRatio(dpr)
            p = QPainter(whole)
            p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
            p.drawImage(QPointF(-moved.shift[0] / dpr, -moved.shift[1] / dpr), theirs)
            p.end()
            assert _pixels(mine) == _pixels(whole), f"the same as copying all (dpr {dpr})"
    cinematic_fx.release_pictures()


def _walk_route(segments=6, steps=700, seed=3):
    """RouteItem of random walks (one a flight path), all older than the trail at the end."""
    import random
    from types import SimpleNamespace

    from forever_chronicle.domain.route_colors import RouteColors
    from forever_chronicle.ui.cinematic_fx import RouteItem

    rnd = random.Random(seed)
    segs, t = [], 0
    for s in range(segments):
        x, y, pts = rnd.uniform(0.35, 0.65), rnd.uniform(0.35, 0.65), []
        for _ in range(steps):
            x, y = x + rnd.uniform(-0.002, 0.002), y + rnd.uniform(-0.002, 0.002)
            pts.append((t, x, y))
            t += 2
        t += 500
        segs.append(SimpleNamespace(taxi=s == 2, points=pts))
    item = RouteItem(segs, RouteColors("plain", Levels([]), []))
    item.set_time(t + 10_000, None)
    return item


def _route_view(item, size=(800, 500)):
    from PySide6.QtWidgets import QGraphicsScene, QGraphicsView
    scene = QGraphicsScene()
    scene.addItem(item)
    view = QGraphicsView(scene)
    view.setHorizontalScrollBarPolicy(cine.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    view.setVerticalScrollBarPolicy(cine.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    view.setSceneRect(-20000, -20000, 40000, 40000)
    view.resize(*size)
    view.show()
    view.kept_scene = scene                    # the view does not own it
    return view


def _look(view, scale, center):
    view.resetTransform()
    view.scale(scale, scale)
    view.centerOn(center)
    return view.grab().toImage()


def test_old_route_layer_follows_a_moving_camera(app, monkeypatch):
    """At 10x the camera pans and zooms a little every frame. The old route stays on a layer all along: the next one
    is drawn in steps (moved ones mostly copied over) while the shown one serves; it is never drawn directly for
    frames on end, nor a whole layer at once."""
    from forever_chronicle.ui import cinematic_fx as fx

    item = _walk_route()
    view = _route_view(item)
    stepped = set()
    build = fx.RouteItem._build

    def recording(self, layer, target, budget=None):
        if budget is not None:
            stepped.add(id(layer))
        return build(self, layer, target, budget)

    monkeypatch.setattr(fx.RouteItem, "_build", recording)
    center, scale = QPointF(500, 340), 20.0
    _look(view, scale, center)
    first = item.layer
    assert first is not None
    shown = {id(first)}
    for i in range(90):
        scale *= 1.01 if i < 45 else 1 / 1.01
        center = QPointF(center.x() + 800 * 0.02 / scale, center.y() + 500 * 0.01 / scale)
        _look(view, scale, center)
        assert item.layer is not None, f"frame {i}: the old route drawn directly"
        if id(item.layer) not in shown:
            assert id(item.layer) in stepped, f"frame {i}: a whole layer drawn at once"
            shown.add(id(item.layer))
    assert len(shown) > 3, "new layers came along as the camera went on"
    view.close()


def test_moved_layer_is_the_same_as_one_drawn_anew(app):
    """A layer made from another by copying the shared part and drawing only what reaches out looks exactly like one
    drawn from scratch, at any device pixel ratio."""
    from PySide6.QtCore import QRectF, QSizeF
    from PySide6.QtGui import QTransform

    from forever_chronicle.ui.cinematic_fx import _OldLayer

    item = _walk_route()
    firsts = [len(s[0]) - 1 for s in item.segs]
    for dpr in (1.0, 1.25, 2.0):
        view = QTransform.fromScale(6.0, 6.0) * QTransform.fromTranslate(-2700, -1700)
        source = _OldLayer(view, QRectF(-200, -100, 1400, 900), dpr, len(item.segs))
        item._grow(source, firsts)
        moved = _OldLayer.moved(source, source.scene_rect.translated(17.37, -9.91))
        assert item._build(moved, firsts) and moved.source is None
        # Drawn anew, larger: lines crossing a layer's own edge come out a little differently near it (Qt clips them
        # first, and dashes start over), so the reference reaches past the moved layer on every side.
        w, h = moved.lines.width() / dpr, moved.lines.height() / dpr
        fresh = _OldLayer.__new__(_OldLayer)
        fresh._setup(moved.to_layer * QTransform.fromTranslate(100, 100), QSizeF(w + 200, h + 200), dpr,
                     len(item.segs))
        item._grow(fresh, firsts)
        assert moved.done == fresh.done
        same = moved.lines.rect().translated(round(100 * dpr), round(100 * dpr))
        for a, b in ((moved.lines, fresh.lines), (moved.outline, fresh.outline)):
            assert a == b.copy(same), f"dpr {dpr}: the same pixels"
        assert any(moved.lines.pixel(x, y) for y in range(0, moved.lines.height(), 9)
                   for x in range(0, moved.lines.width(), 9)), "something drawn"


def test_camera_running_past_the_layer_draws_the_rest_directly(app, monkeypatch):
    """A jump of the camera past the layer before the next one is ready keeps the layer and draws only the part of
    the view it does not reach directly, instead of a whole new layer at once; the picture is the same."""
    from forever_chronicle.ui import cinematic_fx as fx

    monkeypatch.setattr(fx, "LAYER_BUDGET", 0.0)     # the next layer takes a piece per frame: not ready in time
    monkeypatch.setattr(fx, "LAYER_HURRY", 0.0)
    item = _walk_route()
    view = _route_view(item)
    center, scale = QPointF(500, 340), 20.0
    _look(view, scale, center)
    layer = item.layer
    jump = QPointF(center.x() + 800 * 0.4 / scale, center.y())    # 40% of the view: past the layer's margin
    picture = _look(view, scale, jump)
    assert item.layer is layer and item.gap, "the layer serves on, the rest is drawn directly"

    plain = _walk_route()
    plain._old_layer = lambda painter, firsts: (None, None)       # everything drawn directly
    reference = _look(_route_view(plain), scale, jump)
    strips = [view.mapFromScene(s).boundingRect().adjusted(3, 0, 0, 0) & picture.rect() for s in item.gap]
    seen = [(x, y) for r in strips for y in range(r.top(), r.bottom() + 1) for x in range(r.left(), r.right() + 1)]
    colours = [reference.pixel(x, y) for x, y in seen]
    background = max(set(colours), key=colours.count)
    assert sum(c != background for c in colours) > 50, "the old route reaches into the part the layer does not"
    assert all(picture.pixel(x, y) == reference.pixel(x, y) for x, y in seen), "drawn there as it would be directly"
    view.close()


def test_route_layers_are_drawn_on_the_worker_thread(app):
    """In the window (idle) the next layer is made and drawn whole on the route's worker thread while the shown one
    serves; the next frame after it is done swaps it in. A frame never draws it."""
    item = _walk_route()
    item.idle = True
    painted = []
    item.on_painted = lambda: painted.append(item.frame)
    view = _route_view(item)
    center, scale = QPointF(500, 340), 20.0
    _look(view, scale, center)
    assert painted, "the window is told after each paint"
    first = item.layer
    _look(view, scale * 1.15, center)       # zoomed past LAYER_ZOOM (a jump: too fast to begin a layer) ...
    _look(view, scale * 1.15, center)       # ... held: the next one is begun, the shown one still serves
    assert item.layer is first and item.next_layer is not None and item.job is not None
    new = item.next_layer[0]
    assert item.job.result(timeout=20), "drawn whole by the worker"
    assert new.asked is not None and new.lines is not None
    _look(view, scale * 1.15, center)
    assert item.next_layer is None and item.layer is new, "the next frame swaps it in"
    assert first in item.spare, "the old one is kept a while"
    view.close()


def test_a_dropped_next_layer_stops_its_worker(app):
    """The camera going on before the worker is done drops the next layer; the worker stops drawing it."""
    item = _walk_route()
    item.idle = True
    view = _route_view(item)
    center, scale = QPointF(500, 340), 20.0
    _look(view, scale, center)
    _look(view, scale * 1.15, center)
    _look(view, scale * 1.15, center)
    new = item.next_layer[0]
    item._drop_next()
    assert new.cancelled and item.next_layer is None and item.job is None
    view.close()


def test_worker_drawn_layers_look_like_the_route_drawn_directly(app):
    """Panning at full speed with the worker drawing the layers (moved ones copied from the shown layer, which does
    not grow meanwhile): nothing is drawn twice or left out. A layer drawn at a fraction of a pixel's offset is a
    little softer than lines drawn directly, so the worker's picture is held to the steps' (as in the export)."""
    def off_from_direct(idle: bool) -> tuple[int, int]:
        item = _walk_route()
        item.idle = idle
        view = _route_view(item)
        center, scale = QPointF(500, 340), 20.0
        _look(view, scale, center)
        swapped = 0
        for i in range(40):
            center = QPointF(center.x() + 800 * 0.03 / scale, center.y() + 500 * 0.015 / scale)
            if item.job is not None:
                item.job.result(timeout=20)
            before = item.layer
            picture = _look(view, scale, center)
            swapped += item.layer is not before
        view.close()
        plain = _walk_route()
        plain._old_layer = lambda painter, firsts: (None, None)       # everything drawn directly
        reference = _look(_route_view(plain), scale, center)
        off = sum(1 for y in range(0, picture.height(), 2) for x in range(0, picture.width(), 2)
                  if max(abs(a - b) for a, b in zip(QColor(picture.pixel(x, y)).getRgb(),
                                                     QColor(reference.pixel(x, y)).getRgb())) > 48)
        return off, swapped

    worker, swapped = off_from_direct(True)
    steps, _ = off_from_direct(False)
    assert swapped >= 2, "the worker's layers took over as the camera went on"
    assert worker <= steps * 1.2 + 20, f"{worker} pixels off with the worker, {steps} with the steps"


def test_prepared_layers_fill_in_while_the_camera_rushes_out(app):
    """A teleport's pull-back zooms out too fast for a layer of its own: the shown layer serves, smaller, and the
    rest of the view comes from a prepared coarse layer (one pixel per screen pixel), not drawn directly."""
    import time

    from forever_chronicle.ui import cinematic_fx as fx

    item = _walk_route()
    item.idle = True
    view = _route_view(item)
    center, scale = QPointF(500, 340), 60.0
    _look(view, scale, center)
    coarse = 60.0 / 5
    item.prepare([(coarse, center, True)])
    assert len(item.prepared) == 1 and item.prepared[0].coarse and item.prepared[0].dpr == 1.0
    item.work(time.perf_counter() + 5)
    assert item.prepared[0].asked is not None, "drawn ahead"
    item.prepare([(coarse, QPointF(center.x() + 1, center.y()), True)])
    assert item.prepared[0].asked is not None, "asked again (the teleport itself): the one drawn ahead serves"
    filled = 0
    while scale > coarse * 1.2:
        scale /= 1.25                           # faster than LAYER_RUSH
        _look(view, scale, center)
        if item.gap:
            assert item.fallback is not None, f"at {scale:.1f} the rest drawn directly"
            filled += 1
        assert item.layer is None or not item.layer.coarse
    assert filled, "the coarse layer filled in"
    view.close()


def test_flight_views_are_the_same_whatever_the_zoom_when_seen_coming(app):
    """The coarse views on a trip's way out and in sit on a fixed ladder of scales, so the ones drawn ahead
    (_look_ahead, at the camera's zoom then) are the ones the trip asks for; the way out's come first."""
    def views(start_scale):
        voyage = cine._Voyage(1, QPointF(300, 300), QPointF(500, 330), QPointF(700, 500), start_scale, 1.4, 25.0,
                              QPointF(300, 300), QPointF(700, 500))
        return CinematicWindow._flight_views(voyage)

    a, b = views(30.0), views(40.0)
    ladder = {round(cine.COARSE_BASE * cine.COARSE_STEP ** k, 3) for k in range(1, 8)}
    for found in (a, b):
        coarse = [s for s, _, c in found if c]
        assert coarse and all(round(s, 3) in ladder for s in coarse)
        assert found[0][2], "the way out's coarse ones first"
    below = lambda found: {round(s, 3) for s, _, c in found if c and s < 30.0}  # noqa: E731
    assert below(a) == below(b), "the same rungs below both zooms"


def test_camera_is_calmer_at_ten_times(app, ctx, imported, monkeypatch):
    """From CALM_SPEED on, a city's frame is widened to CALM_FRAME and the zoom holds at ZOOM_OUT_FAST instead of
    moving in for every moment close by."""
    from forever_chronicle.domain import maps

    window = _window(ctx)
    monkeypatch.setattr(maps, "world_rect", lambda zone, infos=None: (0.5, 0.5, 0.5 + 20 / maps.ART_WIDTH,
                                                                     0.5 + 14 / maps.ART_HEIGHT))
    window.speed = 4
    assert window._zone_frame(1458)[0] == pytest.approx(20)
    window.speed = 10
    w, h = window._zone_frame(1458)
    assert w == pytest.approx(cine.CALM_FRAME) and h == pytest.approx(14 * cine.CALM_FRAME / 20)

    monkeypatch.setattr(window, "_moment_close", lambda: True)
    monkeypatch.setattr(window, "_still_at", lambda t: None)
    window.camera, window.zoom, window.frame_dt = QPointF(500, 330), 1.0, 0.1
    for _ in range(100):
        window._follow(QPointF(500, 330), 0.0, False, False, False)
    assert window.zoom == pytest.approx(cine.ZOOM_OUT_FAST, abs=0.01), "no breathing in for the moment"
    window.close()
