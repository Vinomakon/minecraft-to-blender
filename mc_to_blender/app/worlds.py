"""The window for choosing a world, and the button that opens it."""
import datetime
import os
from dataclasses import dataclass

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QComboBox, QDialog, QFileDialog, QHBoxLayout,
                               QLineEdit, QListView, QListWidget, QListWidgetItem, QPushButton, QSizePolicy,
                               QStackedWidget, QStyle, QStyledItemDelegate, QVBoxLayout)

import style
from core import detect, testworlds
from core.job import probe
from core.world import WorldError
from lists import DATA, back, draw_icon, line

CARD_WIDE, CARD_TALL = 290, 112


def when(seconds):
    """'today 14:05', 'yesterday', '3 May 2026'"""
    if not seconds:
        return ""
    try:
        t = datetime.datetime.fromtimestamp(seconds)
    except (OverflowError, OSError, ValueError):
        return ""
    days = (datetime.date.today() - t.date()).days
    if days == 0:
        return f"today {t:%H:%M}"
    if days == 1:
        return "yesterday"
    return f"{t.day} {t:%b %Y}"


def nice(launcher):
    return "Minecraft Launcher" if launcher == "Minecraft" else launcher


def words(*parts):
    return "  ·  ".join(p for p in parts if p)


@dataclass
class Entry:
    path: str
    group: object           # detect.Group
    played: float
    name: str
    version: str = ""
    problem: str = ""
    icon: object = None

    def matches(self, text):
        i = self.group.instance
        hay = " ".join((self.name, os.path.basename(self.path), self.version, i.name, i.loader, nice(i.launcher)))
        return all(w in hay.lower() for w in text.lower().split())


class WorldButton(QAbstractButton):
    """The current world: picture, name, and version with the day it was last played."""

    def __init__(self):
        super().__init__()
        self.name, self.detail, self.icon_px = "Choose a world", "", None
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setToolTip("Choose another world")

    def fill(self, info, loader=""):
        self.name, self.detail = info.name, words(info.version or "version unknown", loader, when(info.last_played))
        self.icon_px = QPixmap(os.path.join(info.path, "icon.png"))
        self.setAccessibleName(f"World {info.name}. Choose another one")
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        wide = max(QFontMetrics(style.font(*f)).horizontalAdvance(t) for f, t in (((14, True), self.name),
                                                                                  ((12, False), self.detail)))
        return QSize(min(max(wide + 92, 180), 330), 48)

    def minimumSizeHint(self):
        return QSize(150, 48)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        box = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QColor(style.ACCENT) if self.hasFocus() else Qt.PenStyle.NoPen)
        p.setBrush(QColor("#333d43" if self.underMouse() else style.RAISED))
        p.drawRoundedRect(box, 8, 8)
        draw_icon(p, QRectF(8, 8, 32, 32), self.icon_px, self.name)
        text = QRectF(50, 5, self.width() - 82, 20)
        line(p, text if self.detail else text.translated(0, 9), self.name, 14, True)
        line(p, text.translated(0, 18), self.detail, 12, ink=style.SOFT)
        x, y = box.right() - 17, box.center().y()
        path = QPainterPath()
        path.moveTo(x - 4, y - 2)
        path.lineTo(x, y + 2)
        path.lineTo(x + 4, y - 2)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QColor(style.SOFT))
        p.drawPath(path)


class CardPainter(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return self.parent().gridSize()

    def paint(self, p, option, index):
        e = index.data(DATA)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect).adjusted(4, 4, -4, -4)
        back(p, r, option, option.state & QStyle.StateFlag.State_Selected)
        draw_icon(p, QRectF(r.left() + 12, r.top() + 12, 80, 80), e.icon, e.name, 8)
        text = QRectF(r.left() + 106, r.top() + 11, r.width() - 120, 22)
        line(p, text, e.name, 15, True)
        i = e.group.instance
        line(p, text.translated(0, 23), e.problem or words(e.version or i.version, i.loader), 13,
             ink=style.WARN if e.problem else style.TEXT)
        line(p, text.translated(0, 43), "Played " + when(e.played) if e.played else "", 12, ink=style.SOFT)
        line(p, text.translated(0, 61), i.name or nice(i.launcher), 12, ink=style.SOFT)
        p.restore()


