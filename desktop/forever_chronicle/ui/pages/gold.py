"""Gold: the gold farming methods the shown character can do (its class and level), the best gold an hour first.

The list is gold_farms.py's (a researched file that comes with the app). "Aktualisieren" downloads the newest one from
the repository in a worker thread; the answer comes back to the main thread and the table is filled again. The box
"Alle Klassen und Stufen" shows the whole list, then with the class column."""

from __future__ import annotations

import datetime
import html
import threading

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QHeaderView, QLabel, QPushButton, QTableWidgetItem, QVBoxLayout

from ... import gold_farms, i18n
from ...i18n import tr
from .. import theme
from ..widgets import ElidedLabel, Page, muted, table

GOLD, METHOD, PLACE, CLASS, LEVEL, NEEDS, NOTE = range(7)
COLUMNS = ("gold", "method", "place", "class", "level", "needs", "note")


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


class GoldPage(Page):
    title_key = "tab.gold"
    _fetched = Signal(object)          # gold_farms.FetchResult, from the worker thread

    def __init__(self, ctx):
        super().__init__(ctx)
        self.farms = gold_farms.FarmList()
        self.fetch = gold_farms.fetch   # tests put their own in
        self.fetching = False
        self._result: gold_farms.FetchResult | None = None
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

        # Never wider than the page: method and note share the room that is left, and a long note wraps.
        self.table = table(len(COLUMNS), NOTE)
        self.table.horizontalHeader().setSectionResizeMode(METHOD, QHeaderView.ResizeMode.Stretch)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setWordWrap(True)
        root.addWidget(self.table, 1)
        self.empty = muted()
        root.addWidget(self.empty)
        self.message = QLabel()
        self.message.setStyleSheet(theme.font_css(11, theme.GOLD))
        self.message.hide()
        root.addWidget(self.message)
        self.info = muted()
        self.info.setTextFormat(Qt.TextFormat.RichText)
        self.info.setOpenExternalLinks(True)
        root.addWidget(self.info)

    # -- showing ------------------------------------------------------------------------------------------------

    def refresh(self) -> None:
        self.farms = gold_farms.load()
        self.everything.setText(tr("gold.everything"))
        self.update_button.setText(tr("gold.updating" if self.fetching else "gold.update"))
        self.update_button.setToolTip(tr("gold.update_tip"))
        self.table.setHorizontalHeaderLabels([tr(f"gold.col.{name}") for name in COLUMNS])
        sources = ", ".join(f'<a href="{html.escape(url, quote=True)}" style="color: {theme.GOLD};">{html.escape(name)}</a>'
                            if url.startswith("https://") else html.escape(name) for name, url in self.farms.sources)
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
        self.table.setColumnHidden(CLASS, mine)
        self.table.setRowCount(len(farms))
        lang = i18n.language()
        for row, farm in enumerate(farms):
            note = gold_farms.text(farm.note, lang)
            cells = [gold_text(farm), gold_farms.text(farm.name, lang), gold_farms.text(farm.place, lang),
                     ", ".join(tr(f"class.{c}") for c in farm.classes) or tr("gold.any_class"), str(farm.min_level),
                     ", ".join(tr(f"gold.prof.{p}") for p in farm.professions), note]
            tip = "\n".join(part for part in (note, tr("gold.source", source=farm.source) if farm.source else "") if part)
            for column, value in enumerate(cells):
                item = QTableWidgetItem(value)
                item.setToolTip(tip)
                if column == GOLD:
                    item.setForeground(QColor(theme.GOLD))
                elif column == CLASS:
                    item.setForeground(QColor(theme.class_color(farm.classes[0]) if len(farm.classes) == 1
                                              else theme.MUTED if not farm.classes else theme.TEXT))
                elif column == LEVEL:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, column, item)
        self.table.resizeRowsToContents()
        QTimer.singleShot(0, self.table.resizeRowsToContents)   # again once the columns have their new widths
        self.table.setVisible(bool(farms))
        self.empty.setVisible(not farms)
        self.empty.setText(tr("gold.none"))

    def resizeEvent(self, event) -> None:  # noqa: N802 - wrapped notes need other row heights at another width
        super().resizeEvent(event)
        self.table.resizeRowsToContents()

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
