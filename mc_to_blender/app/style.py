"""Colours, fonts and small hand-drawn controls. The map brings the colour, so everything else stays calm."""
from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QLabel, QSizePolicy, QSpinBox

VOID = "#14181b"        # behind the map
PANEL = "#1d2327"
RAISED = "#293136"
LINE = "#343d43"
TEXT = "#e9edee"
SOFT = "#9eabb1"
ACCENT = "#ff7a3d"      # surveyor's tape: the one colour no landscape has
WARN = "#f3c567"

SHEET = f"""
* {{ color: {TEXT}; font-size: 13px; }}
QWidget#window {{ background: {PANEL}; }}
QLabel {{ background: transparent; }}
QLabel[soft="true"] {{ color: {SOFT}; }}
QLabel[small="true"] {{ font-size: 12px; }}
QLabel[head="true"] {{ font-size: 15px; font-weight: 600; }}
QLabel[warn="true"] {{ color: {WARN}; }}
QLabel[over="true"] {{ background: rgba(29, 35, 39, 225); border-radius: 6px; padding: 5px 10px; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {LINE}; padding: 4px; }}
QPushButton {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 6px; padding: 6px 12px; }}
QPushButton:hover {{ background: #333d43; }}
QPushButton:pressed {{ background: {LINE}; }}
QPushButton:focus {{ border-color: {ACCENT}; }}
QPushButton:disabled {{ color: #66737a; background: {PANEL}; }}
QPushButton:checked {{ background: {TEXT}; color: {VOID}; border-color: {TEXT}; }}
QPushButton#go {{ background: {ACCENT}; color: #1c0f07; border: 2px solid {ACCENT}; font-size: 14px; font-weight: 600;
                  padding: 9px 20px; border-radius: 8px; }}
QPushButton#go:hover {{ background: #ff8f5a; }}
QPushButton#go:focus {{ border-color: {TEXT}; }}
QPushButton#go:disabled {{ background: {RAISED}; color: #66737a; border-color: {RAISED}; }}
QPushButton[quiet="true"] {{ background: transparent; border: none; color: {ACCENT}; padding: 4px 6px; }}
QPushButton[quiet="true"]:hover {{ color: {TEXT}; }}
QSpinBox, QLineEdit {{ background: {VOID}; border: 1px solid {LINE}; border-radius: 6px; padding: 5px 7px;
                       selection-background-color: {ACCENT}; selection-color: #1c0f07; }}
QSpinBox:focus, QLineEdit:focus {{ border-color: {ACCENT}; }}
QSpinBox:disabled {{ color: #66737a; }}
QComboBox {{ background: {RAISED}; border: 1px solid {LINE}; border-radius: 6px; padding: 7px 10px; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox:focus {{ border-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ background: {RAISED}; border: 1px solid {LINE}; selection-background-color: {LINE}; }}
QListWidget, QPlainTextEdit {{ background: {VOID}; border: 1px solid {LINE}; border-radius: 6px; padding: 4px; }}
QListWidget[plain="true"] {{ background: transparent; border: none; padding: 0; outline: none; }}
QListWidget[nav="true"]::item {{ padding: 9px 10px; border-radius: 6px; border-left: 3px solid transparent; }}
QListWidget[nav="true"]::item:selected {{ background: {RAISED}; border-left: 3px solid {ACCENT}; color: {TEXT}; }}
QListWidget::item {{ padding: 5px 4px; border-radius: 4px; }}
QListWidget::item:selected {{ background: {RAISED}; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {LINE}; border-radius: 3px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; height: 0; }}
QProgressBar {{ background: {VOID}; border: none; border-radius: 4px; max-height: 8px; min-height: 8px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QSplitter::handle {{ background: {PANEL}; }}
QFrame#sheet {{ background: {PANEL}; border: 1px solid {LINE}; border-radius: 10px; }}
QFrame#sheet QLabel[head="true"] {{ padding-bottom: 2px; }}
"""


def font(px, bold=False, tabular=True):
    f = QFont()
    f.setPixelSize(px)
    f.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    if tabular and hasattr(QFont, "Tag"):       # figures of equal width, so that numbers don't dance
        f.setFeature(QFont.Tag("tnum"), 1)
    return f


def label(text="", *marks):
    out = QLabel(text)
    for m in marks:
        out.setProperty(m, True)
    return out


