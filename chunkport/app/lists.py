"""Lists with a picture, two lines of text and, if wanted, a switch at the end of each row."""
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate

import style

ABOUT, PICTURE, DATA = (Qt.ItemDataRole.UserRole + i for i in range(3))
ROW = 56


def draw_icon(p, rect, icon, name, round_by=6):
    """A picture, or the first letter of the name."""
    p.save()
    shape = QPainterPath()
    shape.addRoundedRect(rect, round_by, round_by)
    p.setClipPath(shape)
    if icon is not None and not icon.isNull():
        # Pixel art stays crisp when it gets larger.
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, icon.width() > rect.width())
        side = min(icon.width(), icon.height())
        p.drawPixmap(rect, icon, QRectF((icon.width() - side) / 2, (icon.height() - side) / 2, side, side))
    else:
        p.fillRect(rect, QColor("#3b484f"))
        p.setPen(QColor(style.TEXT))
        p.setFont(style.font(int(rect.height() * 0.45), True))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, name.strip()[:1].upper())
    p.restore()


def line(p, rect, text, size, bold=False, ink=style.TEXT):
    p.setFont(style.font(size, bold))
    p.setPen(QColor(ink))
    p.drawText(rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
               p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(rect.width())))


def back(p, rect, option, chosen):
    """Background of a row or card, and its frame while it has the keyboard."""
    hover = option.state & QStyle.StateFlag.State_MouseOver
    p.setPen(QPen(QColor(style.ACCENT), 1.5) if chosen else Qt.PenStyle.NoPen)
    p.setBrush(QColor(style.RAISED if chosen or hover else style.PANEL))
    p.drawRoundedRect(QRectF(rect).adjusted(2, 2, -2, -2), 8, 8)


class RowPainter(QStyledItemDelegate):
    def __init__(self, view, handle):
        super().__init__(view)
        self.view, self.handle = view, handle

    def sizeHint(self, option, index):
        return QSize(100, ROW)

    def paint(self, p, option, index):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect)
        on = index.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked.value or \
            index.data(Qt.ItemDataRole.CheckStateRole) == Qt.CheckState.Checked
        back(p, r, option, option.state & QStyle.StateFlag.State_Selected and self.view.hasFocus())
        left = r.left() + 10
        if self.handle:                 # six dots: this row can be dragged
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(style.SOFT))
            for x in (0, 5):
                for y in (-5, 0, 5):
                    p.drawEllipse(QPointF(left + 4 + x, r.center().y() + y), 1.3, 1.3)
            left += 20
        name = index.data(Qt.ItemDataRole.DisplayRole) or ""
        p.setOpacity(1 if on else 0.5)
        draw_icon(p, QRectF(left, r.center().y() - 19, 38, 38), index.data(PICTURE), name)
        about = index.data(ABOUT) or ""
        words = QRectF(left + 50, r.top() + 8, r.right() - left - 50 - 62, 20)
        line(p, words if about else words.translated(0, 10), name, 13, True)
        line(p, words.translated(0, 20), about, 12, ink=style.SOFT)
        p.setOpacity(1)
        style.draw_switch(p, r.right() - 46, r.center().y() - 9, on)
        p.restore()

    def editorEvent(self, event, model, option, index):
        if event.type() == QEvent.Type.MouseButtonRelease and event.position().x() > option.rect.right() - 58:
            self.view.flip(self.view.itemFromIndex(index))
            return True
        return False


class SwitchList(QListWidget):
    """Rows that can be switched on and off, and dragged if `order` is set."""

    def __init__(self, order=False):
        super().__init__()
        self.setItemDelegate(RowPainter(self, order))
        self.setMouseTracking(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setProperty("plain", True)
        if order:
            self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)

    def add(self, name, about, picture, on, data, tip=""):
        item = QListWidgetItem(name)
        item.setData(ABOUT, about)
        px = QPixmap()
        if picture:
            px.loadFromData(picture)
        item.setData(PICTURE, None if px.isNull() else px)
        item.setData(DATA, data)
        item.setToolTip(tip)
        item.setFlags((item.flags() | Qt.ItemFlag.ItemIsUserCheckable) & ~Qt.ItemFlag.ItemIsDropEnabled)
        item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        self.addItem(item)
        return item

    def items(self):
        return [self.item(i) for i in range(self.count())]

    @staticmethod
    def on(item):
        return item.checkState() == Qt.CheckState.Checked

    def flip(self, item):
        item.setCheckState(Qt.CheckState.Unchecked if self.on(item) else Qt.CheckState.Checked)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return) and self.currentItem():
            self.flip(self.currentItem())
        else:
            super().keyPressEvent(event)
