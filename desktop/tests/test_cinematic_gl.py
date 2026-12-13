"""The cinematic's graphics-card drawing (ui/cinematic_gl.py): what can be checked without a graphics card: the
route's line table and the pins' lookup near the view. (The window under the tests draws on the processor.)"""

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter, QTransform  # noqa: E402

from forever_chronicle.domain import maps  # noqa: E402
from forever_chronicle.domain.cinematic import Levels  # noqa: E402
from forever_chronicle.domain.route_colors import RouteColors  # noqa: E402
from forever_chronicle.ui import cinematic_gl  # noqa: E402
from forever_chronicle.ui.cinematic_fx import GHOST_COLOR, Pin, PinsItem, RouteItem  # noqa: E402

np = pytest.importorskip("numpy")
W, H = maps.ART_WIDTH, maps.ART_HEIGHT


def test_no_graphics_card_drawing_under_the_tests(app):
    assert not cinematic_gl.available()          # offscreen: the window draws as before


def test_route_lines_for_the_graphics_card(app):
    walk = SimpleNamespace(taxi=False, points=[(10 * i, 0.1 + 0.01 * i, 0.2) for i in range(200)])
    flight = SimpleNamespace(taxi=True, points=[(5000 + 10 * i, 0.5, 0.3 + 0.01 * i) for i in range(5)])
    item = RouteItem([flight, walk], RouteColors("plain", Levels([]), []), ghost_spans=[(1000, 1500)])
    item.use_gpu()
    gpu = item.gpu
    assert gpu.count == 199 + 4                  # a line per pair of points
    assert list(gpu.times) == sorted(gpu.times)  # sorted by the time each ends: drawn by t are the first ones
    assert gpu.drawn(9) == 0 and gpu.drawn(10) == 1 and gpu.drawn(1_000_000) == gpu.count
    table = gpu.table
    # Ids of pieces in the order drawn (later ones nearer); the walk's pieces before the flight's.
    pieces = table[:, 6]
    assert list(pieces) == sorted(pieces)
    assert {int(f) for f in table[:199, 7]} == {0, 2}          # the walk: plain, and the corpse run's lines
    ghost = table[:199][table[:199, 7] == 2]
    assert len(ghost) == 50 and set(np.round(ghost[:, 8:11] * 255).astype(int).tolist()[0]) == set(
        [GHOST_COLOR.red(), GHOST_COLOR.green(), GHOST_COLOR.blue()])
    assert set(table[199:, 7]) == {1.0}                        # the flight's lines are dashed
    # The dashes run on along a piece: each line starts where the one before ended.
    first = table[table[:, 6] == table[0, 6]]
    ends = first[:-1, 5] + np.hypot(first[:-1, 2] - first[:-1, 0], first[:-1, 3] - first[:-1, 1])
    assert np.allclose(ends, first[1:, 5], atol=1e-3)
    # The line up to the marker: from the last point passed to the marker, as new as can be, styled as its line.
    head = gpu.head(1, 51, QPointF(1, 2), QPointF(3, 4), 505.0)
    assert list(head[:4]) == [1, 2, 3, 4] and head[4] == pytest.approx(505.0 - gpu.t0)
    assert head[6] == table[gpu.seg_rows[1][51], 6]


def test_route_item_on_the_gpu_draws_no_layers(app):
    walk = SimpleNamespace(taxi=False, points=[(i, 0.1 + 0.001 * i, 0.2) for i in range(50)])
    item = RouteItem([walk], RouteColors("plain", Levels([]), []))
    item.use_gpu()
    item.prepare([(10.0, QPointF(100, 100), False)])
    item.work(1e18)
    assert item.prepared == [] and item.layer is None and not item.idle


