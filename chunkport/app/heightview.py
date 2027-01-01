"""A cut through the export area from the side, with a line for the highest and the lowest layer."""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

import style
from core.worldmap import NOTHING

LEFT = 38               # room for the Y numbers


class HeightView(QWidget):
    def __init__(self, area):
        super().__init__()
        self.area = area
        area.changed.connect(self.update)
        self.setMouseTracking(True)
        self.setMinimumSize(150, 160)
        self.setToolTip("Drag the two lines to choose the highest and the lowest layer")
        self.low, self.high = -64, 319
        self.profile = self.image = None
        self.drag = self.over = None

    def set_profile(self, profile):
        self.profile = profile
        if profile is None:
            self.image = None
        else:
            self.low, self.high = profile.low, profile.high
            h, w = profile.image.shape[:2]
            self.image = QImage(profile.image.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
        self.update()

    def plot(self):
        return QRectF(LEFT, 12, self.width() - LEFT - 1, self.height() - 24)

    def to_y(self, layer):
        """Screen position of the lower side of a layer."""
        r = self.plot()
        y = r.bottom() - (layer - self.low) / (self.high - self.low + 1) * r.height()
        return min(max(y, r.top()), r.bottom())

    def lines(self):
        return {"high": self.to_y(self.area.high + 1), "low": self.to_y(self.area.low)}

    def nearest(self, y):
        lines = self.lines()
        name = min(lines, key=lambda k: abs(lines[k] - y))
        if abs(lines["high"] - lines["low"]) < 4:
            name = "high" if y < lines["high"] else "low"
        return name if abs(lines[name] - y) < 12 else None

    def mousePressEvent(self, event):
        self.drag = self.nearest(event.position().y())

    def mouseMoveEvent(self, event):
        y = event.position().y()
        if self.drag:
            r = self.plot()
            layer = round((r.bottom() - y) / r.height() * (self.high - self.low + 1)) + self.low
            layer = max(self.low, min(self.high + 1, layer))
            self.area.set(**{self.drag: layer - 1 if self.drag == "high" else min(layer, self.high)})
        else:
            self.over = self.nearest(y)
            self.setCursor(Qt.CursorShape.SizeVerCursor if self.over else Qt.CursorShape.ArrowCursor)
        self.update()

    def mouseReleaseEvent(self, _):
        self.drag = None
        self.update()

    def leaveEvent(self, _):
        self.over = None
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        r = self.plot()
        p.fillRect(r, QColor(style.VOID))
        if self.image:
            top = self.profile.skyline
            n = len(top)
            points = [QPointF(r.left(), r.bottom())]        # hills in front of or behind the cut
            for i, h in enumerate(top.tolist()):
                y = self.to_y(h + 1) if h != NOTHING else r.bottom()
                points += [QPointF(r.left() + i * r.width() / n, y), QPointF(r.left() + (i + 1) * r.width() / n, y)]
            points.append(QPointF(r.right(), r.bottom()))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#2c363b"))
            p.drawPolygon(QPolygonF(points))
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawImage(r, self.image)
        lines = self.lines()
        p.fillRect(QRectF(r.left(), r.top(), r.width(), lines["high"] - r.top()), QColor(18, 22, 25, 165))
        p.fillRect(QRectF(r.left(), lines["low"], r.width(), r.bottom() - lines["low"]), QColor(18, 22, 25, 165))
        p.setFont(style.font(11))
        for layer in range(-(-self.low // 64) * 64, self.high + 2, 64):
            y = self.to_y(layer)
            p.setPen(QColor(255, 255, 255, 26))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(QColor(style.SOFT))
            p.drawText(QRectF(0, y - 8, LEFT - 7, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(layer))
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(QRectF(r.left(), lines["high"], 3, lines["low"] - lines["high"]), QColor(style.ACCENT))
        for name, y in lines.items():
            active = name in (self.drag, self.over)
            p.setPen(QPen(QColor(0, 0, 0, 130), 4))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.setPen(QPen(QColor(style.TEXT if active else style.ACCENT), 2))
            p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            text = f"Top {self.area.high}" if name == "high" else f"Bottom {self.area.low}"
            # The labels sit on the kept side, unless they would run into each other.
            down = (name == "high") == (lines["low"] - lines["high"] > 52)
            style.tag(p, QPointF(r.right() - 6, y + 5 if down else y - 27), text, style.TEXT if active else style.ACCENT,
                      align="right", inside=QRectF(self.rect()))
