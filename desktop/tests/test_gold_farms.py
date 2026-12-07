"""The Gold tab: the bundled list, the choice by class and level, the update download and the page."""

import io
import json
import os
import time
import urllib.error

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from forever_chronicle import gold_farms, i18n  # noqa: E402
from forever_chronicle.gold_farms import Farm, FarmList, FetchResult, Item, Link  # noqa: E402


def farm(id: str, gold: tuple[int, int], classes: tuple[str, ...] = (), level: int = 60) -> dict:
    return {"id": id, "name": {"de": id.title(), "en": id}, "place": {"en": "Somewhere"}, "gold": list(gold),
            "classes": list(classes), "min_level": level, "professions": ["mining"], "note": {}, "source": "test"}


def listing(updated: str, *farms: dict) -> dict:
    return {"format": 1, "updated": updated, "sources": [{"name": "Guide", "url": "https://example.org/g"}],
            "farms": list(farms)}


def serve(monkeypatch, payload: bytes | Exception):
    def fake_open(url, timeout, accept="application/octet-stream"):
        if isinstance(payload, Exception):
            raise payload
        return io.BytesIO(payload)
    monkeypatch.setattr(gold_farms, "_open", fake_open)


def test_bundled_list_is_complete():
    """The file that ships: every entry is read, every class has something at 60, and all its texts exist in both
    languages (classes and professions have a translation)."""
    raw = json.loads(gold_farms.bundled_path().read_text(encoding="utf-8"))
    found = gold_farms.parse(raw)
    assert found is not None and len(found.farms) == len(raw["farms"]) >= 20, "no entry was skipped as unreadable"
    assert len({f.id for f in found.farms}) == len(found.farms)
    assert all(url.startswith("https://") for _name, url in found.sources) and found.sources
    for f in found.farms:
        assert f.name.get("de") and f.name.get("en") and f.source
        assert set(f.note) <= {"de", "en"} and bool(f.note.get("de")) == bool(f.note.get("en"))
        assert all(p in gold_farms.PROFESSIONS for p in f.professions)
        assert f.why.get("de") and f.why.get("en") and f.links, f"{f.id}: every farm says why it pays and where it is from"
        assert all(item.name.get("en") for item in f.items)
    raw_farms = {entry["id"]: entry for entry in raw["farms"]}
    for f in found.farms:   # nothing was dropped as unreadable (a link that is not https, an item without an id)
        assert len(f.links) == len(raw_farms[f.id]["links"]) and len(f.items) == len(raw_farms[f.id].get("items", []))
    assert [name for name, _url in found.item_links] == ["TSM", "Wowhead"]
    item = next(item for f in found.farms for item in f.items if item.id == 7082)
    assert found.item_urls(item, "eu") == [("TSM", "https://tradeskillmaster.com/forever/eu/items/7082"),
                                           ("Wowhead", "https://www.wowhead.com/forever/item=7082")]
    for lang in ("de", "en"):
        for key in [f"class.{c}" for c in gold_farms.CLASSES] + [f"gold.prof.{p}" for p in gold_farms.PROFESSIONS]:
            assert key in i18n.STRINGS[lang], key
    for cls in gold_farms.CLASSES:
        assert found.for_character(cls, 60), cls


def test_choice_by_class_and_level():
    found = gold_farms.parse(listing("2026-12-07", farm("mage60", (100, 100), ("MAGE",)), farm("any60", (43, 65)),
                                     farm("hunter60", (55, 90), ("HUNTER",)), farm("warrior60", (80, 90), ("WARRIOR",)),
                                     farm("mage40", (40, 50), ("MAGE",), 40), farm("herbs", (0, 45), (), 30)))
    ids = lambda cls=None, level=None: [f.id for f in found.for_character(cls, level)]  # noqa: E731
    assert ids() == ["mage60", "warrior60", "hunter60", "any60", "mage40", "herbs"], "by the top, then the bottom"
    assert ids("MAGE", 60) == ["mage60", "any60", "mage40", "herbs"]
    assert ids("mage", 45) == ["mage40", "herbs"], "a level 45 cannot do the level 60 farms"
    assert ids("SHAMAN", 29) == []
    assert ids("HUNTER", None) == ["hunter60", "any60", "herbs"], "an unknown level does not narrow the list"