def test_pins_near_the_view_are_those_a_full_look_finds(app):
    pins = [Pin(i, QPointF((i * 37) % W, (i * 53) % H), "!", QColor("red")) for i in range(3000)]
    item = PinsItem(pins)
    item.set_time(2500, animate=False)
    assert item.shown == 2501
    for scale, cx, cy in ((3.0, 300, 200), (12.0, 700, 500), (0.5, W / 2, H / 2)):
        transform = QTransform(scale, 0, 0, scale, 960 - cx * scale, 540 - cy * scale)
        near = QRectF(-200, -200, 1920 + 400, 1080 + 400)
        expected = [i for i in range(item.shown) if near.contains(transform.map(pins[i].pos))]
        got = [i for i in item._near(transform, near) if near.contains(transform.map(pins[i].pos))]
        assert got == expected
    item.set_time(100)                                         # back in time: later pins go
    assert item.shown == 101 and len(item.born) == 101
    item.set_time(200)                                         # new ones pop up from now
    item.tick(0.1)
    assert item.clock - item.born[150] == pytest.approx(0.1)
    assert item.clock - item.born[50] > 0.1


def test_corpse_run_lines_whatever_the_spans_order_or_overlap(app):
    walk = SimpleNamespace(taxi=False, points=[(10 * i, 0.1 + 0.005 * i, 0.2) for i in range(100)])
    spans = [(250, 400), (100, 300), (120, 130), (700, 700), (905, 910)]
    item = RouteItem([walk], RouteColors("plain", Levels([]), []), ghost_spans=spans)
    times, _, _, _, colors = item.segs[0]
    assert [c == GHOST_COLOR for c in colors[1:]] == [any(a < t <= b for a, b in spans) for t in times[1:]]
    assert sum(c == GHOST_COLOR for c in colors[1:]) == 31         # 110..400, and 910


def test_map_pictures_are_drawn_by_one_item_lowest_first(app):
    def picture(color, x, z, visible=True):
        image = QImage(10, 10, QImage.Format.Format_RGBA8888)
        image.fill(QColor(color))
        p = cinematic_gl.MapPicture(image)
        p.setPos(x, 0)
        p.setZValue(z)
        p.setVisible(visible)
        return p

    batch = cinematic_gl.MapBatch(QRectF(0, 0, 100, 100))
    red, blue, green = picture("red", 0, 0.0), picture("blue", 5, 1.0), picture("green", 0, 0.5, visible=False)
    far = picture("white", 500, 0.0)                           # outside the view: left out when drawing
    for p in (red, blue, green, far):
        batch.add(p)
    assert batch.order() == [red, far, blue], "the visible ones, lowest first, equals in the order added"

    def drawn():
        target = QImage(40, 10, QImage.Format.Format_RGB32)
        target.fill(QColor("black"))
        painter = QPainter(target)
        batch.paint(painter, None)                             # (on the processor here: the same pictures and order)
        painter.end()
        return [target.pixelColor(x, 5).name() for x in (2, 7, 12, 20)]

    assert drawn() == ["#ff0000", "#0000ff", "#0000ff", "#000000"]
    green.show()
    blue.setZValue(-1.0)
    assert batch.order() == [blue, red, far, green] and drawn() == ["#008000", "#008000", "#0000ff", "#000000"]
    green.setScale(0.5)                                        # (half the size: 5 px a side)
    assert green.box == (0, 0, 5, 5) and drawn()[:2] == ["#ff0000", "#ff0000"]
    batch.remove(red)
    assert red.batch is None and batch.order() == [blue, far, green]
    batch.remove(red)                                          # (twice does no harm)
    assert drawn() == ["#000000", "#0000ff", "#0000ff", "#000000"]