def tag(p, at, text, back=ACCENT, ink="#1c0f07", size=12, bold=True, align="left", inside=None):
    """A small filled label. Returns its rectangle."""
    p.save()
    p.setFont(font(size, bold))
    w, h = p.fontMetrics().horizontalAdvance(text) + 14, size + 10
    x = at.x() - {"left": 0, "middle": w / 2, "right": w}[align]
    box = QRectF(x, at.y(), w, h)
    if inside is not None:
        box.moveLeft(min(max(box.left(), inside.left()), max(inside.left(), inside.right() - w)))
        box.moveTop(min(max(box.top(), inside.top()), max(inside.top(), inside.bottom() - h)))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(back))
    p.drawRoundedRect(box, 5, 5)
    p.setPen(QColor(ink))
    p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
    p.restore()
    return box


class Clipped(QLabel):
    """One line that ends in dots when there is no room for all of it."""

    def __init__(self, text):
        super().__init__(text)
        self.setToolTip(text)
        self.setMinimumWidth(40)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)

    def paintEvent(self, _):
        p = QPainter(self)
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, text)


class NumberBox(QSpinBox):
    """A plain number: type it, use the arrow keys or the wheel."""

    def __init__(self, low, high, width=74):
        super().__init__()
        self.setRange(low, high)
        self.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.setKeyboardTracking(False)
        self.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.setFixedWidth(width)

    def wheelEvent(self, event):
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


def draw_switch(p, x, y, on, focus=False):
    p.setPen(QPen(QColor(ACCENT if focus or on else SOFT), 1.2))
    p.setBrush(QColor(ACCENT if on else VOID))
    p.drawRoundedRect(QRectF(x, y, 32, 18), 9, 9)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#1c0f07" if on else SOFT))
    p.drawEllipse(QPointF(x + (23 if on else 9), y + 9), 5.5, 5.5)


class Switch(QAbstractButton):
    def __init__(self, text, on=True):
        super().__init__()
        self.setText(text)
        self.setCheckable(True)
        self.setChecked(on)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(self.fontMetrics().horizontalAdvance(self.text()) + 50, 28)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        draw_switch(p, 1, 5, self.isChecked(), self.hasFocus())
        p.setPen(QColor(TEXT))
        p.drawText(self.rect().adjusted(42, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())


class IconButton(QAbstractButton):
    """A square button with a drawn sign. It floats on top of a view, or sits in a bar."""

    def __init__(self, sign, tip, parent=None, text=""):
        super().__init__(parent)
        self.sign = sign
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setText(text)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(font(13))
        self.setFixedSize(self.sizeHint())

    def sizeHint(self):
        wide = self.fontMetrics().horizontalAdvance(self.text()) + 10 if self.text() else 0
        return QSize(32 + wide, 32)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        on = self.isChecked()
        back = ACCENT if on else "#38434a" if self.underMouse() else RAISED
        p.setPen(QPen(QColor(ACCENT if self.hasFocus() else LINE), 1))
        p.setBrush(QColor(back))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5), 7, 7)
        ink = QColor("#1c0f07" if on else TEXT)
        p.setPen(QPen(ink, 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for line in SIGNS[self.sign]:
            path = QPainterPath(QPointF(*line[0]))
            for point in line[1:]:
                path.lineTo(QPointF(*point))
            p.drawPath(path)
        if self.text():
            p.drawText(self.rect().adjusted(32, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.text())


SIGNS = {       # strokes on a 32 x 32 field
    "plus": [[(10, 16), (22, 16)], [(16, 10), (16, 22)]],
    "minus": [[(10, 16), (22, 16)]],
    "close": [[(11, 11), (21, 21)], [(21, 11), (11, 21)]],
    "area": [[(11, 11), (21, 11), (21, 21), (11, 21), (11, 11)], [(16, 14), (16, 18)], [(14, 16), (18, 16)]],
    "world": [[(9, 13), (9, 9), (13, 9)], [(19, 9), (23, 9), (23, 13)], [(23, 19), (23, 23), (19, 23)],
              [(13, 23), (9, 23), (9, 19)]],
    "draw": [[(9, 12), (9, 9), (12, 9)], [(15, 9), (17, 9)], [(20, 9), (23, 9), (23, 12)], [(9, 15), (9, 17)],
             [(9, 20), (9, 23), (12, 23)], [(20, 17), (20, 23)], [(17, 20), (23, 20)]],
    "reset": [[(22, 12), (19, 9.5), (15, 9), (11, 11), (9, 15), (10, 20), (14, 23), (18, 23), (22, 20)],
              [(22.5, 8), (22.5, 12.5), (18, 12.5)]],
    "sliders": [[(9, 11), (23, 11)], [(13, 9), (13, 13)], [(9, 16), (23, 16)], [(19, 14), (19, 18)],
                [(9, 21), (23, 21)], [(12, 19), (12, 23)]],
}
