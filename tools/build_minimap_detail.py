"""Builds the detailed world map for the cinematic from the game's minimap tiles, as OpenMap shows it when
zoomed in far (its Map/Close.lua): the minimap's real tree cover, rocks, roads and buildings, softened and warmed
toward the map's parchment. Its water is drawn anew (2026-11-15): where the game's own liquid data (each map tile's
MH2O cells) says there is water, lakes and rivers in one blue-grey (WATER_RGB), the sea shaded by its distance from
the real coast (light at the shore, deeper out, then the painted map's open sea: SEA_*), so lakes and coasts keep the
minimap's sharp shapes. That liquid, not OpenMap's coarse land masks, draws the coasts (MASK_GROW). Telling water
by its colour on the minimap failed (dark meadows passed for lakes, dark green lakes for land), and the painted map
showing through where water was cut out brought its own lakes and coasts (which lie off the real ones) and even its
place names. Lava and slime stay as the minimap draws them. The painted seamless map (maps/world/,
tools/build_world_map.py) stays only where the game has nothing: past the last map tiles (blended in) and on land
the client never finished (UNFINISHED: Quel'Thalas).

The user's choice (2026-11-14): only the detailed map, at every zoom, so the camera never crosses from one map to
another. So every level of the world map is baked with it, each opaque, and the cinematic shows one picture per
place (ui/world_art.py):

    maps/detail/base.jpg        the whole world at BASE_PX pixels per world unit
    maps/detail/16/<i>_<j>.jpg  every world tile (TILE_UNITS a side) at TILE_PX, with TILE_MARGIN pixels of margin
    maps/detail/40/<i>_<j>.jpg  ... at MINI_PX where the minimap has land (TILE_MARGIN pixels of margin too)

The game's minimap tiles (512 px, 533 1/3 yards each; their file IDs from OpenMap's Data/Minimap.lua) and map tiles
(the root ADT of each, from the continent's WDT) are read from the local client (forever_chronicle/wow/casc.py)
and placed by the continent's UiMapAssignment row and
domain/maps.py CONTINENT_IN_WORLD, as every route position is.

    desktop\\.venv\\Scripts\\python -I tools\\build_minimap_detail.py [--openmap FOLDER] [--install WOW_FOLDER]

Rerun after a client patch, an OpenMap update (new tiles) or tools/build_world_map.py.
"""

from __future__ import annotations

import argparse
import io
import math
import re
import shutil
import struct
import sys
from collections import OrderedDict
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "desktop"), str(ROOT / "tools")]
from build_world_map import map_rects  # noqa: E402
from db2 import UI_MAP_ASSIGNMENT, find_install, open_install, table  # noqa: E402
from forever_chronicle.domain import maps  # noqa: E402
from forever_chronicle.wow.map_art import BASE_PX, MINI_PX, TILE_MARGIN, TILE_PX, TILE_UNITS  # noqa: E402

DEFAULT_OPENMAP = Path(r"C:\Program Files (x86)\World of Warcraft\_classic_beta_\Interface\AddOns\OpenMap")
W, H = maps.ART_WIDTH, maps.ART_HEIGHT
TILE_YARDS = 1600 / 3
CONTINENTS = {0: maps.EASTERN_KINGDOMS, 1: maps.KALIMDOR}   # minimap continent (game MapID) -> uiMapID
# OpenMap's tint (Close.lua): the minimap keeps its own colours, softened (MINI_DESAT) and warmed toward the
# parchment (PAPER), with only a hint of the zone's own colour (TONE_SHARE)
MINI_DESAT = 0.35
PAPER = (1.0, 0.93, 0.80)
TONE_SHARE = 0.25
DEFAULT_TONE = (0.56, 0.45, 0.17)
BRIGHTEN = 1.3              # the minimap is much darker than the parchment; lifted so it does not dim the map
CACHE = 400                 # decoded minimap tiles kept
WDT = {0: 775971, 1: 782779}   # world/maps/azeroth/azeroth.wdt, kalimdor.wdt (no names in the client's root)
# Water: the liquid cells, and within them the pixels like the tile's own water (the minimap draws the ground above
# the water level where a cell is only partly wet). Bright liquid (lava, slime) stays as the minimap draws it.
WATER_LIKE = (28, 64)       # colour distance from the tile's water: water .. land
LIQUID_BRIGHT = (100, 140)  # brightest channel: water .. not water (lava, slime)
VOID_DARK = (8, 18)         # no data (the void past a map's edge): at most this bright .. not void
WATER_RGB = (118, 138, 132)  # lakes and rivers (a muted blue-grey; the painted map's own water is olive-grey and read
                            # as mud next to the minimap's greens)