def test_unreadable_entries_and_files():
    good = farm("good", (10, 20))
    bad = [farm("no-gold", (0, 0)), farm("reversed", (30, 20)), farm("new-class", (5, 9), ("MONK",)),
           {**good, "gold": "many"}, {**good, "name": {}}, "text"]
    found = gold_farms.parse(listing("2026-12-07", good, *bad))
    assert [f.id for f in found.farms] == ["good"], "what this version cannot show is skipped, never shown wrong"
    assert gold_farms.parse(listing("2026-12-07")) is None, "a list without farms is no list"
    assert gold_farms.parse({**listing("2026-12-07", good), "format": 2}) is None, "a newer format is refused"
    assert gold_farms.parse([]) is None and gold_farms.parse({"format": 1, "farms": [good]}) is None


def test_reasons_links_and_items():
    """The optional details: only https links and whole items are kept, and the item pages come from the file's
    patterns."""
    rich = {**farm("rich", (10, 20)), "why": {"de": "Darum.", "en": "Because."},
            "links": [{"title": "A video", "url": "https://video.example/watch?v=1", "kind": "video"},
                      {"title": "A guide", "url": "https://guide.example/farm"},
                      {"title": "A film", "url": "https://film.example/", "kind": "film"},
                      {"title": "Plain http", "url": "http://guide.example/farm"},
                      {"title": "A script", "url": "javascript:alert(1)"},
                      {"title": "Broken out", "url": 'https://x.example/"><b>'},
                      {"title": "", "url": "https://guide.example/untitled"}, "text"],
            "items": [{"id": 7082, "name": {"de": "Essenz der Luft", "en": "Essence of Air"}},
                      {"id": 0, "name": {"en": "No id"}}, {"id": "7080", "name": {"en": "Text id"}},
                      {"id": True, "name": {"en": "Yes"}}, {"id": 5, "name": {}}]}
    data = {**listing("2026-12-07", rich, farm("plain", (1, 2))),
            "item_links": [{"name": "Prices", "url": "https://prices.example/{region}/items/{id}"},
                           {"name": "Database", "url": "https://db.example/item={id}"},
                           {"name": "No id", "url": "https://db.example/items"},
                           {"name": "Plain http", "url": "http://db.example/item={id}"}]}
    found = gold_farms.parse(data)
    rich, plain = found.farms
    assert rich.why == {"de": "Darum.", "en": "Because."}
    assert rich.links == (Link("A video", "https://video.example/watch?v=1", "video"),
                          Link("A guide", "https://guide.example/farm", "guide"),
                          Link("A film", "https://film.example/", "guide"))
    assert rich.items == (Item(7082, {"de": "Essenz der Luft", "en": "Essence of Air"}),)
    assert plain.why == {} and plain.links == () and plain.items == (), "an entry without details is still a farm"
    assert found.item_urls(rich.items[0], "us") == [("Prices", "https://prices.example/us/items/7082"),
                                                    ("Database", "https://db.example/item=7082")]
    assert found.item_urls(rich.items[0], "moon")[0][1] == "https://prices.example/eu/items/7082", "an unknown region"


