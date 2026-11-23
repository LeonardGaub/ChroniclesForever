"""The seamless world map in a graphics scene (the cinematic mode): every zone on one picture of Azeroth, so the
camera glides from one zone into the next instead of switching maps (wow/map_art.py).

The scene's unit is the world unit (the world map 947 at ART_WIDTH x ART_HEIGHT, as every map of the replay). The
world is cut into cells of TILE_UNITS a side, and each cell shows exactly one opaque picture: the finest the zoom
asks for that is loaded (a level's tiles), else a coarser one, else its piece of the whole world's base picture.
Nothing lies under anything else, so a frame blends each screen pixel of the map once (at 4K the map's layers
stacked cost two to three times that). Far out, where many cells show the base, the whole base picture lies under
everything instead of its pieces (hundreds of small pictures cost three times one big one). Tiles are loaded when they first come near the view (decoded in the
background, a coarser picture shows meanwhile; the video export decodes them at once) and let go when the view has
moved on, or once a finer one has taken their cell.

Levels: the base, then each folder of tiles; and where a folder's tiles are three times finer than the level below
or more, the same tiles read at half their size as a level in between (HALF_FROM). A flight seen from high up
(6.7 screen pixels a world unit at 4K) showed some 240 tiles of 516 px at 0.42 of their size, 250 MB of pixels
where the screen can show a quarter; and new pixels cost the graphics card 3 ms a megabyte (cinematic_gl), which
made a flight's frames 200-800 ms long (2026-11-16).

Drawn by the graphics card, a tile's pixels are sent a share each frame (cinematic_gl.MapBatch), so a tile is
shown only once it is `ready`: the coarser picture of its cell stays until then.

The detailed map (tools/build_minimap_detail.py, maps/detail/): the game's minimap over the painted map at every
level, so zooming never crosses from one map to another (the user's choice, 2026-11-14; FC_MINIMAP=0 shows the
painted map instead). Its levels: the base at BASE_PX, tiles at TILE_PX and, where there is land, at MINI_PX.

The painted map (tools/build_world_map.py, maps/world/): the base and tiles at TILE_PX. City maps (much finer than
their zone's painting of them) fade in where they belong while the player is inside the city, and out on leaving
it: they do not fit the zone art round them. The detailed map has the cities in it and takes no city maps.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPixmap
from PySide6.QtWidgets import QGraphicsPixmapItem, QGraphicsScene

from ..domain import maps
from ..wow import map_art
from . import cinematic_gl
from .cinematic_fx import clamp
from .image_loader import ImageLoader, decode

W, H = maps.ART_WIDTH, maps.ART_HEIGHT
LEVEL_FROM = 1.15       # a level comes in where the next coarser one would be stretched this much (device pixels)
LEVEL_BACK = 0.9        # ... and goes again only below this share of that (no reloading back and forth)
HALF_FROM = 3.0         # a folder's tiles this many times finer than the level below: a level of them at half size
PIECES_MAX = 40         # more cells than this showing the base: the whole base picture serves instead of pieces
NEAR = 0.5              # tiles are loaded this many tile widths past the view ...
KEEP = 1.0              # ... and stay loaded until this many past it
CITY_FADE = 0.8         # seconds a city's map takes to fade in or out (painted map)
SOFT_EDGE = 0.09        # share of a city map's width and height that fades out (hides its frame)
Z_BASE, Z_TILES, Z_CITIES = -3.0, -2.0, -1.0
DETAILED = os.environ.get("FC_MINIMAP", "1") != "0"     # (FC_MINIMAP=0: the painted map, to compare)


def available() -> bool:
    return _folder() is not None


def _folder() -> tuple[Path, list[tuple[int, Path]]] | None:
    """The map's base picture and its levels (pixels per world unit, folder), coarse to fine."""
    detail = map_art.maps_dir() / "detail"
    if DETAILED and (detail / "base.jpg").is_file():
        levels = [(px, detail / str(px)) for px in (map_art.TILE_PX, map_art.MINI_PX)]
        return detail / "base.jpg", [(px, f) for px, f in levels if f.is_dir()]
    base = map_art.world_base()
    return (base, [(map_art.TILE_PX, base.parent)]) if base is not None else None


