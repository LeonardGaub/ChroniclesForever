"""Cinematic mode, screenshots: the kinds chosen in the settings (option "cine_big_shots", level-ups by default)
pause the replay and show large in the middle; all others land in two columns at the left and right edges while
it goes on; bursts wait their turn, a click shows a side picture large."""

import dataclasses
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402

from forever_chronicle.domain.cinematic import BIG_DEFAULT, SHOT_KINDS, Cue, big_kinds, is_big  # noqa: E402
from forever_chronicle.ui import cinematic as cine  # noqa: E402
from forever_chronicle.ui.cinematic import CinematicWindow  # noqa: E402
from forever_chronicle.ui.cinematic_fx import LEFT, RIGHT, SIDE_FLY, SIDE_LIFE, SIDE_STACK  # noqa: E402


def shot_cue(t, path, **kw):
    return Cue(t, "screenshot", "x", path=str(path), heading="Zone discovered", title="Elwynn", place="Goldshire",
               event_type=kw.pop("event_type", "zone_discovered"), trigger=kw.pop("trigger", "zone"), **kw)


def test_big_kinds():
    default = big_kinds({})
    assert default == set(BIG_DEFAULT) == {"level"}, "only level-ups by default"
    assert is_big(shot_cue(1, "a", event_type="level_up", trigger="level", level=5), default)
    assert is_big(shot_cue(1, "a", event_type="level_up", trigger="manual", level=5), default), "a level-up's"
    assert not is_big(shot_cue(1, "a", event_type="boss_killed", trigger="dungeon"), default)
    assert not is_big(shot_cue(1, "a"), default)
    assert not is_big(Cue(1, "level", "x", level=5, event_type="level_up"), default), "only screenshots"
    chosen = big_kinds({"cine_big_shots": ["zone", "pvp", "nonsense"]})
    assert chosen == {"zone", "pvp"}
    assert is_big(shot_cue(1, "a"), chosen)
    assert is_big(shot_cue(1, "a", event_type="battleground", trigger="battleground"), chosen), "counts as PvP"
    assert big_kinds({"cine_big_shots": []}) == set(), "none large: all at the sides"
    assert set(BIG_DEFAULT) <= set(SHOT_KINDS)


def _window(ctx, tmp_path):
    cid = ctx.repo.list_characters()[0].character_id
    points = ctx.repo.positions(cid)
    start, end = points[0].time, max(p.end for p in points)
    image = QImage(320, 180, QImage.Format.Format_RGB32)
    image.fill(QColor("#336699"))
    path = tmp_path / "shot.png"
    image.save(str(path))
    window = CinematicWindow(ctx, cid, start, end, speed=10)
    window.resize(1200, 800)
    window.show()
    window.timer.stop()                          # drive it by hand
    window.intro = None
    window.still_mode = "normal"
    return window, path, start, end


def _put_cues(window, cues):
    window.cues = sorted(window.cues[:window.cue_index] + cues + window.cues[window.cue_index:], key=lambda c: c.time)
    window.cue_times = [c.time for c in window.cues]


def test_side_pictures_play_in_two_columns(app, ctx, imported, tmp_path):
    window, path, start, end = _window(ctx, tmp_path)
    t0 = int(start + (end - start) / 3)
    window.seek(t0)

    # A burst: three pictures a second apart land SIDE_GAP apart, right, left, right.
    _put_cues(window, [shot_cue(t0 + 5 + i, path) for i in range(3)])
    window.set_speed(1)
    landed, held = [], False
    for step in range(80):
        before = window.t
        window.advance(0.1)
        window.images.wait()       # pictures are decoded in the background
        held = held or window.photo_on or (window.t == before and not window.ended)
        if len(window.side.cards) > len(landed):
            landed.append(step * 0.1)
        if len(landed) == 3 and window.side.cards[-1].age >= SIDE_FLY:
            break
    assert not window.ended
    gaps = [b - a for a, b in zip(landed, landed[1:])]
    assert all(g >= cine.SIDE_GAP - 0.15 for g in gaps), gaps
    assert len(window.side.cards) == 3
    assert not held, "the replay never stops for a side picture"
    assert "screenshot" in ctx.sound.played
    cards = window.side.cards
    assert [c.column for c in cards] == [RIGHT, LEFT, RIGHT], "by turns"
    assert [c.slot for c in cards] == [1, 0, 0], "the newest of each column on top"
    assert window.keep[LEFT] < cine.KEEP_INSIDE and window.keep[RIGHT] < cine.KEEP_INSIDE, "room for both"
    centres = [window.side.screen_rect(c).center() for c in cards]
    assert centres[0].x() > window.width() * 0.6 and centres[2].x() > window.width() * 0.6
    assert centres[1].x() < window.width() * 0.4
    assert centres[0].y() > centres[2].y(), "the one under peeks out lower"
    assert window.side.screen_rect(cards[1]).width() > window.width() * 0.2, "a bit bigger than before"

    # Each column holds SIDE_STACK; more push the oldest off.
    pixmap = cards[0].pixmap
    for i in range(2 * SIDE_STACK + 2 - 3):
        window.side.add(shot_cue(t0 + 9 + i, path), pixmap, QPointF(600, 400))
    for _ in range(20):
        window.side.advance(0.1)
    assert len(window.side.cards) == 2 * SIDE_STACK, "the oldest fell off"
    for column in (LEFT, RIGHT):
        assert sorted(c.slot for c in window.side.cards if c.column == column) == list(range(SIDE_STACK))

    # The alerts drop in at the top centre.
    event = Cue(t0, "event", "x", "•", "#ffd100", heading="h", title="t", event_type="rare_killed")
    window._show_cue(event)
    toast = window.toasts[-1]
    assert abs(toast.x() + toast.width() / 2 - window.width() / 2) <= 2

    # A click on a picture shows it large and holds the replay; another click lets it fly back.
    card = next(c for c in window.side.cards if c.slot == 0 and c.age >= SIDE_FLY)
    window._clicked(window.side.screen_rect(card).center())
    assert window.enlarged and window.photo_on
    t = window.t
    for _ in range(20):
        window.advance(0.1)
        window.images.wait()
    assert window.t == t and window.photo_on, "held while the picture is shown large"
    window.toggle_pause()                        # Space goes on
    for _ in range(15):
        window.advance(0.1)
        window.images.wait()
    assert not window.photo_on and not window.enlarged and not window.paused

    # Pictures fade after a while; a jump clears the columns.
    for _ in range(int((SIDE_LIFE + 2) / 0.5)):
        window.side.advance(0.5)
    assert not window.side.cards and window.side.isHidden()
    window.side.add(shot_cue(t0, path), card.pixmap, QPointF(1, 1))
    _put_cues(window, [shot_cue(t0 + 20, path)])
    window.seek(start)
    assert not window.side.cards and not window.side_queue
    window.close()