OCEAN = {1250}              # LiquidType of the sea (by far the most cells)
# The sea by its distance from the real coast (2026-11-15, second pass): light at the shore (SEA_NEAR), deeper
# SEA_DEEP_AT world units out (SEA_DEEP), then the painted map's open sea over SEA_FADE. Its colour is taken only
# SEA_CLEAR units off every coast and carried in: the painted map's coasts lie off the real ones and are drawn with
# a wide red-brown hatching (taken from 14 units out it made a brown halo around every continent).
SEA_NEAR = (128, 148, 140)
SEA_DEEP = (100, 122, 122)
SEA_DEEP_AT = 7.0
SEA_FADE = (8.0, 40.0)
SEA_CLEAR = 44
COAST_PX = 1.0              # the distance from the coast is measured at this many pixels per world unit ...
COAST_MAX = 56              # ... up to this many world units
# Land the client never finished: its minimap is void and its map tiles have the sea there, but the painted map has
# Quel'Thalas north of the Plaguelands. No sea is drawn within this area (world units: left, top, right, bottom),
# its edges this soft and lying out in the open sea (following the painted coast instead made lakes and patches of the
# game's sea within the painted land)
UNFINISHED = ((808, 64, 916, 136),)
UNFINISHED_EDGE = 5.0
MASK_GROW = 25              # OpenMap's land masks (coarse, soft, often short of the real coasts) grown by this many
                            # of their pixels (about 10 world units): they only keep the minimap's far-off junk away;
                            # the game's liquid draws the coasts (grown by 5, real land faded into the sea)
SHALLOW = (10, 70)          # the minimap's water this bright (deep .. shallow) shows lakes and rivers this much
                            # lighter ...
SHALLOW_LIFT = 0.14         # ... at most
SHORE_DARK = 0.22           # the water is this much darker right at the shore (a coast line, as the painted map's) ...
SHORE_WIDTH = 0.35          # ... fading out over this many world units
DATA_FADE = 3.0             # the painted map takes over within this many world units of the last map tile


def lua_tables(text: str) -> dict[int, dict[int, int]]:
    """OpenMap's ns.MapMinimap: [continent] = { [x * 64 + y] = file ID }."""
    out: dict[int, dict[int, int]] = {}
    for block in re.finditer(r"\[(\d+)\] = \{(.*?)\n\t\}", text, re.S):
        out[int(block.group(1))] = {int(k): int(v) for k, v in re.findall(r"\[(\d+)\] = (\d+)", block.group(2))}
    return out


def tones(openmap: Path) -> dict[int, tuple[float, float, float]]:
    text = (openmap / "Data" / "Tones.lua").read_text(encoding="utf-8")
    return {int(m): (float(r), float(g), float(b))
            for m, r, g, b in re.findall(r"\[(\d+)\] = \{ ([\d.]+), ([\d.]+), ([\d.]+) \}", text)}


def tint(tone) -> tuple[float, float, float]:
    top = max(*tone, 1e-3)
    return tuple(p + (c / top - p) * TONE_SHARE for p, c in zip(PAPER, tone))