def test_fetch_keeps_only_a_newer_list(monkeypatch):
    bundled = gold_farms.load()
    assert bundled.updated and not gold_farms.downloaded_path().exists()

    serve(monkeypatch, json.dumps(listing(bundled.updated, farm("same", (1, 2)))).encode())
    assert gold_farms.fetch() == FetchResult("current", bundled.updated)
    assert not gold_farms.downloaded_path().exists() and gold_farms.load() == bundled

    serve(monkeypatch, json.dumps(listing("2099-01-01", farm("newer", (7, 9), ("ROGUE",)))).encode())
    assert gold_farms.fetch() == FetchResult("updated", "2099-01-01")
    assert [f.id for f in gold_farms.load().farms] == ["newer"], "the downloaded list wins over the bundled one"
    assert gold_farms.fetch().status == "current", "the same list again brings nothing new"

    for payload in (b"<html>not found</html>", json.dumps(listing("2099-02-02")).encode(), b"x" * (gold_farms.MAX_BYTES + 1),
                    urllib.error.URLError("no internet")):
        serve(monkeypatch, payload)
        assert gold_farms.fetch().status == "failed"
    assert gold_farms.load().updated == "2099-01-01", "a failed download leaves the list alone"

    gold_farms.downloaded_path().write_text("{broken", encoding="utf-8")
    assert gold_farms.load() == bundled, "a damaged download falls back to the bundled list"