def test_side_pictures_do_not_slow_down(app, ctx, imported, tmp_path):
    window, path, start, end = _window(ctx, tmp_path)
    t0 = int(start + (end - start) / 2)
    _put_cues(window, [shot_cue(t0 + 3, path, event_type="boss_killed", trigger="dungeon")])
    window.seek(t0)
    window.zone_share = 1.0
    assert window.pace() == 1.0, "a boss's picture lands at the side without slowing the replay"
    window.close()


def test_chosen_kinds_pause_large_in_the_middle(app, ctx, imported, tmp_path):
    ctx.config.extra["cine_big_shots"] = ["zone"]
    window, path, start, end = _window(ctx, tmp_path)
    t0 = int(start + (end - start) / 3)
    shot = shot_cue(t0 + 2, path)
    _put_cues(window, [shot])
    window.seek(t0)
    window.zone_share = 1.0
    assert window.pace() < 1.0, "slows down before it"
    for _ in range(40):
        window.advance(0.1)
        window.images.wait()
        if window.photo_on:
            break
    assert window.photo_on and not window.side.cards and not window.side_queue, "large in the middle"
    assert window.t == shot.time, "paused right at its moment"
    window.close()


def test_a_settled_side_picture_is_drawn_once_and_then_placed(app):
    """Standing still, a card is drawn once into a picture placed on whole screen pixels each frame; a newer one
    pushing it under makes it move (drawn each frame) until it settles again in its new place."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainter, QPixmap
    from PySide6.QtWidgets import QWidget

    from forever_chronicle.ui import cinematic_fx as fx

    parent = QWidget()
    parent.resize(1600, 900)
    side = fx.SideShots(parent)
    side.setGeometry(0, 0, 1600, 900)
    side.area = QRectF(0, 90, 1600, 720)
    picture = QPixmap(320, 180)
    picture.fill(QColor("#6a8"))
    first = side.add(shot_cue(1, "a"), picture, QPointF(800, 450))

    def paint():
        image = QImage(1600, 900, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        painter = QPainter(image)
        for card in list(side.cards):
            side._paint_card(painter, card)
        painter.end()
        return image

    for _ in range(int(fx.SIDE_SETTLED * 30) + 2):
        side.advance(1 / 30)
    assert side._settled(first)
    paint()
    still = first.drawn["still"]
    paint()
    assert first.drawn["still"] is still, "drawn once, then only placed"
    at = still[2]
    assert (at.x() * 1.0).is_integer() and (at.y() * 1.0).is_integer(), "on whole pixels"

    for _ in range(3):                                 # three more in the two columns: it goes under one
        side.add(shot_cue(2, "b"), picture, QPointF(800, 450))
    side.advance(1 / 30)
    assert first.slot == 1 and not side._settled(first), "moving under the newer one"
    for _ in range(int(fx.SIDE_SETTLED * 30) + 40):
        side.advance(1 / 30)
    assert side._settled(first) and first.depth == 1.0, "settled in its new place"
    paint()
    assert first.drawn["still"][0][0] == 1, "drawn anew for its new place"
