"""Gold farming methods for the Gold page (ui/pages/gold.py): what a character of a class and level can farm, sorted
by gold an hour.

The list is a researched file, ``gold_farms.json``: guide sites' and creators' figures, collected by hand (the app
cannot judge web pages itself). One copy comes with the app; the page's update button downloads the newest one from the
public repository (``fetch``) into the app's data folder. ``load`` takes whichever of the two is newer (``updated``).
So new numbers reach every installed app as soon as the file is pushed, without a new release.

The file::

    {"format": 1, "updated": "2026-12-07T18:00", "sources": [{"name": ..., "url": ...}],
     "item_links": [{"name": "TSM", "url": "https://.../{region}/items/{id}"}],
     "farms": [{"id": ..., "name": {"de": ..., "en": ...}, "place": {...}, "gold": [min, max],
                "classes": ["MAGE"], "min_level": 60, "professions": ["mining"], "note": {...}, "source": ...,
                "why": {...}, "links": [{"title": ..., "url": "https://...", "kind": "video"}],
                "items": [{"id": 7082, "name": {...}}]}]}

``updated`` is the research's ISO date, with a time when a day has a second list; the later text wins.
``classes`` empty: every class. ``gold`` [0, max]: "up to max". ``why`` (why the farm pays), ``links`` (videos and
guides about it) and ``items`` (what carries the value) are optional. ``item_links`` are the pages an item is looked
up on (``item_urls``): address patterns with ``{id}`` and, for auction house prices, ``{region}``; they live in the
file, so a site that moves is repaired by a new list. Only https addresses are taken. Entries the app cannot read are
skipped, so a newer file with fields this version does not know still works; a higher ``format`` is refused.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

from .config import app_home
from .updater import REPOSITORY, _open

FORMAT = 1
FILE = "gold_farms.json"
URL = f"https://raw.githubusercontent.com/{REPOSITORY}/main/desktop/forever_chronicle/{FILE}"
MAX_BYTES = 1024 * 1024
CLASSES = ("DRUID", "HUNTER", "MAGE", "PALADIN", "PRIEST", "ROGUE", "SHAMAN", "WARLOCK", "WARRIOR")
PROFESSIONS = ("alchemy", "blacksmithing", "cooking", "enchanting", "engineering", "fishing", "herbalism",
               "leatherworking", "mining", "skinning", "tailoring")


REGIONS = ("eu", "us", "kr", "tw")
LINK_KINDS = ("video", "guide")


@dataclass(frozen=True)
class Link:
    title: str
    url: str
    kind: str                         # one of LINK_KINDS


@dataclass(frozen=True)
class Item:
    id: int                           # the game's item id
    name: dict


@dataclass(frozen=True)
class Farm:
    id: str
    name: dict
    place: dict
    gold_min: int
    gold_max: int
    classes: tuple[str, ...]          # class tokens ("MAGE"); empty: every class
    min_level: int
    professions: tuple[str, ...]
    note: dict
    source: str
    why: dict = field(default_factory=dict)
    links: tuple[Link, ...] = ()
    items: tuple[Item, ...] = ()

    def fits(self, class_file: str | None, level: int | None) -> bool:
        """A character of this class and level can do it. An unknown class or level does not narrow the list."""
        if class_file and self.classes and class_file.upper() not in self.classes:
            return False
        return not level or level >= self.min_level


@dataclass(frozen=True)
class FarmList:
    updated: str = ""                  # ISO date of the research
    sources: tuple[tuple[str, str], ...] = ()     # (name, url)
    farms: tuple[Farm, ...] = field(default_factory=tuple)
    item_links: tuple[tuple[str, str], ...] = ()  # (site name, address pattern with {id} and maybe {region})

    def item_urls(self, item: Item, region: str) -> list[tuple[str, str]]:
        """Where the item can be looked up: (site name, address), e.g. its live auction house prices."""
        region = region if region in REGIONS else REGIONS[0]
        return [(name, url.replace("{id}", str(item.id)).replace("{region}", region)) for name, url in self.item_links]

    def for_character(self, class_file: str | None = None, level: int | None = None) -> list[Farm]:
        """The farms the character can do, the best gold an hour first (by the range's top, then its bottom)."""
        return sorted((f for f in self.farms if f.fits(class_file, level)),
                      key=lambda f: (-f.gold_max, -f.gold_min, f.min_level, f.id))


@dataclass
class FetchResult:
    status: str                        # "updated", "current" or "failed"
    updated: str = ""                  # the downloaded list's date
    error: str = ""


def text(texts: dict, lang: str) -> str:
    """A farm's name, place or note in the language, else in English, else in whatever language it has."""
    return str(texts.get(lang) or texts.get("en") or next(iter(texts.values()), ""))


# -- reading ----------------------------------------------------------------------------------------------------

def _texts(value) -> dict:
    return {k: v for k, v in value.items() if isinstance(k, str) and isinstance(v, str)} if isinstance(value, dict) else {}


def _is_id(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _https(value) -> bool:
    return isinstance(value, str) and value.startswith("https://") and not any(c.isspace() or c in '"<>' for c in value)


def _links(value) -> tuple[Link, ...]:
    return tuple(Link(e["title"], e["url"], e["kind"] if e.get("kind") in LINK_KINDS else "guide")
                 for e in (value if isinstance(value, list) else [])
                 if isinstance(e, dict) and isinstance(e.get("title"), str) and e["title"] and _https(e.get("url")))


def _items(value) -> tuple[Item, ...]:
    return tuple(Item(e["id"], _texts(e.get("name"))) for e in (value if isinstance(value, list) else [])
                 if isinstance(e, dict) and _is_id(e.get("id")) and _texts(e.get("name")))


def _farm(entry) -> Farm | None:
    if not isinstance(entry, dict):
        return None
    gold, name = entry.get("gold"), _texts(entry.get("name"))
    if not (isinstance(gold, list) and len(gold) == 2 and all(isinstance(g, int) and not isinstance(g, bool) for g in gold)):
        return None
    low, high = gold
    if not name or not isinstance(entry.get("id"), str) or low < 0 or high <= 0 or low > high:
        return None
    level = entry.get("min_level")
    classes = entry.get("classes") if isinstance(entry.get("classes"), list) else []
    if any(c not in CLASSES for c in classes):       # a class this version does not know: not "every class"
        return None
    professions = entry.get("professions") if isinstance(entry.get("professions"), list) else []
    return Farm(entry["id"], name, _texts(entry.get("place")), low, high, tuple(classes),
                level if isinstance(level, int) and not isinstance(level, bool) and level > 0 else 1,
                tuple(p for p in professions if isinstance(p, str)), _texts(entry.get("note")),
                str(entry.get("source") or ""), _texts(entry.get("why")), _links(entry.get("links")),
                _items(entry.get("items")))


def parse(data) -> FarmList | None:
    """The list from the file's JSON; None when it is not one this version can show."""
    if not isinstance(data, dict) or data.get("format") != FORMAT or not isinstance(data.get("updated"), str):
        return None
    farms = [f for f in map(_farm, data.get("farms") if isinstance(data.get("farms"), list) else []) if f]
    if not farms:
        return None
    sources = tuple((str(s.get("name") or ""), str(s.get("url") or ""))
                    for s in data.get("sources") or [] if isinstance(s, dict) and s.get("name"))
    item_links = tuple((s["name"], s["url"]) for s in data.get("item_links") or []
                       if isinstance(s, dict) and isinstance(s.get("name"), str) and s["name"]
                       and _https(s.get("url")) and "{id}" in s["url"])
    return FarmList(data["updated"], sources, tuple(farms), item_links)


def bundled_path() -> Path:
    return Path(__file__).resolve().with_name(FILE)


def downloaded_path() -> Path:
    return app_home() / FILE


def _read(path: Path) -> FarmList | None:
    try:
        return parse(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def load() -> FarmList:
    """The newer of the downloaded and the bundled list (an empty one if neither can be read)."""
    lists = [found for found in (_read(downloaded_path()), _read(bundled_path())) if found]
    return max(lists, key=lambda found: found.updated, default=FarmList())


# -- the update button ------------------------------------------------------------------------------------------

def fetch(url: str = URL, timeout: float = 10) -> FetchResult:
    """Downloads the repository's list. Kept (and "updated") only when it is newer than the one ``load`` gives now;
    the same or an older one is "current". Never raises: without internet or with a broken file it is "failed"."""
    try:
        with _open(url, timeout, "application/json") as response:
            raw = response.read(MAX_BYTES + 1)
    except OSError as exc:                                # URLError and HTTPError are OSErrors
        return FetchResult("failed", error=str(exc))
    try:
        found = parse(json.loads(raw.decode("utf-8"))) if len(raw) <= MAX_BYTES else None
    except ValueError:
        found = None
    if found is None:
        return FetchResult("failed", error="unreadable list")
    if found.updated <= load().updated:
        return FetchResult("current", found.updated)
    target = downloaded_path()
    part = target.with_name(target.name + ".part")
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(raw)
        os.replace(part, target)
    except OSError as exc:
        return FetchResult("failed", found.updated, str(exc))
    return FetchResult("updated", found.updated)
