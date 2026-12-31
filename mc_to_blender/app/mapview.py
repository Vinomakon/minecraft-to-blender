"""The world from above. North is up."""
import math
import time

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QWidget

import style
from core.worldmap import TILE, look_up

FAR = 1 / 8             # pixels per block below which one pixel per chunk will do
GRIP = 9                # pixels around an edge that still catch it
CURSORS = {"l": Qt.CursorShape.SizeHorCursor, "r": Qt.CursorShape.SizeHorCursor,
           "t": Qt.CursorShape.SizeVerCursor, "b": Qt.CursorShape.SizeVerCursor,
           "tl": Qt.CursorShape.SizeFDiagCursor, "br": Qt.CursorShape.SizeFDiagCursor,
           "tr": Qt.CursorShape.SizeBDiagCursor, "bl": Qt.CursorShape.SizeBDiagCursor,
           "move": Qt.CursorShape.SizeAllCursor}


class MapView(QWidget):
    looked = Signal(object)         # x0, z0, x1, z1, far away?

    def __init__(self, area):
        super().__init__()
        self.area = area
        area.changed.connect(self.update)
        self.setMouseTracking(True)
        self.setMinimumSize(300, 220)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.map = None
        self.message = ""
        self.marks = []             # (x, z, text, main?)
        self.center = QPointF(0, 0)
        self.scale = 2.0            # screen points per block
        self.pointer = None
        self.drag = None            # (kind, where it began in blocks, area then)
        self.pictures = {}          # (region, level) -> QPixmap
        self.stale = set()
        self.framed = False
        hatch = QPixmap(12, 12)
        hatch.fill(QColor(style.VOID))
        p = QPainter(hatch)
        p.setPen(QPen(QColor("#20272b"), 1))
        for shift in (-12, 0, 12):
            p.drawLine(shift, 12, shift + 12, 0)
        p.end()
        self.hatch = QBrush(hatch)

        self.new = style.IconButton("draw", "Draw a new area (or hold Shift and drag)", self, "New area")
        self.new.setCheckable(True)
        self.new.toggled.connect(lambda _: self.point())
        self.buttons = [style.IconButton(*b, self) for b in (
            ("plus", "Zoom in"), ("minus", "Zoom out"), ("area", "Show the export area"), ("world", "Show the whole world"))]
        for b, act in zip(self.buttons, (lambda: self.zoom(1.6), lambda: self.zoom(1 / 1.6), self.show_area, self.show_world)):
            b.clicked.connect(act)

    # -- data ------------------------------------------------------------------------------

    def open(self, world_map, marks):
        self.map, self.marks = world_map, marks
        self.pictures.clear()
        self.stale.clear()
        self.update()

    def close_map(self, message=""):
        self.map, self.marks, self.message, self.framed = None, [], message, False
        self.pictures.clear()
        self.update()

    def painted(self, regions):
        self.stale |= {(key, level) for key in regions for level in range(-1, 5)}
        self.update()

    def picture(self, key, level):
        """The region at half size `level` times. Level -1 has one pixel per chunk."""
        if level < 0:
            region = self.map.regions.get(key)
            px = region.image if region else None
        else:
            tile = self.map.tiles.get(key)
            px = tile.image if tile else None
        if px is None:
            return None
        if level > 0:
            n = 1 << level
            px = px.reshape(TILE // n, n, TILE // n, n, 4).astype(np.float32).transpose(0, 2, 1, 3, 4).reshape(-1, n * n, 4)
            cover = px[:, :, 3].sum(axis=1)
            rgb = (px[:, :, :3] * px[:, :, 3:]).sum(axis=1) / np.maximum(cover, 1)[:, None]
            px = np.concatenate([rgb, cover[:, None] / (n * n)], axis=1).astype(np.uint8).reshape(TILE // n, TILE // n, 4)
        px = np.ascontiguousarray(px)
        h, w = px.shape[:2]
        return QPixmap.fromImage(QImage(px.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy())

    # -- where things are --------------------------------------------------------------------

    def to_screen(self, x, z):
        return QPointF((x - self.center.x()) * self.scale + self.width() / 2,
                       (z - self.center.y()) * self.scale + self.height() / 2)

    def to_world(self, point):
        return QPointF((point.x() - self.width() / 2) / self.scale + self.center.x(),
                       (point.y() - self.height() / 2) / self.scale + self.center.y())

    def area_rect(self):
        a = self.area
        return QRectF(self.to_screen(a.x, a.z), self.to_screen(a.x + a.width, a.z + a.length))

    def moved(self):
        a, b = self.to_world(QPointF(0, 0)), self.to_world(QPointF(self.width(), self.height()))
        self.looked.emit((math.floor(a.x()), math.floor(a.y()), math.ceil(b.x()), math.ceil(b.y()),
                          self.scale * self.devicePixelRatioF() < FAR))
        self.update()

    def zoom(self, factor, at=None):
        at = at if at is not None else QPointF(self.width() / 2, self.height() / 2)
        before = self.to_world(at)
        self.scale = min(32.0, max(0.004, self.scale * factor))
        self.center += before - self.to_world(at)
        self.framed = True
        self.moved()

    def show_box(self, x0, z0, x1, z1, room):
        self.scale = min(12.0, max(0.004, min(self.width() / max(x1 - x0, 1), self.height() / max(z1 - z0, 1)) * room))
        self.center = QPointF((x0 + x1) / 2, (z0 + z1) / 2)
        self.moved()

    def show_area(self):
        a = self.area
        self.show_box(a.x, a.z, a.x + a.width, a.z + a.length, 0.62)

    def show_world(self):
        if self.map:
            self.framed = True
            self.show_box(*self.map.extent(), 0.94)

    def resizeEvent(self, event):
        self.new.move(self.width() - self.new.width() - 12, 12)
        for i, b in enumerate(self.buttons):
            b.move(self.width() - 44, self.height() - 12 - 38 * (len(self.buttons) - i) + 6)
        if not self.framed:
            self.show_area()
        else:
            self.moved()

    # -- mouse ---------------------------------------------------------------------------------

    def grip(self, point):
        """What the pointer would take hold of."""
        r = self.area_rect()
        near = min(GRIP, r.width() / 4 + 3), min(GRIP, r.height() / 4 + 3)
        if not r.adjusted(-GRIP, -GRIP, GRIP, GRIP).contains(point):
            return ""
        vertical = "t" if abs(point.y() - r.top()) < near[1] else "b" if abs(point.y() - r.bottom()) < near[1] else ""
        side = "l" if abs(point.x() - r.left()) < near[0] else "r" if abs(point.x() - r.right()) < near[0] else ""
        return vertical + side or ("move" if r.contains(point) else "")

    def point(self, event=None):
        shift = event is not None and event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        if self.new.isChecked() or shift:
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            kind = self.grip(self.pointer) if self.pointer else ""
            self.setCursor(CURSORS.get(kind, Qt.CursorShape.OpenHandCursor))

    def mousePressEvent(self, event):
        at = event.position()
        if event.button() == Qt.MouseButton.LeftButton:
            new = self.new.isChecked() or event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            kind = "new" if new else self.grip(at) or "pan"
        else:
            kind = "pan"
        self.framed = True
        self.drag = kind, self.to_world(at), self.area.values(), at
        if kind == "pan":
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        self.pointer = at = event.position()
        if not self.drag:
            self.point(event)
            self.update()
            return
        kind, start, (x, z, w, l, _, _), pressed = self.drag
        now = self.to_world(at)
        if kind == "pan":
            self.center += start - now
            self.moved()
            return
        dx, dz = round(now.x() - start.x()), round(now.y() - start.y())
        if kind == "move":
            self.area.set(x=x + dx, z=z + dz)
        elif kind == "new":
            if (at - pressed).manhattanLength() > 4:
                x0, x1 = sorted((start.x(), now.x()))
                z0, z1 = sorted((start.y(), now.y()))
                x0, z0 = math.floor(x0), math.floor(z0)
                self.area.set(x=x0, z=z0, width=math.ceil(x1) - x0, length=math.ceil(z1) - z0)
        else:
            x1, z1 = x + w, z + l
            x = min(x + dx, x1 - 1) if "l" in kind else x
            z = min(z + dz, z1 - 1) if "t" in kind else z
            x1 = max(x1 + dx, x + 1) if "r" in kind else x1
            z1 = max(z1 + dz, z + 1) if "b" in kind else z1
            self.area.set(x=x, z=z, width=x1 - x, length=z1 - z)

    def mouseReleaseEvent(self, event):
        if self.drag and self.drag[0] == "new" and (event.position() - self.drag[3]).manhattanLength() > 4:
            self.new.setChecked(False)
        self.drag = None
        self.point(event)
        self.update()

    def leaveEvent(self, _):
        self.pointer = None
        self.update()

    def wheelEvent(self, event):
        steps = event.pixelDelta().y() / 160 if not event.pixelDelta().isNull() else event.angleDelta().y() / 240
        self.zoom(2 ** max(-1, min(1, steps)), event.position())

    def event(self, event):
        if event.type() == QEvent.Type.NativeGesture and event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
            self.zoom(max(0.5, 1 + event.value()), event.position())
            return True
        return super().event(event)

    def keyPressEvent(self, event):
        steps = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}
        if event.key() in steps:
            n = 16 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            dx, dz = steps[event.key()]
            self.area.set(x=self.area.x + dx * n, z=self.area.z + dz * n)
        elif event.key() == Qt.Key.Key_Escape:
            self.new.setChecked(False)
        else:
            super().keyPressEvent(event)

    # -- drawing -------------------------------------------------------------------------------

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), self.hatch)
        if not self.map:
            p.setPen(QColor(style.SOFT))
            p.setFont(style.font(14))
            p.drawText(self.rect().adjusted(40, 0, -40, 0), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                       self.message)
            return
        self.draw_world(p)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.draw_area(p)
        self.draw_marks(p)
        self.draw_legend(p)

    def draw_world(self, p):
        a, b = self.to_world(QPointF(0, 0)), self.to_world(QPointF(self.width(), self.height()))
        real = self.scale * self.devicePixelRatioF()
        level = -1 if real < FAR else max(0, min(4, int(math.log2(1 / real)))) if real < 1 else 0
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, real < 1 and level >= 0)
        until, waiting = time.monotonic() + 0.012, False
        for key in list(self.map.regions):
            x, z = key[0] * TILE, key[1] * TILE
            if x > b.x() or z > b.y() or x + TILE < a.x() or z + TILE < a.y():
                continue
            for use in ((-1,) if level < 0 else (-1, level)):
                if use == -1 and level >= 0 and key in self.map.tiles:
                    continue
                want = key, use
                if want not in self.pictures or want in self.stale:
                    if time.monotonic() < until:
                        self.stale.discard(want)
                        self.pictures[want] = self.picture(*want)
                    else:
                        waiting = True
                px = self.pictures.get(want)
                if px:
                    # Whole pixels, so that no seams show between regions.
                    r = QRectF(self.to_screen(x, z), self.to_screen(x + TILE, z + TILE))
                    dpr = self.devicePixelRatioF()
                    left, top, right, bottom = (round(v * dpr) / dpr for v in r.getCoords())
                    p.drawPixmap(QRectF(left, top, right - left, bottom - top), px, QRectF(px.rect()))
        if len(self.pictures) > 400:
            self.pictures = {k: v for k, v in self.pictures.items() if k[1] in (-1, level)}
        if waiting:
            self.update()
        if self.scale >= 3:         # chunk borders
            p.setPen(QPen(QColor(0, 0, 0, 46), 1))
            for v in range(math.floor(a.x() / 16) * 16, math.ceil(b.x()) + 1, 16):
                s = self.to_screen(v, 0).x()
                p.drawLine(QPointF(s, 0), QPointF(s, self.height()))
            for v in range(math.floor(a.y() / 16) * 16, math.ceil(b.y()) + 1, 16):
                s = self.to_screen(0, v).y()
                p.drawLine(QPointF(0, s), QPointF(self.width(), s))

    def draw_area(self, p):
        r, a = self.area_rect(), self.area
        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        inner = QPainterPath()
        inner.addRect(r)
        p.fillPath(outside.subtracted(inner), QColor(12, 15, 17, 118))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 120), 4))
        p.drawRect(r)
        p.setPen(QPen(QColor(style.ACCENT), 2))
        p.drawRect(r)
        if min(r.width(), r.height()) > 34:
            p.setBrush(QColor(style.ACCENT))
            p.setPen(QPen(QColor("#1c0f07"), 1))
            c = r.center()
            for x in (r.left(), c.x(), r.right()):
                for y in (r.top(), c.y(), r.bottom()):
                    if (x, y) != (c.x(), c.y()):
                        p.drawRoundedRect(QRectF(x - 4.5, y - 4.5, 9, 9), 2, 2)
        text = f"{a.width:,} × {a.length:,} blocks  ·  {chunks(a.width)} × {chunks(a.length)} chunks"
        if r.intersects(QRectF(self.rect())):
            style.tag(p, QPointF(r.center().x(), r.top() - 32), text, align="middle",
                      inside=QRectF(self.rect()).adjusted(10, 10, -10, -44))

    def draw_marks(self, p):
        for x, z, text, main in self.marks:
            at = self.to_screen(x + .5, z + .5)
            if not self.rect().contains(at.toPoint()):
                continue
            p.setPen(QPen(QColor(style.VOID), 2))
            p.setBrush(QColor("#ffffff" if main else "#c4d0d5"))
            if main:
                p.drawEllipse(at, 6, 6)
            else:
                p.drawPolygon([at + QPointF(0, -7), at + QPointF(7, 0), at + QPointF(0, 7), at + QPointF(-7, 0)])
            style.tag(p, at + QPointF(11 if main else -11, -10), text, "#e6ffffff" if main else "#d01d2327",
                      style.VOID if main else style.TEXT, 11, align="left" if main else "right")

    def draw_legend(self, p):
        # Scale bar: the longest round number that fits.
        size = next(n * 10 ** e for e in range(6, -1, -1) for n in (5, 2, 1) if n * 10 ** e * self.scale <= 150)
        wide, y = size * self.scale, self.height() - 16
        text = ""
        if self.pointer and not (self.drag and self.drag[0] == "pan"):
            at = self.to_world(self.pointer)
            x, z = math.floor(at.x()), math.floor(at.y())
            text = f"X {x:,}   Z {z:,}"
            found = look_up(self.map.tiles, self.map.world.registry.states, x, z)
            if found and found[1]:
                name = found[1].removeprefix("minecraft:").replace("_", " ")
                text += f"   Y {found[0]}   {name[:1].upper() + name[1:]}"
            elif found:
                text += "   No blocks"
        p.setFont(style.font(12))
        measure = p.fontMetrics().horizontalAdvance
        bar_text = f"{size:,} blocks" if size > 1 else "1 block"
        box = QRectF(10, y - 20, wide + measure(bar_text) + 30 + (measure(text) + 22 if text else 0), 28)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(29, 35, 39, 225))
        p.drawRoundedRect(box, 6, 6)
        p.setPen(QPen(QColor(style.TEXT), 2))
        x = 20.0
        p.drawLine(QPointF(x, y - 6), QPointF(x + wide, y - 6))
        for end in (x, x + wide):
            p.drawLine(QPointF(end, y - 10), QPointF(end, y - 2))
        p.drawText(QPointF(x + wide + 8, y - 2), bar_text)
        if text:
            p.setPen(QColor(style.TEXT))
            p.drawText(QPointF(x + wide + measure(bar_text) + 30, y - 2), text)
        # North
        p.setPen(QPen(QColor(style.TEXT), 1.5))
        p.setBrush(QColor(29, 35, 39, 225))
        p.drawEllipse(QPointF(28, 28), 15, 15)
        p.setFont(style.font(12, True))
        p.drawText(QRectF(13, 17, 30, 30), Qt.AlignmentFlag.AlignCenter, "N")
        p.setBrush(QColor(style.TEXT))
        p.drawPolygon([QPointF(28, 8), QPointF(24.5, 15), QPointF(31.5, 15)])


def chunks(blocks):
    return f"{blocks / 16:.1f}".removesuffix(".0")