def test_waiting_map_pictures_are_sent_a_share_each_frame_nearest_first(app, monkeypatch):
    """A waiting picture's pixels go to the graphics card a share each frame: the one begun first, then the one
    nearest the middle of the view; pictures asked for ahead only when none waits."""
    class Card:                                                # (stands in for the context's textures)
        def __init__(self):
            self.rows = {}
            self.log = []

        def send(self, picture, budget):
            done = self.rows.get(picture, 0)
            line = picture.width * 4
            rows = min(picture.height - done, max(1, int(budget // line)))
            self.rows[picture] = done + rows
            self.log.append((picture.tag, rows))
            return rows * line

        def filled(self, picture):
            return self.rows.get(picture, 0) >= picture.height

    def picture(tag, x, waits=True):
        image = QImage(100, 100, QImage.Format.Format_RGBA8888)
        p = cinematic_gl.MapPicture(image, waits=waits, tag=tag)
        p.setPos(x, 0)
        return p

    monkeypatch.setattr(cinematic_gl, "SEND_RATE", 60 * 100 * 4 * 60)       # 60 rows of these in a frame at 60
    batch = cinematic_gl.MapBatch(QRectF(0, 0, 1000, 100))
    ready = []
    batch.on_ready = lambda p: ready.append(p.tag)
    far, near = picture("far", 800), picture("near", 420)
    plain, base = picture("plain", 0, False), picture("base", 0, False)
    for p in (far, near, plain, base):
        batch.add(p)
    batch.send_ahead(base)
    assert list(batch.loading) == [far, near] and not far.ready and plain.ready and base.ready
    card = Card()
    batch._send(card, 500, 50, 1 / 60)
    assert card.log == [("near", 60)] and ready == []
    batch._send(card, 900, 50, 1 / 60)                        # the view moved on: the one begun is finished first
    assert card.log[1:] == [("near", 40), ("far", 20)] and ready == ["near"] and near.ready
    batch._send(card, 900, 50, 1.0)                           # a slow frame gets no more than one at 30 a second
    assert card.log[3:] == [("far", 80), ("base", 40)] and ready == ["near", "far"] and not batch.loading
    late = picture("late", 100)
    batch.add(late)
    batch._send(card, 500, 50, 1 / 60)                        # one waits again: before the one sent ahead
    assert card.log[5:] == [("late", 60)]
    batch.remove(late)                                        # gone before it was complete: nothing more of it
    batch._send(card, 500, 50, 1 / 60)
    assert card.log[6:] == [("base", 60)] and not batch.ahead and ready == ["near", "far"]
    batch.lost(base)                                          # its texture was let go: ahead again
    batch.lost(near)
    assert list(batch.ahead) == [base] and list(batch.loading) == [near] and not near.ready and ready[-1] == "near"


def test_map_view_fits_the_cards_memory():
    assert cinematic_gl.fit(12288, 7000) == (8, 900)     # a big card keeps everything
    assert cinematic_gl.fit(12288, 1200) == (8, 400)     # ... but takes at most a third of what is free
    assert cinematic_gl.fit(6144, None) == (4, 512)      # a mid card: 4x multisampling, fewer textures
    assert cinematic_gl.fit(None, None) == (4, 320)      # unknown memory counts as the smallest
    assert cinematic_gl.fit(2048, 300) == (4, 256)       # never below 256 MB of textures


def test_cinematic_log_records_ticks_and_events(app, tmp_path, monkeypatch):
    from forever_chronicle.ui import cinematic_log
    monkeypatch.setenv("FOREVER_CHRONICLE_HOME", str(tmp_path))
    from PySide6.QtWidgets import QWidget
    window = QWidget()
    window.view = SimpleNamespace(gpu=False, viewport=lambda: window)
    window.t, window.view_map, window.speed = 100.0, maps.WORLD, 4
    log = cinematic_log.CinemaLog(window)
    log.sizes("shown")
    log.tick(0.4)
    log.second_at -= 2
    log.tick(0.016)
    log.write("map world")
    log.close()
    text = (tmp_path / "logs" / "cinematic.log").read_text(encoding="utf-8")
    assert "drawing: processor" in text and "screen " in text
    assert "long tick 400 ms" in text and "ticks 2, slowest 400 ms" in text
    assert "map world" in text and "closed" in text
    cinematic_log.CinemaLog(window).close()                  # the one before is kept
    assert (tmp_path / "logs" / "cinematic.prev.log").exists()