def soft_edges(pixmap: QPixmap) -> QPixmap:
    """A map's art fading out towards its edges, to lie on a coarser map without showing its frame."""
    soft = QPixmap(pixmap.size())
    soft.fill(Qt.GlobalColor.transparent)
    painter = QPainter(soft)
    painter.drawPixmap(0, 0, pixmap)
    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
    for horizontal in (True, False):
        size = pixmap.width() if horizontal else pixmap.height()
        edge = QLinearGradient(0, 0, size, 0) if horizontal else QLinearGradient(0, 0, 0, size)
        for at, alpha in ((0, 0), (SOFT_EDGE * 0.35, 0), (SOFT_EDGE, 255), (1 - SOFT_EDGE, 255),
                          (1 - SOFT_EDGE * 0.35, 0), (1, 0)):
            edge.setColorAt(at, QColor(0, 0, 0, alpha))
        painter.fillRect(soft.rect(), edge)
    painter.end()
    return soft


@dataclass
class _Level:
    px: int                                  # pixels per world unit (of its pictures as they are loaded)
    folder: Path
    shrink: int = 1                          # its tiles are the folder's at 1/shrink of their size
    known: set = field(default_factory=set)  # cells it has a tile for
    tiles: dict = field(default_factory=dict)     # cell -> item
    pending: set = field(default_factory=set)     # cells being decoded

    def path(self, cell: tuple[int, int]) -> Path:
        return self.folder / f"{cell[0]}_{cell[1]}.jpg"