class SidePainter(QStyledItemDelegate):
    """Launchers in bold with their instances below. The number of worlds stands on the right."""

    def sizeHint(self, option, index):
        return QSize(100, 34 if index.data(DATA)[0] != "instance" else 30)

    def paint(self, p, option, index):
        kind, _, count = index.data(DATA)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect)
        chosen = option.state & QStyle.StateFlag.State_Selected
        if chosen or option.state & QStyle.StateFlag.State_MouseOver:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(style.RAISED))
            p.drawRoundedRect(r.adjusted(0, 1, 0, -1), 6, 6)
        if chosen:
            p.fillRect(QRectF(r.left(), r.top() + 8, 3, r.height() - 16), QColor(style.ACCENT))
        inset = 24 if kind == "instance" else 10
        line(p, r.adjusted(inset, 0, -34, 0), index.data(Qt.ItemDataRole.DisplayRole), 13, kind != "instance")
        p.setFont(style.font(12))
        p.setPen(QColor(style.SOFT))
        p.drawText(r.adjusted(0, 0, -10, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, str(count))
        p.restore()


class Cards(QListWidget):
    """As many cards side by side as fit."""

    def __init__(self):
        super().__init__()
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMouseTracking(True)
        self.setProperty("plain", True)
        self.setUniformItemSizes(True)
        self.setGridSize(QSize(CARD_WIDE, CARD_TALL))
        self.setItemDelegate(CardPainter(self))

    def resizeEvent(self, event):
        room = self.width() - 16         # the scroll bar's place stays free, so that cards never jump
        self.setGridSize(QSize(room // max(1, room // CARD_WIDE), CARD_TALL))
        super().resizeEvent(event)


class WorldWindow(QDialog):
    picked = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("window")
        self.setWindowTitle("Choose a world")
        self.setMinimumSize(620, 380)
        self.resize(940, 600)
        self.entries, self.todo, self.current = [], [], None

        self.side = QListWidget()
        self.side.setProperty("plain", True)
        self.side.setItemDelegate(SidePainter(self.side))
        self.side.setMouseTracking(True)
        self.side.setFixedWidth(230)
        self.side.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.side.currentRowChanged.connect(lambda _: self.show_cards())
        self.add = QPushButton("Add folder…")
        self.add.setToolTip("An instance, a launcher's instances folder, a saves folder or a single world")
        self.add.clicked.connect(self.browse)
        self.gone = QPushButton("Take off the list")
        self.gone.setToolTip("The folder itself stays where it is")
        self.gone.clicked.connect(self.forget)
        left = QVBoxLayout()
        left.setSpacing(8)
        left.addWidget(self.side, 1)
        left.addWidget(self.gone)
        left.addWidget(self.add)

        self.search = QLineEdit(placeholderText="Search worlds, instances, versions", clearButtonEnabled=True)
        self.search.textChanged.connect(lambda _: self.show_cards())
        self.search.returnPressed.connect(self.open)
        self.sort = QComboBox()
        self.sort.addItems(["Last played", "Name"])
        self.sort.setAccessibleName("Sort by")
        self.sort.currentIndexChanged.connect(lambda _: self.show_cards())
        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(self.search, 1)
        top.addWidget(style.label("Sort by", "soft"))
        top.addWidget(self.sort)
        self.cards = Cards()
        self.cards.itemActivated.connect(lambda _: self.open())
        self.cards.itemDoubleClicked.connect(lambda _: self.open())
        self.cards.currentItemChanged.connect(lambda *_: self.chosen())
        self.none = style.label("", "soft")
        self.none.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.none.setWordWrap(True)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.cards)
        self.pages.addWidget(self.none)
        self.where = style.Clipped("")
        self.where.setProperty("soft", True)
        cancel, self.go = QPushButton("Cancel"), QPushButton("Open world")
        self.go.setObjectName("go")
        cancel.clicked.connect(self.reject)
        self.go.clicked.connect(self.open)
        for b in (cancel, self.go, self.add, self.gone):
            b.setAutoDefault(False)
        foot = QHBoxLayout()
        foot.setSpacing(8)
        foot.addWidget(self.where, 1)
        foot.addWidget(cancel)
        foot.addWidget(self.go)
        right = QVBoxLayout()
        right.setSpacing(10)
        right.addLayout(top)
        right.addWidget(self.pages, 1)
        right.addLayout(foot)
        page = QHBoxLayout(self)
        page.setContentsMargins(14, 14, 14, 14)
        page.setSpacing(16)
        page.addLayout(left)
        page.addLayout(right, 1)

        self.timer = QTimer(self, interval=0)
        self.timer.timeout.connect(self.read_next)
        self.refresh()

    # -- data -------------------------------------------------------------------------------------

    def refresh(self):
        """Look for worlds again."""
        old = self.side.currentItem().data(DATA)[:2] if self.side.currentItem() else ("all", "")
        known = {e.path: e for e in self.entries}
        self.entries = []
        groups = detect.groups()
        for g in groups:
            for path in g.worlds:
                played = 0 if g.instance.launcher == testworlds.LAUNCHER else detect.played(path)
                e = Entry(path, g, played, os.path.basename(path))
                if path in known:
                    e.name, e.version, e.icon = known[path].name, known[path].version, known[path].icon
                self.entries.append(e)
        self.todo = list(self.entries)
        self.side.blockSignals(True)
        self.side.clear()
        self.add_side("All worlds", "all", "", len(self.entries))
        launcher = None
        for g in groups:
            i = g.instance
            if i.launcher != launcher:
                launcher = i.launcher
                self.add_side(nice(launcher), "launcher", launcher,
                              sum(len(o.worlds) for o in groups if o.instance.launcher == launcher))
            if i.name:
                self.add_side(i.name, "instance", i.folder, len(g.worlds))
        rows = [self.side.item(n).data(DATA)[:2] for n in range(self.side.count())]
        self.side.setCurrentRow(rows.index(old) if old in rows else 0)
        self.side.blockSignals(False)
        self.show_cards()
        self.timer.start()

    def add_side(self, text, kind, key, count):
        item = QListWidgetItem(text)
        item.setData(DATA, (kind, key, count))
        item.setToolTip(text)
        self.side.addItem(item)

    def newest(self):
        return max(self.entries, key=lambda e: e.played).path if self.entries else None

    def loader(self, path):
        return next((e.group.instance.loader for e in self.entries if e.path == path), "")

    def read_next(self):
        """Names, versions and pictures come one by one, so that many worlds don't hold up the window."""
        if not self.todo:
            self.timer.stop()
            if self.sort.currentIndex() == 1 or self.search.text():
                self.show_cards()           # the real names are known now
            return
        e = self.todo.pop(0)
        px = QPixmap(os.path.join(e.path, "icon.png"))
        e.icon = None if px.isNull() else px
        try:
            info = probe(e.path)
            e.name, e.version, e.played = info.name, info.version, info.last_played or e.played
        except (WorldError, OSError):
            e.problem = "Cannot be opened"
        self.cards.viewport().update()

    def show_cards(self):
        kind, key, _ = self.side.currentItem().data(DATA) if self.side.currentItem() else ("all", "", 0)
        keep = self.cards.currentItem().data(DATA).path if self.cards.currentItem() else self.current
        found = [e for e in self.entries if e.matches(self.search.text()) and (
            kind == "all" or kind == "launcher" and e.group.instance.launcher == key or e.group.instance.folder == key)]
        found.sort(key=(lambda e: e.name.lower()) if self.sort.currentIndex() else (lambda e: -e.played))
        self.cards.clear()
        for e in found:
            item = QListWidgetItem()
            item.setData(DATA, e)
            item.setData(Qt.ItemDataRole.AccessibleTextRole, e.name)
            item.setToolTip(words(e.name, e.group.instance.name))
            self.cards.addItem(item)
        rows = [e.path for e in found]
        self.cards.setCurrentRow(rows.index(keep) if keep in rows else 0)
        self.none.setText("No worlds match this search." if self.entries else
                          "No worlds found. Use “Add folder…” to choose a place with worlds.")
        self.pages.setCurrentIndex(0 if found else 1)
        self.gone.setVisible(bool(kind == "instance" and self.added(key)))
        self.chosen()

    def added(self, folder):
        return next((e.group.added for e in self.entries if e.group.instance.folder == folder), "")

    def chosen(self):
        item = self.cards.currentItem()
        self.go.setEnabled(bool(item))
        self.where.setText(item.data(DATA).path if item else "")
        self.where.setToolTip(self.where.text())

    # -- acting -------------------------------------------------------------------------------------

    def show_for(self, path):
        self.current = path
        self.search.clear()
        self.refresh()
        self.side.setCurrentRow(0)
        rows = [self.cards.item(n).data(DATA).path for n in range(self.cards.count())]
        if path in rows:
            self.cards.setCurrentRow(rows.index(path))
        self.show()
        self.raise_()
        self.cards.setFocus()

    def open(self):
        item = self.cards.currentItem()
        if item and self.isVisible():
            self.hide()
            self.picked.emit(item.data(DATA).path)

    def browse(self):
        path = QFileDialog.getExistingDirectory(self, "Choose an instance, a saves folder or a world")
        if path:
            self.take(path)

    def take(self, path):
        """Add a folder and show what is in it."""
        try:
            found = detect.add_folder(path)
            text = "No worlds found in this folder."
        except OSError as e:
            found, text = [], f"This folder could not be remembered: {e.strerror}"
        if not found:
            self.where.setText(text)
            return
        self.search.clear()
        self.refresh()
        newest = max(found, key=lambda g: g.played)
        for n in range(self.side.count()):
            if self.side.item(n).data(DATA)[:2] == ("instance", newest.instance.folder):
                self.side.setCurrentRow(n)

    def forget(self):
        detect.forget_folder(self.added(self.side.currentItem().data(DATA)[1]))
        self.refresh()
