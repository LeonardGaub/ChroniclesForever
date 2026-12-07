"""Gold: the gold farming methods the shown character can do (its class and level), the best gold an hour first.

The list is gold_farms.py's (a researched file that comes with the app). "Aktualisieren" downloads the newest one from
the repository in a worker thread; the answer comes back to the main thread and the table is filled again. The box
"Alle Klassen und Stufen" shows the whole list, then with the class column.

Under the table, the chosen method's details in two columns: on the left why it pays and its note, on the right the
items that carry the value (each with links to its live auction house prices and its database page, for the region
chosen above them) and the guides and videos about it. The links open in the browser."""

from __future__ import annotations

import datetime
import html
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFrame, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                               QScrollArea, QTableWidgetItem, QVBoxLayout)

from ... import gold_farms, i18n
from ...i18n import tr
from .. import theme
from ..widgets import ElidedLabel, Page, muted, table

GOLD, METHOD, PLACE, CLASS, LEVEL, NEEDS = range(6)
COLUMNS = ("gold", "method", "place", "class", "level", "needs")
FARM = Qt.ItemDataRole.UserRole        # on a row's first cell: its gold_farms.Farm
REGION_KEY = "gold_region"             # in the settings: whose auction houses the item links show


def gold_text(farm: gold_farms.Farm) -> str:
    """"95–105", "100", or "bis 45" for a figure that is only an upper limit."""
    if farm.gold_min <= 0:
        return tr("gold.up_to", max=farm.gold_max)
    return str(farm.gold_max) if farm.gold_min == farm.gold_max else f"{farm.gold_min}–{farm.gold_max}"


def date_text(iso: str) -> str:
    try:
        return datetime.date.fromisoformat(iso[:10]).strftime(tr("common.date"))
    except ValueError:
        return iso or tr("common.unknown")


def link(url: str, text: str) -> str:
    return f'<a href="{html.escape(url, quote=True)}" style="color: {theme.GOLD};">{html.escape(text)}</a>'


def detail_html(farms: gold_farms.FarmList, farm: gold_farms.Farm, lang: str, region: str) -> tuple[str, str]:
    """The details of a method as rich text, only the parts the list has for it: (why, note and source; items and
    links)."""
    def part(title_key: str, lines: list[str]) -> str:
        head = f'<span style="color: {theme.GOLD};">{html.escape(tr(title_key))}</span>'
        return f'<p style="margin: 0 0 8px 0;">{head}<br>{"<br>".join(lines)}</p>'

    about, links = [], []
    why, note = gold_farms.text(farm.why, lang), gold_farms.text(farm.note, lang)
    if note:                            # first: it says how far the figure can be trusted
        about.append(part("gold.note", [html.escape(note)]))
    if why:
        about.append(part("gold.why", [html.escape(why)]))
    if farm.items:
        links.append(part("gold.items", [
            html.escape(gold_farms.text(item.name, lang)) + "".join(
                "&nbsp;&nbsp;·&nbsp;&nbsp;" + link(url, name) for name, url in farms.item_urls(item, region))
            for item in farm.items]))
    if farm.links:
        links.append(part("gold.links", [
            ("▶&nbsp;" if entry.kind == "video" else "") + link(entry.url, entry.title) for entry in farm.links]))
    if farm.source:
        about.append(f'<p style="margin: 0; color: {theme.MUTED};">{html.escape(tr("gold.source", source=farm.source))}</p>')
    return "".join(about), "".join(links)