class WorldArt:
    def __init__(self, scene: QGraphicsScene, background: bool = True, gpu: bool = False, root=None):
        """background: tiles are decoded in worker threads (False: at once, for the video export).
        gpu: the view is drawn by the graphics card: pictures are cinematic_gl.MapPicture (textures), all drawn
        by one item (batch).
        root: the item the pictures hang under (the view's camera, cinematic_fx.CinemaView; None: the scene)."""
        self.scene = scene
        self.gpu = gpu
        self.root = root
        self.batch: cinematic_gl.MapBatch | None = None
        if gpu:
            self.batch = cinematic_gl.MapBatch(QRectF(-W, -H, 3 * W, 3 * H))
            self.batch.setZValue(Z_BASE - 1)
            self._add(self.batch)
        self.loader = ImageLoader(scene) if background else None
        found = _folder()
        self.detailed = found is not None and found[0].parent.name == "detail"
        self.levels: list[_Level] = []
        self.pieces: dict = {}                           # the base, one piece per cell ...
        self.whole = None                                 # ... and all of it, far out
        self.wanted: dict[tuple[int, int], int] = {}     # cell -> level index it should show (-1: the base)
        self.level = -1                                   # the level the zoom asks for
        self.far = False                                  # the whole base shows (not its pieces)
        self.cities: dict[int, QGraphicsPixmapItem] = {}
        if found is None:
            return
        base_path, levels = found
        below = map_art.BASE_PX
        for px, folder in levels:
            known = set()
            for f in folder.glob("*_*.jpg"):
                i, _, j = f.stem.partition("_")
                if i.isdigit() and j.isdigit():
                    known.add((int(i), int(j)))
            if px >= below * HALF_FROM and px % 2 == 0:
                self.levels.append(_Level(px // 2, folder, 2, set(known)))
            self.levels.append(_Level(px, folder, 1, known))
            below = px
        if self.batch is not None:
            self.batch.on_ready = self._ready
        self._cut_base(QImage(str(base_path)) if gpu else QPixmap(str(base_path)))

    @property
    def tiles(self) -> dict:
        """Every loaded tile, (level px, i, j) -> item (for tests and diagnostics)."""
        return {(lv.px, *cell): item for lv in self.levels for cell, item in lv.tiles.items()}

    def _picture(self, picture, tile=None):
        """A map picture in the scene (QPixmap; a QImage for the graphics card), drawn smooth.
        tile: (level index, cell) of a tile. Decoded in the background and drawn by the graphics card, a tile
        is sent there bit by bit and is ready (to be shown) only then; everything else at once."""
        if self.batch is not None:
            item = cinematic_gl.MapPicture(picture, waits=tile is not None and self.loader is not None, tag=tile)
            self.batch.add(item)
            return item
        item = self.scene.addPixmap(picture)
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        if self.root is not None:
            item.setParentItem(self.root)
        return item

    def _add(self, item) -> None:
        if self.root is not None:
            item.setParentItem(self.root)
        else:
            self.scene.addItem(item)

    def _remove(self, item) -> None:
        if self.batch is not None:
            self.batch.remove(item)
        else:
            self.scene.removeItem(item)

    @property
    def keepable(self) -> bool:
        """True if it can be taken off the scene and put back (detach, attach): all it shows is in its batch."""
        return self.batch is not None and not self.cities

    def detach(self) -> None:
        """Takes its pictures off the scene, to be kept while the scene shows another map (keepable only)."""
        if self.batch.scene() is not None:
            self.batch.scene().removeItem(self.batch)

    def attach(self, root=None) -> None:
        """Puts its pictures back on the scene, as they were (root: as given when it was made)."""
        self.root = root
        self._add(self.batch)

    def _cut_base(self, base) -> None:
        """The base picture as one piece per cell (a pixel of margin round each), so a cell with a tile does not
        draw the base under it; and whole, for far out."""
        if base.isNull():
            return
        if self.gpu:
            base = cinematic_gl.gpu_image(base)
        unit = map_art.TILE_UNITS
        k = base.width() / W                     # base pixels per world unit
        self.whole = self._picture(base)
        self.whole.setScale(1 / k)
        self.whole.setZValue(Z_BASE - 0.5)
        self.whole.hide()
        if self.batch is not None:               # (43 MB that show all at once when a flight pulls far back)
            self.batch.send_ahead(self.whole)
        for i in range(math.ceil(W / unit)):
            for j in range(math.ceil(H / unit)):
                left, top = max(0, math.floor(i * unit * k) - 1), max(0, math.floor(j * unit * k) - 1)
                right = min(base.width(), math.ceil((i + 1) * unit * k) + 1)
                bottom = min(base.height(), math.ceil((j + 1) * unit * k) + 1)
                item = self._picture(base.copy(left, top, right - left, bottom - top))
                item.setScale(1 / k)
                item.setPos(left / k, top / k)
                item.setZValue(Z_BASE)
                self.pieces[(i, j)] = item

    def add_city(self, map_id: int, pixmap: QPixmap, rect: QRectF) -> None:
        """A city's map (soft edges) lying at rect (world units). The detailed map has its cities: none there."""
        if self.detailed:
            return
        item = self.scene.addPixmap(pixmap)
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        if self.root is not None:
            item.setParentItem(self.root)
        item.setPos(rect.topLeft())
        item.setScale(rect.width() / pixmap.width())
        item.setZValue(Z_CITIES)
        item.setOpacity(0.0)
        item.hide()
        self.cities[map_id] = item

    def _dpr(self) -> float:
        views = self.scene.views()
        return views[0].devicePixelRatioF() if views else 1.0

    def _level_for(self, scale: float) -> int:
        """The level the zoom asks for (scale: screen pixels per world unit), -1 for the base; with a little
        hysteresis, so a camera resting near a level's edge does not load and drop it over and over."""
        px = scale * self._dpr()
        coarser = [map_art.BASE_PX] + [lv.px for lv in self.levels]
        want = -1
        for n in range(len(self.levels)):
            edge = coarser[n] * LEVEL_FROM * (LEVEL_BACK if n <= self.level else 1.0)
            if px >= edge:
                want = n
        return want

    def update(self, visible: QRectF, scale: float, zone: int | None = None, dt: float = 0.0) -> None:
        """Brings in the detail near the view (visible: the view's rectangle in world units; scale: screen pixels
        per world unit) and fades the city the player is in (zone) in, the others out (dt: real seconds since the
        last update; 0 sets them at once)."""
        unit = map_art.TILE_UNITS
        self.level = self._level_for(scale)
        near = visible.adjusted(-unit * NEAR, -unit * NEAR, unit * NEAR, unit * NEAR)
        wanted: dict[tuple[int, int], int] = {}
        for i in range(math.floor(near.left() / unit), math.floor(near.right() / unit) + 1):
            for j in range(math.floor(near.top() / unit), math.floor(near.bottom() / unit) + 1):
                n = self.level
                while n >= 0 and (i, j) not in self.levels[n].known:
                    n -= 1                       # (no tile that fine here: the sea, the minimap's gaps)
                wanted[(i, j)] = n
        self.wanted = wanted
        middle = visible.center()
        mi, mj = middle.x() / unit - 0.5, middle.y() / unit - 0.5
        for cell in sorted(wanted, key=lambda c: abs(c[0] - mi) + abs(c[1] - mj)):   # the middle of the view first
            if wanted[cell] >= 0:
                self._request(wanted[cell], cell)
        keep = visible.adjusted(-unit * KEEP, -unit * KEEP, unit * KEEP, unit * KEEP)
        for n, level in enumerate(self.levels):
            for cell in list(level.tiles):
                want = wanted.get(cell)
                inside = keep.intersects(QRectF(cell[0] * unit, cell[1] * unit, unit, unit))
                # let go: far from the view, or its cell has the picture it should show (this one is not it)
                if not inside or (want is not None and want != n and self._shown(cell) != n):
                    self._remove(level.tiles.pop(cell))
        on_base = sum(1 for cell in wanted if self._shown(cell) < 0)
        self.far = on_base > PIECES_MAX
        if self.whole is not None:
            self.whole.setVisible(self.far)
        for cell in wanted:
            self._show(cell)
        self._fade_cities(zone, dt)

    def _shown(self, cell: tuple[int, int]) -> int:
        """The level whose picture the cell shows: the wanted one once loaded (and ready), else the finest that
        is (-1: base)."""
        want = self.wanted.get(cell, -1)
        if want >= 0 and self._usable(want, cell):
            return want
        for n in range(len(self.levels) - 1, -1, -1):
            if self._usable(n, cell):
                return n
        return -1

    def _usable(self, n: int, cell: tuple[int, int]) -> bool:
        item = self.levels[n].tiles.get(cell)
        return item is not None and getattr(item, "ready", True)

    def _show(self, cell: tuple[int, int]) -> None:
        shown = self._shown(cell)
        for n, level in enumerate(self.levels):
            item = level.tiles.get(cell)
            if item is not None:
                item.setVisible(n == shown)
        piece = self.pieces.get(cell)
        if piece is not None:
            piece.setVisible(shown < 0 and not self.far)

    def _request(self, n: int, cell: tuple[int, int]) -> None:
        level = self.levels[n]
        if cell in level.tiles or cell in level.pending:
            return
        path = level.path(cell)
        if self.loader is None:
            self._add_tile(n, cell, decode(str(path), shrink=level.shrink))
        else:
            level.pending.add(cell)
            self.loader.request(str(path), lambda image, n=n, cell=cell: self._loaded(n, cell, image),
                                convert=QImage.Format.Format_RGBA8888 if self.gpu else None, shrink=level.shrink)

    def _loaded(self, n: int, cell: tuple[int, int], image: QImage | None) -> None:
        self.levels[n].pending.discard(cell)
        if self.wanted.get(cell) == n and cell not in self.levels[n].tiles:
            self._add_tile(n, cell, image)
            self._settle(n, cell)

    def _ready(self, item) -> None:
        """A tile is complete on the graphics card (or its texture was let go: not ready, to be sent again)."""
        if item.tag is not None:
            n, cell = item.tag
            if self.levels[n].tiles.get(cell) is item:
                self._settle(n, cell)

    def _settle(self, n: int, cell: tuple[int, int]) -> None:
        """Shows the cell's picture; with its tile of level n showing, the picture it replaces is no longer
        needed."""
        self._show(cell)
        if self.wanted.get(cell) == n and self._shown(cell) == n:
            for m, level in enumerate(self.levels):
                if m != n and cell in level.tiles:
                    self._remove(level.tiles.pop(cell))

    def _add_tile(self, n: int, cell: tuple[int, int], image: QImage | None) -> None:
        level = self.levels[n]
        if image is None or image.isNull():
            level.known.discard(cell)
            return
        unit = map_art.TILE_UNITS
        item = self._picture(image if self.gpu else QPixmap.fromImage(image), (n, cell))
        item.setScale(1 / level.px)
        margin = map_art.TILE_MARGIN / (level.px * level.shrink)
        item.setPos(cell[0] * unit - margin, cell[1] * unit - margin)
        item.setZValue(Z_TILES + n * 0.01)
        level.tiles[cell] = item

    def _fade_cities(self, zone: int | None, dt: float) -> None:
        for map_id, item in self.cities.items():
            target = 1.0 if map_id == zone else 0.0
            step = dt / CITY_FADE if dt > 0 else 1.0
            now = item.opacity()
            alpha = target if abs(now - target) <= step else now + math.copysign(step, target - now)
            item.setOpacity(clamp(alpha))
            item.setVisible(alpha > 0.003)
