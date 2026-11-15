"""The cinematic's graphics-card drawing (ui/cinematic_gl.py): what can be checked without a graphics card: the
route's line table and the pins' lookup near the view. (The window under the tests draws on the processor.)"""

import os
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, QRectF  # noqa: E402
from PySide6.QtGui import QColor, QTransform  # noqa: E402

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