class GoldPage(Page):
    title_key = "tab.gold"
    _fetched = Signal(object)          # gold_farms.FetchResult, from the worker thread

    def __init__(self, ctx):
        super().__init__(ctx)
        self.farms = gold_farms.FarmList()
        self.fetch = gold_farms.fetch   # tests put their own in
        self.fetching = False
        self._result: gold_farms.FetchResult | None = None
        self._chosen: str | None = None    # the id of the method whose details are shown
        self._fetched.connect(self._fetch_done, Qt.ConnectionType.QueuedConnection)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)
        top = QHBoxLayout()
        self.title = ElidedLabel()      # a heading that never pushes the box and the button out of the window
        self.title.setObjectName("Heading")
        self.everything = QCheckBox()
        self.everything.toggled.connect(lambda _on: self._fill())
        self.update_button = QPushButton()
        self.update_button.clicked.connect(self.update_list)
        top.addWidget(self.title, 1)
        top.addWidget(self.everything)
        top.addWidget(self.update_button)
        root.addLayout(top)

        # Never wider than the page: method and place share the room that is left. The note is in the details.
        self.table = table(len(COLUMNS), METHOD)
        self.table.horizontalHeader().setSectionResizeMode(PLACE, QHeaderView.ResizeMode.Stretch)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setSelectionMode(self.table.SelectionMode.SingleSelection)
        self.table.itemSelectionChanged.connect(self._show_details)
        root.addWidget(self.table, 1)
        self.empty = muted()
        root.addWidget(self.empty)

        self.details_box = QGroupBox()
        box = QVBoxLayout(self.details_box)
        head = QHBoxLayout()
        self.details_gold = QLabel()
        self.details_gold.setStyleSheet(theme.font_css(11, theme.GOLD))
        self.region_label = muted()
        self.region_label.setWordWrap(False)
        self.region = QComboBox()
        for code in gold_farms.REGIONS:
            self.region.addItem(code.upper(), code)
        chosen = self.ctx.config.extra.get(REGION_KEY)
        self.region.setCurrentIndex(max(0, self.region.findData(chosen)))
        self.region.currentIndexChanged.connect(self._region_chosen)
        head.addWidget(self.details_gold, 1)
        head.addWidget(self.region_label)
        head.addWidget(self.region)
        box.addLayout(head)
        columns = QHBoxLayout()
        columns.setSpacing(18)
        self.details, self.details_links = (self._details_column(columns) for _ in range(2))
        box.addLayout(columns, 1)
        root.addWidget(self.details_box, 1)

        self.message = QLabel()
        self.message.setStyleSheet(theme.font_css(11, theme.GOLD))
        self.message.hide()
        root.addWidget(self.message)
        self.info = muted()
        self.info.setTextFormat(Qt.TextFormat.RichText)
        self.info.setOpenExternalLinks(True)
        root.addWidget(self.info)

    def _details_column(self, columns: QHBoxLayout) -> QLabel:
        """One of the two columns of the details: rich text with links, scrolling by itself when it is long."""
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setWordWrap(True)
        label.setOpenExternalLinks(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        label.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        scroll = QScrollArea()
        scroll.setWidget(label)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        columns.addWidget(scroll, 1)
        return label

    # -- showing ------------------------------------------------------------------------------------------------

    def refresh(self) -> None:
        self.farms = gold_farms.load()
        self.everything.setText(tr("gold.everything"))
        self.update_button.setText(tr("gold.updating" if self.fetching else "gold.update"))
        self.update_button.setToolTip(tr("gold.update_tip"))
        self.region_label.setText(tr("gold.region"))
        self.region.setToolTip(tr("gold.region_tip"))
        self.table.setHorizontalHeaderLabels([tr(f"gold.col.{name}") for name in COLUMNS])
        sources = ", ".join(link(url, name) if url.startswith("https://") else html.escape(name)
                            for name, url in self.farms.sources)
        self.info.setText(tr("gold.info", date=date_text(self.farms.updated), sources=sources or "–"))
        self._show_result()
        self._fill()

    def leave(self) -> None:
        self._result = None             # the update's answer is news only while the page stays open
        self.message.hide()

    def _fill(self) -> None:
        char = self.ctx.repo.character(self.character_id)
        mine = char is not None and not self.everything.isChecked()
        if mine:
            self.title.setText(tr("gold.title_for", cls=char.class_name or "?", level=char.level or "?"))
            farms = self.farms.for_character(char.class_file, char.level)
        else:
            self.title.setText(tr("gold.title_all"))
            farms = self.farms.for_character()
        self.everything.setVisible(char is not None)
        chosen = self._chosen
        self.table.blockSignals(True)       # the details follow once, below
        self.table.setColumnHidden(CLASS, mine)
        self.table.setRowCount(len(farms))
        lang = i18n.language()
        for row, farm in enumerate(farms):
            cells = [gold_text(farm), gold_farms.text(farm.name, lang), gold_farms.text(farm.place, lang),
                     ", ".join(tr(f"class.{c}") for c in farm.classes) or tr("gold.any_class"), str(farm.min_level),
                     ", ".join(tr(f"gold.prof.{p}") for p in farm.professions)]
            for column, value in enumerate(cells):
                item = QTableWidgetItem(value)
                if column in (METHOD, PLACE):
                    item.setToolTip(value)      # these two end in "…" when the window is narrow
                if column == GOLD:
                    item.setData(FARM, farm)
                    item.setForeground(QColor(theme.GOLD))
                elif column == CLASS:
                    item.setForeground(QColor(theme.class_color(farm.classes[0]) if len(farm.classes) == 1
                                              else theme.MUTED if not farm.classes else theme.TEXT))
                elif column == LEVEL:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, column, item)
        # The method chosen before stays chosen, else the best one is.
        self.table.selectRow(next((row for row, farm in enumerate(farms) if farm.id == chosen), 0))
        self.table.blockSignals(False)
        self.table.setVisible(bool(farms))
        self.empty.setVisible(not farms)
        self.empty.setText(tr("gold.none"))
        self._show_details()

    def chosen_farm(self) -> gold_farms.Farm | None:
        rows = self.table.selectionModel().selectedRows() if self.table.rowCount() else []
        item = self.table.item(rows[0].row(), GOLD) if rows else None
        return item.data(FARM) if item else None

    def _show_details(self) -> None:
        farm = self.chosen_farm()
        self.details_box.setVisible(farm is not None)
        if farm is None:
            return
        self._chosen = farm.id
        lang = i18n.language()
        place = gold_farms.text(farm.place, lang)
        self.details_box.setTitle(gold_farms.text(farm.name, lang) + (f"  ·  {place}" if place else ""))
        self.details_gold.setText(tr("gold.per_hour", gold=gold_text(farm)))
        has_prices = bool(farm.items) and any("{region}" in url for _name, url in self.farms.item_links)
        self.region_label.setVisible(has_prices)
        self.region.setVisible(has_prices)
        about, links = detail_html(self.farms, farm, lang, self.region.currentData())
        self.details.setText(about)
        self.details_links.setText(links)

    def _region_chosen(self) -> None:
        self.ctx.config.set(REGION_KEY, self.region.currentData())
        self._show_details()

    # -- the update button --------------------------------------------------------------------------------------

    def update_list(self) -> None:
        """Downloads the newest list without blocking the window; one download at a time."""
        if self.fetching:
            return
        self.fetching = True
        self.update_button.setEnabled(False)
        self.update_button.setText(tr("gold.updating"))
        fetch = self.fetch

        def work() -> None:
            try:
                result = fetch()
            except Exception as exc:    # never leave the button stuck
                result = gold_farms.FetchResult("failed", error=str(exc))
            try:
                self._fetched.emit(result)
            except RuntimeError:        # the window was closed meanwhile
                pass

        threading.Thread(target=work, name="gold-farms", daemon=True).start()

    def _fetch_done(self, result: gold_farms.FetchResult) -> None:
        self.fetching = False
        self.update_button.setEnabled(True)
        self._result = result
        self.refresh()

    def _show_result(self) -> None:
        result = self._result
        self.message.setVisible(result is not None)
        if result is None:
            return
        if result.status == "updated":
            self.message.setText(tr("gold.updated", date=date_text(result.updated)))
        else:
            self.message.setText(tr("gold.current" if result.status == "current" else "gold.failed"))