def test_gold_page(app, ctx, imported, monkeypatch):
    from forever_chronicle.ui.main_window import MainWindow
    from forever_chronicle.ui.pages import gold as gold_page

    shown = FarmList("2026-12-07", (("Guide", "https://example.org/g"),), (
        Farm("hunter", {"de": "Tribut-Run", "en": "Tribute run"}, {"de": "Düsterbruch Nord"}, 55, 90, ("HUNTER",), 60, (),
             {"de": "Unsicher."}, "Guide A", {"de": "Der Tribut bringt <viel>.", "en": "The tribute pays."},
             (Link("Das Video", "https://video.example/watch?v=1", "video"), Link("Der Guide", "https://guide.example/t", "guide")),
             (Item(7082, {"de": "Essenz der Luft", "en": "Essence of Air"}),)),
        Farm("turtles", {"de": "Schildkröten"}, {"de": "Tanaris"}, 41, 42, (), 1, ("skinning", "mining"), {}, ""),
        Farm("herbs", {"de": "Kräuter"}, {}, 0, 45, (), 1, ("herbalism",), {}, ""),
        Farm("mage", {"de": "Magier-Pull"}, {}, 100, 100, ("MAGE",), 1, (), {}, ""),
        Farm("late", {"de": "Erst ab 60"}, {}, 94, 94, (), 60, (), {}, "")),
        (("Preise", "https://prices.example/{region}/items/{id}"), ("Datenbank", "https://db.example/item={id}")))
    monkeypatch.setattr(gold_farms, "load", lambda: shown)

    window = MainWindow(ctx)
    page = window.page("tab.gold")
    char = ctx.repo.character(window.current_character_id())
    assert char.class_file == "HUNTER" and char.level < 60, "the fixture's character"
    window.show_page(page)
    cell = lambda row, column: page.table.item(row, column).text()  # noqa: E731

    assert page.title._full == f"Gold farmen: {char.class_name}, Stufe {char.level}"
    assert [cell(r, gold_page.METHOD) for r in range(page.table.rowCount())] == ["Kräuter", "Schildkröten"], \
        "only what this class can do at this level, the best first"
    assert cell(0, gold_page.GOLD) == "bis 45" and cell(1, gold_page.GOLD) == "41–42"
    assert cell(1, gold_page.NEEDS) == "Kürschnerei, Bergbau" and page.table.isColumnHidden(gold_page.CLASS)
    assert "07.12.2026" in page.info.text() and "https://example.org/g" in page.info.text()
    assert page.chosen_farm().id == "herbs" and page.details_box.title() == "Kräuter", "the best method's details"
    assert page.details_gold.text() == "bis 45 Gold pro Stunde" and page.details.text() == "", "nothing known about it"
    assert page.details_links.text() == ""
    assert page.region.isHidden(), "no items: no auction house region to choose"

    page.everything.setChecked(True)
    assert page.title._full == "Gold farmen: alle Klassen und Stufen" and not page.table.isColumnHidden(gold_page.CLASS)
    assert [cell(r, gold_page.GOLD) for r in range(5)] == ["100", "94", "55–90", "bis 45", "41–42"]
    assert [cell(r, gold_page.CLASS) for r in range(3)] == ["Magier", "Alle", "Jäger"]
    assert page.chosen_farm().id == "herbs", "the chosen method stays chosen when the list changes"

    # The details of the chosen method: why it pays, its note, its items with their pages, its guides and videos.
    page.table.selectRow(2)
    details, links = page.details.text(), page.details_links.text()
    assert page.details_box.title() == "Tribut-Run  ·  Düsterbruch Nord" and page.details_gold.text() == "55–90 Gold pro Stunde"
    assert "Warum es sich lohnt" in details and "Der Tribut bringt &lt;viel&gt;." in details, "texts are never markup"
    assert "Unsicher." in details and "Quelle: Guide A" in details
    assert "Essenz der Luft" in links and 'href="https://prices.example/eu/items/7082"' in links
    assert 'href="https://db.example/item=7082"' in links and ">Preise</a>" in links and ">Datenbank</a>" in links
    assert '▶&nbsp;<a href="https://video.example/watch?v=1"' in links and ">Das Video</a>" in links
    assert '<br><a href="https://guide.example/t"' in links, "a guide has no play sign"
    assert not page.region.isHidden() and page.region.currentData() == "eu"
    page.region.setCurrentIndex(page.region.findData("us"))
    assert 'href="https://prices.example/us/items/7082"' in page.details_links.text()
    assert ctx.config.extra["gold_region"] == "us", "the region is kept"
    i18n.set_language("en")
    window.show_page(page)
    assert cell(2, gold_page.METHOD) == "Tribute run" and cell(2, gold_page.CLASS) == "Hunter"
    assert page.chosen_farm().id == "hunter" and "The tribute pays." in page.details.text()
    assert "Essence of Air" in page.details_links.text()
    assert cell(0, gold_page.METHOD) == "Magier-Pull", "a text that exists in one language only is still shown"
    i18n.set_language("de")
    page.everything.setChecked(False)

    # The update button: the download runs beside the window, its answer is shown and the table filled again.
    newer = FarmList("2026-12-20", (), (Farm("new", {"de": "Neue Methode"}, {}, 70, 80, (), 1, (), {}, ""),))

    def fetch() -> FetchResult:
        monkeypatch.setattr(gold_farms, "load", lambda: newer)
        return FetchResult("updated", "2026-12-20")

    def click(fetch) -> None:
        page.fetch = fetch
        page.update_button.click()
        assert page.fetching and not page.update_button.isEnabled() and page.update_button.text() == "Lädt …"
        page.update_list()                       # a second click during the download starts nothing
        for _ in range(500):
            if not page.fetching:
                break
            app.processEvents()
            time.sleep(0.005)
        assert not page.fetching and page.update_button.isEnabled() and page.update_button.text() == "Aktualisieren"

    assert page.message.isHidden()
    click(fetch)
    assert page.message.text() == "Neue Liste vom 20.12.2026 geladen." and not page.message.isHidden()
    assert cell(0, gold_page.METHOD) == "Neue Methode" and "20.12.2026" in page.info.text()
    click(lambda: FetchResult("current", "2026-12-20"))
    assert page.message.text() == "Die Liste ist schon die neueste."
    click(lambda: 1 / 0)
    assert page.message.text().startswith("Die Liste konnte nicht geladen werden"), "a crash is a failed download"
    assert cell(0, gold_page.METHOD) == "Neue Methode", "the list stays"
    window.show_page(window.page("tab.home"))
    window.show_page(page)
    assert page.message.isHidden(), "the answer is gone once the page was left"

    monkeypatch.setattr(gold_farms, "load", lambda: FarmList())
    window.show_page(page)
    assert page.table.isHidden() and page.empty.text() == "Für diese Klasse und Stufe steht noch nichts in der Liste."
    assert page.details_box.isHidden() and page.chosen_farm() is None
    window.close()
