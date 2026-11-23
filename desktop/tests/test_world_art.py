"""The seamless world map's cells: each shows exactly one opaque picture, the finest the zoom asks for once loaded."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap  # noqa: E402
from PySide6.QtWidgets import QGraphicsScene  # noqa: E402

from forever_chronicle.wow import map_art  # noqa: E402

UNIT = map_art.TILE_UNITS


def _jpg(path, size, color="#806040"):
    path.parent.mkdir(parents=True, exist_ok=True)
    image = QImage(size, size, QImage.Format.Format_RGB32)
    image.fill(QColor(color))
    assert image.save(str(path))


def _detail_map(tmp_path):
    detail = tmp_path / "maps" / "detail"
    base = QImage(1002, 668, QImage.Format.Format_RGB32)
    base.fill(QColor("#203040"))
    detail.mkdir(parents=True)
    assert base.save(str(detail / "base.jpg"))
    for cell in ((3, 3), (4, 3)):                    # land: both levels
        _jpg(detail / "16" / f"{cell[0]}_{cell[1]}.jpg", UNIT * 16 + 4)
        _jpg(detail / "40" / f"{cell[0]}_{cell[1]}.jpg", UNIT * 40 + 4)
    _jpg(detail / "16" / "5_3.jpg", UNIT * 16 + 4)   # coast: only the coarser level


def _visible(world, cell):
    """What the cell draws: the levels (px) of its visible tiles, and whether the base shows there (its piece, or
    far out the whole base picture)."""
    tiles = [px for (px, i, j), item in world.tiles.items() if (i, j) == cell and item.isVisible()]
    return tiles, world.pieces[cell].isVisible() or (world.whole.isVisible() and not tiles)


def test_each_cell_shows_one_picture_the_finest_asked_for(app, tmp_path):
    from forever_chronicle.ui import world_art
    _detail_map(tmp_path)
    scene = QGraphicsScene()
    world = world_art.WorldArt(scene, background=False)
    # (the 16 px tiles are four times finer than the base: also a level of them at half their size)
    assert world.detailed and [(lv.px, lv.shrink) for lv in world.levels] == [(8, 2), (16, 1), (40, 1)]
    view = QRectF(3 * UNIT, 3 * UNIT, 3 * UNIT, UNIT)

    world.update(view, 2.0)                          # far out: the base alone
    assert world.tiles == {} and _visible(world, (3, 3)) == ([], True)
    world.update(QRectF(0, 0, 1002, 668), 2.0)       # the whole world in view: one base picture, not its pieces
    assert world.whole.isVisible() and not any(p.isVisible() for p in world.pieces.values())

    world.update(view, 8.0)                          # the 16 px tiles at half size: all this zoom can show
    assert _visible(world, (3, 3)) == ([8], False) and not world.whole.isVisible()
    assert _visible(world, (6, 3)) == ([], True), "open sea keeps its base piece"
    half = world.tiles[(8, 3, 3)]
    assert half.pixmap().width() == UNIT * 8 + 2 and half.scale() == 1 / 8
    assert half.sceneBoundingRect().center().x() == pytest.approx(3.5 * UNIT)   # (it lies as the whole tile does)

    world.update(view, 12.0)                         # the 16 px level
    assert _visible(world, (3, 3)) == ([16], False) and (8, 3, 3) not in world.tiles
    assert world.tiles[(16, 3, 3)].sceneBoundingRect().center().x() == pytest.approx(3.5 * UNIT)

    world.update(view, 30.0)                         # close: the 40 px level, which replaces the 16 px tile
    assert _visible(world, (3, 3)) == ([40], False)
    assert (16, 3, 3) not in world.tiles, "the coarser tile is let go once the finer one shows"
    assert _visible(world, (5, 3)) == ([16], False), "no finer tile there: the coarser one serves"

    world.update(view, 17.5)                         # a little out again: no reloading at the level's edge
    assert _visible(world, (3, 3)) == ([40], False)

    world.update(QRectF(20 * UNIT, 15 * UNIT, UNIT, UNIT), 30.0)   # moved far away: tiles let go
    assert not any((i, j) == (3, 3) for _, i, j in world.tiles)


def test_the_detailed_map_takes_no_city_maps(app, tmp_path):
    from forever_chronicle.ui import world_art
    _detail_map(tmp_path)
    world = world_art.WorldArt(QGraphicsScene(), background=False)
    world.add_city(1454, QPixmap(10, 10), QRectF(0, 0, 10, 10))
    assert world.cities == {}


def test_the_painted_map_serves_without_the_detailed_one(app, tmp_path, monkeypatch):
    from forever_chronicle.ui import world_art
    world_dir = tmp_path / "maps" / "world"
    base = QImage(1002, 668, QImage.Format.Format_RGB32)
    base.fill(QColor("#203040"))
    world_dir.mkdir(parents=True)
    assert base.save(str(world_dir / "base.jpg"))
    _jpg(world_dir / "3_3.jpg", UNIT * 16 + 4)
    world = world_art.WorldArt(QGraphicsScene(), background=False)
    assert not world.detailed and [lv.px for lv in world.levels] == [8, 16]
    world.update(QRectF(3 * UNIT, 3 * UNIT, UNIT, UNIT), 30.0)
    assert _visible(world, (3, 3)) == ([16], False)
    world.add_city(1454, QPixmap(10, 10), QRectF(0, 0, 10, 10))
    assert 1454 in world.cities


def test_the_graphics_cards_pictures_lie_in_one_item_and_can_be_kept(app, tmp_path):
    """Drawn by the graphics card, every picture is in one scene item (a batch); taken off the scene and put
    back, it shows what it showed (the cinematic keeps the world map while another map shows)."""
    from forever_chronicle.ui import world_art
    _detail_map(tmp_path)
    scene = QGraphicsScene()
    world = world_art.WorldArt(scene, background=False, gpu=True)
    assert world.keepable and scene.items() == [world.batch]
    view = QRectF(3 * UNIT, 3 * UNIT, 3 * UNIT, UNIT)
    world.update(view, 30.0)
    assert _visible(world, (3, 3)) == ([40], False) and _visible(world, (6, 3)) == ([], True)
    tile = world.tiles[(40, 3, 3)]
    assert scene.items() == [world.batch] and tile in world.batch.order()
    assert world.pieces[(3, 3)] not in world.batch.order(), "hidden pictures are not drawn"

    world.detach()
    scene.clear()                                    # another map shows
    assert world.batch.scene() is None
    world.attach()
    assert scene.items() == [world.batch] and tile in world.batch.order()
    world.update(view, 30.0)
    assert world.tiles[(40, 3, 3)] is tile, "nothing was loaded anew"

    world.update(QRectF(20 * UNIT, 15 * UNIT, UNIT, UNIT), 30.0)   # moved far away: tiles let go
    assert tile not in world.batch.pictures and world.tiles == {}


def test_a_tile_for_the_graphics_card_shows_once_it_is_complete_there(app, tmp_path):
    """Decoded in the background and drawn by the graphics card, a tile's pixels are sent a share each frame: its
    cell keeps the picture it showed until the tile is ready, and takes it back should the texture be let go."""
    from forever_chronicle.ui import world_art
    _detail_map(tmp_path)
    scene = QGraphicsScene()
    world = world_art.WorldArt(scene, gpu=True)
    assert world.whole in world.batch.ahead, "the whole base is sent before a flight needs it"
    view = QRectF(3 * UNIT, 3 * UNIT, UNIT, UNIT)

    def draw():                                      # (on the processor nothing is sent: all are complete at once)
        target = QImage(8, 8, QImage.Format.Format_RGB32)
        painter = QPainter(target)
        world.batch.paint(painter, None)
        painter.end()

    world.update(view, 12.0)
    world.loader.wait()
    coarse = world.tiles[(16, 3, 3)]
    assert coarse.waits and not coarse.ready and coarse in world.batch.loading
    assert _visible(world, (3, 3)) == ([], True), "the base piece shows meanwhile"
    draw()
    assert coarse.ready and not world.batch.loading and _visible(world, (3, 3)) == ([16], False)

    world.update(view, 30.0)                         # closer: the finer tile is decoded, but not complete yet
    world.loader.wait()
    fine = world.tiles[(40, 3, 3)]
    assert not fine.ready and _visible(world, (3, 3)) == ([16], False), "the coarser tile stays until then"
    world.update(view, 30.0)
    assert world.tiles[(16, 3, 3)] is coarse, "... and is not let go while it is the one shown"
    draw()
    assert _visible(world, (3, 3)) == ([40], False) and (16, 3, 3) not in world.tiles
    assert coarse not in world.batch.pictures

    world.batch.lost(fine)                           # its texture was let go (the budget): sent anew
    assert not fine.ready and fine in world.batch.loading and _visible(world, (3, 3)) == ([], True)
    draw()
    assert _visible(world, (3, 3)) == ([40], False)

    world.update(view, 12.0)                         # out again before the coarser tile is ready: the finer serves
    world.loader.wait()
    assert _visible(world, (3, 3)) == ([40], False) and not world.tiles[(16, 3, 3)].ready
    world.update(view, 30.0)                         # ... and in again: the tile nobody wants now is not sent
    assert (16, 3, 3) not in world.tiles and not world.batch.loading