class Continent:
    """Yards on one continent -> world units, through the continent map's own UiMapAssignment row."""

    def __init__(self, ui_map: int, row):
        (self.u0, self.v0), (self.u1, self.v1), (self.x0, self.y0, _, self.x1, self.y1, _) = row[:3]
        self.rect = maps.CONTINENT_IN_WORLD[ui_map]

    def to_world(self, wx: float, wy: float) -> tuple[float, float]:
        u = self.u0 + (self.u1 - self.u0) * (self.y1 - wy) / (self.y1 - self.y0)
        v = self.v0 + (self.v1 - self.v0) * (self.x1 - wx) / (self.x1 - self.x0)
        l, r, t, b = self.rect
        return (l + u * (r - l)) * W, (t + v * (b - t)) * H

    def tile_rect(self, tx: int, ty: int) -> tuple[float, float, float, float]:
        """Minimap tile (x east, y south) -> (left, top, right, bottom) in world units."""
        ax, ay = self.to_world((32 - ty) * TILE_YARDS, (32 - tx) * TILE_YARDS)
        bx, by = self.to_world((31 - ty) * TILE_YARDS, (31 - tx) * TILE_YARDS)
        return min(ax, bx), min(ay, by), max(ax, bx), max(ay, by)


def assignments(install: Path) -> dict[int, list]:
    real = lambda bits: struct.unpack("<f", struct.pack("<I", bits))[0]  # noqa: E731
    out: dict[int, list] = {}
    for r in table(open_install(install), UI_MAP_ASSIGNMENT):
        f = r["fields"]
        out.setdefault(f[4], []).append(([real(v) for v in f[0]], [real(v) for v in f[1]],
                                         [real(v) for v in f[2]], f[6], f[5]))
    return out


def chunks(data: bytes):
    """(magic, body) of a chunked game file (WDT, ADT)."""
    i = 0
    while i + 8 <= len(data):
        magic = data[i:i + 4][::-1].decode("ascii", "replace")
        size = struct.unpack_from("<I", data, i + 4)[0]
        yield magic, data[i + 8:i + 8 + size]
        i += 8 + size


def map_tiles(wdt: bytes) -> np.ndarray:
    """A WDT's MAID: per map tile (index y * 64 + x) its file IDs, the root ADT first."""
    for magic, body in chunks(wdt):
        if magic == "MAID":
            return np.frombuffer(body, "<u4").reshape(64 * 64, -1)
    raise ValueError("no MAID chunk")


def liquid_cells(adt: bytes) -> np.ndarray:
    """A root ADT's liquid (MH2O): (wet, sea), 128 x 128 cells each (rows north to south, as the minimap)."""
    wet = np.zeros((128, 128), bool)
    sea = np.zeros((128, 128), bool)
    for magic, body in chunks(adt):
        if magic != "MH2O":
            continue
        for c in range(256):
            off, layers, _ = struct.unpack_from("<III", body, c * 12)
            if not layers or not off:
                continue
            cy, cx = divmod(c, 16)
            for k in range(layers):
                kind = struct.unpack_from("<H", body, off + k * 24)[0]
                xo, yo, w, h, bitmap = struct.unpack_from("<BBBBI", body, off + k * 24 + 12)
                if bitmap:
                    bits = np.unpackbits(np.frombuffer(body, np.uint8, (w * h + 7) // 8, bitmap), bitorder="little")
                    exists = bits[:w * h].reshape(h, w).astype(bool)
                else:
                    exists = np.ones((h, w), bool)
                wet[cy * 8 + yo:cy * 8 + yo + h, cx * 8 + xo:cx * 8 + xo + w] |= exists
                if kind in OCEAN:
                    sea[cy * 8 + yo:cy * 8 + yo + h, cx * 8 + xo:cx * 8 + xo + w] |= exists
    return wet, sea


class Minimap:
    """For any rectangle of the world: the minimap's colour (tinted), where its land shows, where its water is (drawn
    anew, see Water), how shallow that water looks, and where the game has map data at all."""

    def __init__(self, storage, sources, masks, zone_at, zone_tones):
        self.storage, self.sources, self.masks = storage, sources, masks
        self.zone_at, self.zone_tones = zone_at, zone_tones
        self.cache: OrderedDict[int, tuple] = OrderedDict()

    def _source(self, fid: int, root: int) -> tuple:
        """A minimap tile tinted, where it is land, where water, where that water is the sea, and how shallow it
        looks (each L)."""
        if fid in self.cache:
            self.cache.move_to_end(fid)
            return self.cache[fid]
        img = Image.open(io.BytesIO(self.storage.read_fdid(fid))).convert("RGB")
        if img.size != (512, 512):
            img = img.resize((512, 512), Image.LANCZOS)
        a = np.asarray(img).astype(np.float32)
        bright = a.max(axis=2)
        ramp = lambda x, r: np.clip((x - r[0]) / (r[1] - r[0]), 0, 1)   # noqa: E731
        wet, sea = liquid_cells(self.storage.read_fdid(root)) if root else (np.zeros((128, 128), bool),) * 2
        cells = np.asarray(Image.fromarray((wet * 255).astype(np.uint8)).resize((512, 512), Image.BILINEAR)
                           .filter(ImageFilter.GaussianBlur(1.5)), np.float32) / 255
        water = np.zeros_like(bright)
        deep = np.asarray(Image.fromarray((wet * 255).astype(np.uint8)).resize((512, 512), Image.NEAREST)
                          .filter(ImageFilter.MinFilter(9)), np.float32) > 0
        calm = deep & (bright < LIQUID_BRIGHT[0])
        # Well inside the liquid it is water whatever its colour (the liquid's bitmaps leave islands out); only where
        # a cell is partly wet does the colour tell (one colour for the tile took deep water drawn darker than the
        # tile's shallows for land: a dark square of sea floor in Stranglethorn)
        inner = np.asarray(Image.fromarray((deep * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(2)),
                           np.float32) / 255
        if calm.sum() > 64:
            ref = np.median(a[calm], axis=0)                      # the tile's own water colour
            near = 1 - ramp(np.sqrt(((a - ref) ** 2).sum(axis=2)), WATER_LIKE)
            water = cells * np.maximum(near, inner) * (1 - ramp(bright, LIQUID_BRIGHT))
        elif wet.any():
            water = cells * (1 - ramp(bright, LIQUID_BRIGHT)) * (1 - ramp(bright, (40, 90)))
        void = (1 - ramp(bright, VOID_DARK)) * (1 - water)
        ocean = water * np.asarray(Image.fromarray((sea * 255).astype(np.uint8)).resize((512, 512), Image.BILINEAR),
                                   np.float32) / 255
        land = np.clip(1 - water - void, 0, 1)
        blank = np.full_like(bright, 0.0 if root else 1.0)   # no map data: no sea drawn
        lum = a @ np.array([0.3, 0.55, 0.15], np.float32)
        shallow = ramp(lum, SHALLOW)
        as_l = lambda x: Image.fromarray((np.clip(x, 0, 1) * 255).astype(np.uint8))   # noqa: E731
        img = ImageEnhance.Color(img).enhance(1 - MINI_DESAT)
        # One tint for all (OpenMap tints each tile toward its zone's colour, which leaves straight seams where
        # neighbouring tiles fall in different zones: the cinematic shows them large)
        k = tint(DEFAULT_TONE)
        img = Image.merge("RGB", [band.point(lambda v, f=f: min(255, round(v * f * BRIGHTEN)))
                                  for band, f in zip(img.split(), k)])
        found = (img, as_l(land), as_l(water), as_l(ocean), as_l(shallow), as_l(blank))
        self.cache[fid] = found
        if len(self.cache) > CACHE:
            self.cache.popitem(last=False)
        return found

    def hits(self, x0: float, y0: float, x1: float, y1: float) -> list:
        return [s for s in self.sources if s[0] < x1 and s[2] > x0 and s[1] < y1 and s[3] > y0]

    def at(self, x0: float, y0: float, size: tuple[int, int], px: float):
        """(colour, land, water, sea, shallow, no sea drawn) of the rectangle from (x0, y0), size pixels at px per
        world unit (the rest as L); None where no minimap tile reaches."""
        x1, y1 = x0 + size[0] / px, y0 + size[1] / px
        hit = self.hits(x0, y0, x1, y1)
        if not hit:
            return None
        # Land only within OpenMap's land masks, grown well past the coasts (they are soft and coarse): they keep
        # the minimap's unfinished or hidden places away; water and coasts come from the game's liquid.
        mask = np.zeros((size[1], size[0]), np.uint8)
        for ui_map, m in self.masks.items():
            cl, cr, ct, cb = maps.CONTINENT_IN_WORLD[ui_map]
            cl, cr, ct, cb = cl * W, cr * W, ct * H, cb * H
            if cr <= x0 or cl >= x1 or cb <= y0 or ct >= y1:
                continue
            kx, ky = m.width / (cr - cl), m.height / (cb - ct)
            part = m.transform(size, Image.AFFINE, (kx / px, 0, (x0 - cl) * kx, 0, ky / px, (y0 - ct) * ky),
                               Image.BILINEAR)
            mask = np.maximum(mask, np.asarray(part))
        out = Image.new("RGB", size, (0, 0, 0))
        layers = [Image.new("L", size, 0) for _ in range(5)]
        for sl, st, sr, sb, fid, _, root in hit:
            left, top = math.floor((sl - x0) * px), math.floor((st - y0) * px)
            w = math.floor((sr - x0) * px) - left
            h = math.floor((sb - y0) * px) - top
            if w < 1 or h < 1:
                continue
            img, *parts = self._source(fid, root)
            out.paste(img.resize((w, h), Image.LANCZOS), (left, top))
            for layer, part in zip(layers, parts):
                layer.paste(part.resize((w, h), Image.BILINEAR), (left, top))
        land, water, ocean, shallow, blank = layers
        land = Image.fromarray(np.minimum(np.asarray(land), np.asarray(mask)))
        return out, land, water, ocean, shallow, blank


class Water:
    """How the drawn sea looks, each as a picture of the world at BASE_PX: its distance from the real coast (the
    minimap's dry land, from the game's liquid), the painted map's open sea carried in to the coasts, and how much the
    game's map data counts (none past it: DATA_FADE)."""

    def __init__(self, painted_base: Image.Image, mini: "Minimap", sources):
        size = painted_base.size
        px = BASE_PX
        self.coast = Image.fromarray(self._coast_distance(mini), "F").resize(size, Image.BILINEAR)
        far = np.asarray(self.coast, np.float32)
        # The painted open sea, carried to the coasts (a normalized blur, wider where none is near)
        clear = far >= SEA_CLEAR
        base = np.asarray(painted_base, np.float32)
        colour = np.zeros_like(base)
        filled = np.zeros((size[1], size[0]), bool)
        weight0 = clear.astype(np.float32)
        for sigma in (12, 40, 128, 512):
            weight = self._blur(weight0, sigma)
            ok = (weight > 0.05) & ~filled
            for c in range(3):
                colour[..., c][ok] = (self._blur(base[..., c] * weight0, sigma)[ok] / weight[ok])
            filled |= ok
        colour[~filled] = np.median(base[clear], axis=0)
        colour[clear] = base[clear]
        self.sea = Image.fromarray(colour.clip(0, 255).astype(np.uint8))
        have = Image.new("L", size, 0)
        for sl, st, sr, sb, _, _, root in sources:
            if root:
                have.paste(255, (math.floor(sl * px), math.floor(st * px), math.ceil(sr * px), math.ceil(sb * px)))
        fade = self._blur(np.asarray(have, np.float32) / 255, DATA_FADE * px / 2)
        self.data = Image.fromarray((np.clip((fade - 0.5) / 0.45, 0, 1) * np.asarray(have) / 255 * 255)
                                    .astype(np.uint8))

    @classmethod
    def _coast_distance(cls, mini: "Minimap") -> np.ndarray:
        """World units from the nearest land (up to COAST_MAX), at COAST_PX: the minimap's dry land within OpenMap's
        (grown) land masks, measured by dilating it a pixel at a time, square and diamond in turn (about round)."""
        size = (round(W * COAST_PX), round(H * COAST_PX))
        dry = Image.new("L", size, 0)
        for n, (sl, st, sr, sb, fid, _, root) in enumerate(mini.sources):
            box = tuple(math.floor(v * COAST_PX) for v in (sl, st, sr, sb))
            dry.paste(mini._source(fid, root)[1].resize((box[2] - box[0], box[3] - box[1]), Image.BILINEAR), box[:2])
            print(f"  coast: {n + 1}/{len(mini.sources)} minimap tiles", end="\r")
        print()
        mask = np.zeros((size[1], size[0]), np.uint8)
        for ui_map, m in mini.masks.items():
            cl, cr, ct, cb = maps.CONTINENT_IN_WORLD[ui_map]
            box = (round(cl * W * COAST_PX), round(ct * H * COAST_PX), round(cr * W * COAST_PX),
                   round(cb * H * COAST_PX))
            layer = Image.new("L", size, 0)        # (a continent may reach past the world's picture)
            layer.paste(m.resize((box[2] - box[0], box[3] - box[1]), Image.BILINEAR), box[:2])
            mask = np.maximum(mask, np.asarray(layer))
        cur = (np.asarray(dry) > 127) & (mask > 127)
        dist = np.full(cur.shape, float(COAST_MAX), np.float32)
        for n in range(int(COAST_MAX * COAST_PX) + 1):
            dist[cur & (dist == COAST_MAX)] = n / COAST_PX
            grown = cur.copy()
            grown[1:] |= cur[:-1]
            grown[:-1] |= cur[1:]
            grown[:, 1:] |= cur[:, :-1]
            grown[:, :-1] |= cur[:, 1:]
            if n % 2:                                # square every other step
                diag = grown.copy()
                diag[1:] |= grown[:-1]
                diag[:-1] |= grown[1:]
                grown = diag
            cur = grown
        return cls._blur(dist, 1.5 * COAST_PX)

    @staticmethod
    def _blur(a: np.ndarray, sigma: float) -> np.ndarray:
        """A gaussian blur of a 0..1 (or 0..255) float array, through a smaller picture for wide ones."""
        k = max(1, int(sigma // 8))
        img = Image.fromarray(a.astype(np.float32), "F")
        small = np.asarray(img.resize((max(1, img.width // k), max(1, img.height // k)), Image.BOX)
                           if k > 1 else img, np.float32)
        r = max(1, round(sigma / k * 0.87))         # three box blurs of this radius: about the gaussian
        for _ in range(3):
            for axis in (0, 1):
                pad = np.pad(small, [(r + 1, r) if ax == axis else (0, 0) for ax in (0, 1)], mode="edge")
                c = np.cumsum(pad, axis=axis, dtype=np.float64)
                hi = np.take(c, range(2 * r + 1, c.shape[axis]), axis=axis)
                lo = np.take(c, range(0, c.shape[axis] - 2 * r - 1), axis=axis)
                small = ((hi - lo) / (2 * r + 1)).astype(np.float32)
        return np.asarray(Image.fromarray(small, "F").resize(img.size, Image.BILINEAR), np.float32) if k > 1 \
            else small

    def at(self, x0: float, y0: float, size, px: float) -> tuple[np.ndarray, ...]:
        """(world units from the coast, how much the map data counts (0..1), the open sea's colour) of the
        rectangle."""
        k = BASE_PX / px
        args = (k, 0, x0 * BASE_PX, 0, k, y0 * BASE_PX)
        return tuple(np.asarray(p.transform(size, Image.AFFINE, args, Image.BILINEAR), np.float32) /
                     (255 if p.mode == "L" else 1) for p in (self.coast, self.data, self.sea))


class Painted:
    """The painted seamless map (maps/world/) for any rectangle: its base, and its tiles where there are."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.base = Image.open(folder / "base.jpg").convert("RGB")
        self.tiles = {tuple(map(int, f.stem.split("_"))) for f in folder.glob("*_*.jpg")}

    def at(self, x0: float, y0: float, size: tuple[int, int], px: float) -> Image.Image:
        k = BASE_PX / px
        out = self.base.transform(size, Image.AFFINE, (k, 0, x0 * BASE_PX, 0, k, y0 * BASE_PX), Image.BICUBIC)
        unit, m = TILE_UNITS, TILE_MARGIN / TILE_PX
        x1, y1 = x0 + size[0] / px, y0 + size[1] / px
        k = TILE_PX / px
        for i in range(math.floor(x0 / unit), math.floor(x1 / unit) + 1):
            for j in range(math.floor(y0 / unit), math.floor(y1 / unit) + 1):
                if (i, j) not in self.tiles:
                    continue
                # only where the tile is, its edges rounded as its neighbours' (a pixel into the margin showed
                # the margin's dark edge as a seam line)
                box = (max(0, round((i * unit - x0) * px)), max(0, round((j * unit - y0) * px)),
                       min(size[0], round(((i + 1) * unit - x0) * px)),
                       min(size[1], round(((j + 1) * unit - y0) * px)))
                if box[2] <= box[0] or box[3] <= box[1]:
                    continue
                tile = Image.open(self.folder / f"{i}_{j}.jpg").convert("RGB")
                part = tile.transform(size, Image.AFFINE, (k, 0, (x0 - i * unit + m) * TILE_PX, 0, k,
                                                           (y0 - j * unit + m) * TILE_PX), Image.BICUBIC)
                out.paste(part.crop(box), box[:2])
        return out


def detailed(painted: Painted, mini: Minimap, water: Water, x0: float, y0: float, size, px: float,
             need_land: bool):
    """The detailed map of a rectangle (opaque RGB), or None when need_land and the minimap has no land there."""
    found = mini.at(x0, y0, size, px)
    if found is None:
        if need_land:
            return None
        none = Image.new("L", size, 0)
        found = (Image.new("RGB", size), none, none, none, none, none)
    colour, land, wet, ocean, shallow, blank = found
    if need_land and np.asarray(land).max() < 8:
        return None
    dist, data, open_sea = water.at(x0, y0, size, px)
    under = np.asarray(painted.at(x0, y0, size, px), np.float32)
    xs = x0 + (np.arange(size[0]) + 0.5) / px
    ys = y0 + (np.arange(size[1]) + 0.5) / px
    allowed = np.ones((size[1], size[0]), np.float32)
    for l, t, r, b in UNFINISHED:
        inside = np.minimum(np.minimum(xs - l, r - xs)[None, :], np.minimum(ys - t, b - ys)[:, None])
        allowed *= 1 - np.clip(inside / UNFINISHED_EDGE + 0.5, 0, 1)
    lit = np.asarray(land, np.float32) / 255
    # Darker right off the shore (a coast line, as on the painted map), lighter where the minimap's water is shallow
    shore = np.asarray(land.filter(ImageFilter.GaussianBlur(max(0.6, SHORE_WIDTH * px / 2))), np.float32) / 255
    shore_line = 1 - SHORE_DARK * np.clip(shore * 2.2, 0, 1)
    shade = shore_line * (1 + SHALLOW_LIFT * np.asarray(shallow, np.float32) / 255)
    wet = np.asarray(wet, np.float32) / 255
    lake = np.clip(wet - np.asarray(ocean, np.float32) / 255, 0, 1) * (1 - lit)
    # Whatever is not land nor a lake within the map data is sea (its liquid, the void past the ground, the minimap's
    # odd near-black pixels outside OpenMap's land), except on unfinished land; past the map data all is sea
    sea_part = np.clip(1 - lit - lake, 0, 1) * (1 - np.asarray(blank, np.float32) / 255)
    of_sea = np.clip(sea_part / np.maximum(lake + sea_part, 1e-3), 0, 1)[..., None]  # the sea's share of the water
    smooth = lambda x, lo, hi: (lambda u: u * u * (3 - 2 * u))(np.clip((x - lo) / (hi - lo), 0, 1))  # noqa: E731
    deep = smooth(dist, 0.5, SEA_DEEP_AT)[..., None]
    near = np.array(SEA_NEAR, np.float32) * (1 - deep) + np.array(SEA_DEEP, np.float32) * deep
    out_far = smooth(dist, *SEA_FADE)[..., None]
    # (the sea is lighter only by its distance from the coast: the minimap draws neighbouring tiles' sea in
    # different shades, and lifted by them it showed squares)
    sea_tone = near * shore_line[..., None] * (1 - out_far) + open_sea * out_far
    lake_tone = np.array(WATER_RGB, np.float32) * shade[..., None]
    tone = lake_tone * (1 - of_sea) + sea_tone * of_sea
    shown = np.clip((lake + sea_part * allowed) * data + (1 - data) * allowed * (1 - lit), 0, 1)[..., None]
    out = tone * shown + under * (1 - shown)
    out = np.asarray(colour, np.float32) * lit[..., None] + out * (1 - lit[..., None])
    return Image.fromarray(out.clip(0, 255).astype(np.uint8))


def load(openmap: Path, install_folder: Path | None, world: Path) -> tuple[Painted, Minimap, Water]:
    """The painted map, the minimap (with the game's liquid) and the water, ready to bake any rectangle."""
    install = find_install(install_folder)
    storage = open_install(install)
    print(storage.build_name)
    lists = lua_tables((openmap / "Data" / "Minimap.lua").read_text(encoding="utf-8"))
    zone_tones = tones(openmap)
    assigned = assignments(install)
    zone_rects = {m: (l * W, t * H, r * W, b * H) for m, (l, r, t, b) in map_rects(install, zone_tones).items()}

    def zone_at(x: float, y: float) -> int | None:
        """The smallest zone whose rectangle holds the point (for the tile's tint)."""
        inside = [((r - l) * (b - t), m) for m, (l, t, r, b) in zone_rects.items() if l <= x <= r and t <= y <= b]
        return min(inside)[1] if inside else None

    # every minimap tile's place (world units), file, and its map tile's root file (the liquid)
    sources = []        # (left, top, right, bottom, fid, continent uiMapID, root ADT fid or 0)
    for cont, ui_map in CONTINENTS.items():
        row = min(assigned[ui_map], key=lambda a: a[4])
        c = Continent(ui_map, row)
        roots = map_tiles(storage.read_fdid(WDT[cont]))[:, 0]
        for key, fid in lists.get(cont, {}).items():
            tx, ty = divmod(key, 64)
            sources.append((*c.tile_rect(tx, ty), fid, ui_map, int(roots[ty * 64 + tx])))
    l, t, r, b = sources[0][:4]
    print(f"{len(sources)} minimap tiles ({sum(1 for s in sources if s[6])} with map data), {r - l:.2f} world "
          f"units each ({512 / (r - l):.1f} px per unit native)")

    masks = {}
    for ui_map in CONTINENTS.values():
        img = Image.open(openmap / "Media" / "Textures" / "MapMiniLand" / f"{ui_map}.tga").getchannel("A")
        masks[ui_map] = img
    grown = {ui_map: m.point(lambda v: 255 if v > 24 else 0).filter(ImageFilter.MaxFilter(MASK_GROW))
             for ui_map, m in masks.items()}
    painted = Painted(world)
    mini = Minimap(storage, sources, grown, zone_at, zone_tones)
    return painted, mini, Water(painted.base, mini, sources)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--openmap", type=Path, default=DEFAULT_OPENMAP)
    ap.add_argument("--install", type=Path, help="the World of Warcraft folder (default: found automatically)")
    ap.add_argument("--world", type=Path, default=ROOT / "desktop" / "forever_chronicle" / "maps" / "world")
    ap.add_argument("--out", type=Path, default=ROOT / "desktop" / "forever_chronicle" / "maps" / "detail")
    args = ap.parse_args()
    painted, mini, water = load(args.openmap, args.install, args.world)

    if args.out.exists():
        shutil.rmtree(args.out)
    unit = TILE_UNITS
    cells = [(i, j) for i in range(math.ceil(W / unit)) for j in range(math.ceil(H / unit))]
    total = 0
    for px, need_land in ((MINI_PX, True), (TILE_PX, False)):
        folder = args.out / str(px)
        folder.mkdir(parents=True)
        m = TILE_MARGIN / px
        side = TILE_UNITS * px + 2 * TILE_MARGIN
        count = 0
        for n, (i, j) in enumerate(cells):
            if not need_land and (i, j) not in painted.tiles and \
                    not mini.hits(i * unit, j * unit, (i + 1) * unit, (j + 1) * unit):
                continue                    # open sea: the base serves
            image = detailed(painted, mini, water, i * unit - m, j * unit - m, (side, side), px, need_land)
            if image is None:
                continue
            path = folder / f"{i}_{j}.jpg"
            image.save(path, quality=86 if px == TILE_PX else 84)
            total += path.stat().st_size
            count += 1
            print(f"  {px} px: {n + 1}/{len(cells)} cells, {count} tiles, {total / 1e6:.0f} MB", end="\r")
        print()
    base = detailed(painted, mini, water, 0, 0, painted.base.size, BASE_PX, False)
    base.save(args.out / "base.jpg", quality=88)
    total += (args.out / "base.jpg").stat().st_size
    print(f"{args.out}: {total / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
