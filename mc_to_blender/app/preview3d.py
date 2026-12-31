"""A 3D view of what gets exported. If the computer has no usable OpenGL, a note takes its place."""
import math
import os

import numpy as np
from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QMatrix4x4, QOffscreenSurface, QOpenGLContext, QPainter, QSurfaceFormat, QVector3D
from PySide6.QtWidgets import QSizePolicy, QWidget

import style
from core.preview import LAYER, VERTEX

GL_BLEND, GL_DEPTH_TEST, GL_COLOR, GL_DEPTH = 0x0BE2, 0x0B71, 0x4000, 0x0100
GL_TRIANGLES, GL_UINT, GL_UBYTE, GL_FLOAT = 0x0004, 0x1405, 0x1401, 0x1406
GL_ARRAY, GL_RGBA, GL_RGBA8 = 0x8C1A, 0x1908, 0x8058

AWAY = 3.1              # distance of the eye, in sizes of the area

VERTEX_CODE = """#version 330 core
layout(location = 0) in vec3 pos; layout(location = 1) in vec2 uv;
layout(location = 2) in float layer; layout(location = 3) in vec4 colour;
uniform mat4 view; out vec3 at; out vec4 tint;
void main() { at = vec3(uv, layer); tint = colour; gl_Position = view * vec4(pos, 1.0); }"""
FRAGMENT_CODE = """#version 330 core
in vec3 at; in vec4 tint; out vec4 result; uniform sampler2DArray looks; uniform bool clear;
void main() {
    vec4 c = texture(looks, at) * tint;
    if (c.a < (clear ? 0.02 : 0.4)) discard;
    result = vec4(c.rgb, clear ? c.a : 1.0);
}"""


def surface_format():
    f = QSurfaceFormat()
    f.setVersion(3, 3)
    f.setProfile(QSurfaceFormat.OpenGLContextProfile.CoreProfile)
    f.setDepthBufferSize(24)
    f.setSamples(4)
    return f


def usable():
    if os.environ.get("MCB_NO_3D"):
        return False
    try:
        import PySide6.QtOpenGL, PySide6.QtOpenGLWidgets     # noqa: F401, E401
        surface = QOffscreenSurface()
        surface.setFormat(surface_format())
        surface.create()
        context = QOpenGLContext()
        context.setFormat(surface_format())
        ok = context.create() and context.makeCurrent(surface)
        if ok:
            ok = context.format().version() >= (3, 3) and not context.isOpenGLES()
            context.doneCurrent()
        return ok
    except Exception:
        return False


def create(area):
    if usable():
        return _view_class()(area)
    return NoPreview()


class NoPreview(QWidget):
    """Same doors as the real view, but nothing behind them."""
    exact = Signal(bool)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(260, 220)
        self.works = False

    def __getattr__(self, name):
        if name in ("clear", "plan", "add", "add_layers", "set_ground", "frame", "note", "reset", "free"):
            return lambda *_: None
        raise AttributeError(name)

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(style.VOID))
        p.setPen(QColor(style.SOFT))
        p.drawText(self.rect().adjusted(30, 0, -30, 0), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
                   "The 3D preview needs OpenGL 3.3, which this computer does not offer. Everything else works.")


def _view_class():
    from PySide6.QtOpenGL import (QOpenGLBuffer, QOpenGLShader, QOpenGLShaderProgram, QOpenGLTexture,
                                  QOpenGLVertexArrayObject)
    from PySide6.QtOpenGLWidgets import QOpenGLWidget
    from shiboken6 import VoidPtr

    class Preview3D(QOpenGLWidget):
        def __init__(self, area):
            super().__init__()
            self.setFormat(surface_format())
            self.setMinimumSize(260, 220)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            self.area, self.works, self.error = area, True, ""
            self.origin = 0, 0, 0
            self.waiting = {}           # place -> (key, Piece) not yet on the graphics card
            self.pieces = {}            # place -> (key, buffer, faces, solid faces)
            self.gone = []
            self.layers, self.uploaded, self.texture, self.room = [], 0, 0, 0
            self.is_ground = False
            self.text = ""
            self.middle, self.reach = (0, 64, 0), 100.0
            self.drag = None
            self.turn, self.tilt, self.near, self.shift = 0.0, 0.0, 1.0, QVector3D()
            self.reset_button = style.IconButton("reset", "Reset the 3D view", self)
            self.reset_button.clicked.connect(self.reset)
            self.words = style.label("", "small", "over")
            self.words.setParent(self)
            self.words.setWordWrap(True)
            self.words.hide()
            self.reset()

        # -- content -------------------------------------------------------------------------

        def clear(self, origin=None):
            """Forget everything, also the textures: another world comes next."""
            if origin is not None:
                self.origin = origin
            self.drop_all()
            self.layers, self.uploaded = [], 0
            self.is_ground = False
            self.update()

        def drop_all(self):
            self.gone += [p[1] for p in self.pieces.values()]
            self.pieces, self.waiting = {}, {}

        def plan(self, keys):
            """Old pieces stay until their new version arrives. Those outside the box go at once."""
            if self.is_ground:
                self.drop_all()
                self.is_ground = False
            places = {k[:2] for k in keys}
            for place in [p for p in self.pieces if p not in places]:
                self.gone.append(self.pieces.pop(place)[1])
            self.waiting = {p: w for p, w in self.waiting.items() if p in places}
            self.update()

        def add(self, key, piece):
            self.waiting[key[:2]] = key, piece
            self.update()

        def add_layers(self, layers):
            self.layers += list(layers)
            self.update()

        def set_ground(self, piece):
            if not self.is_ground:
                self.drop_all()
                self.is_ground = True
            if not self.layers:
                self.layers = [np.full((LAYER, LAYER, 4), 255, np.uint8)]
            self.waiting["ground"] = ("ground",), piece
            self.update()

        def faces(self):
            """Faces on show, counting the ones about to be."""
            return sum(p.faces for _, p in self.waiting.values()) + sum(
                p[2] for place, p in self.pieces.items() if place not in self.waiting)

        def note(self, text):
            self.text = text
            self.words.setText(self.error or text)
            self.words.setVisible(bool(self.error or text))
            self.arrange()

        def arrange(self):
            room = self.width() - 20
            wide = min(room, self.words.fontMetrics().horizontalAdvance(self.words.text()) + 24)
            tall = self.words.heightForWidth(wide)
            self.words.setGeometry(10, self.height() - tall - 10, wide, tall)
            self.reset_button.move(self.width() - 44, 12)

        def frame(self, low, high):
            """Look at the area. `low` and `high`: where its blocks begin and end."""
            a = self.area
            self.middle = a.x + a.width / 2, (low + high) / 2, a.z + a.length / 2
            self.reach = max(4.0, math.sqrt(a.width ** 2 + a.length ** 2 + (high - low) ** 2) / 2)
            self.update()

        def reset(self):
            self.turn, self.tilt, self.near, self.shift = -28.0, 38.0, 1.0, QVector3D()
            self.update()

        # -- camera ---------------------------------------------------------------------------

        def axes(self):
            """(towards the eye, right, up)"""
            t, k = math.radians(self.turn), math.radians(self.tilt)
            back = QVector3D(math.sin(t) * math.cos(k), math.sin(k), math.cos(t) * math.cos(k))
            right = QVector3D(math.cos(t), 0, -math.sin(t))
            return back, right, QVector3D.crossProduct(back, right)

        def matrix(self):
            back, _, up = self.axes()
            far = self.reach * AWAY * self.near
            aim = QVector3D(*(m - o for m, o in zip(self.middle, self.origin))) + self.shift * self.reach
            m = QMatrix4x4()
            wide = self.width() / max(1, self.height())
            angle = 38.0 if wide >= 1 else math.degrees(2 * math.atan(math.tan(math.radians(19)) / wide))
            m.perspective(min(angle, 100), wide, max(0.1, far * 0.02, far - self.reach * 3), far + self.reach * 4)
            m.lookAt(aim + back * far, aim, up)
            return m

        def mousePressEvent(self, event):
            pan = event.button() != Qt.MouseButton.LeftButton or event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            self.drag = event.position(), bool(pan)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

        def mouseMoveEvent(self, event):
            if not self.drag:
                return
            d = event.position() - self.drag[0]
            self.drag = event.position(), self.drag[1]
            if self.drag[1]:
                _, right, up = self.axes()
                step = 2 * AWAY * self.near * math.tan(math.radians(19)) / max(1, self.height())
                self.shift += (up * d.y() - right * d.x()) * step
            else:
                self.turn -= d.x() * 0.4
                self.tilt = max(-89.0, min(89.0, self.tilt + d.y() * 0.4))
            self.update()

        def mouseReleaseEvent(self, _):
            self.drag = None
            self.unsetCursor()

        def mouseDoubleClickEvent(self, _):
            self.reset()

        def zoom(self, steps):
            self.near = max(0.03, min(4.0, self.near * 2 ** -steps))
            self.update()

        def wheelEvent(self, event):
            exact = event.pixelDelta()
            self.zoom(max(-1, min(1, exact.y() / 160 if not exact.isNull() else event.angleDelta().y() / 240)))

        def event(self, event):
            if event.type() == QEvent.Type.NativeGesture and event.gestureType() == Qt.NativeGestureType.ZoomNativeGesture:
                self.zoom(event.value() * 1.4)
                return True
            return super().event(event)

        def resizeEvent(self, event):
            super().resizeEvent(event)
            self.arrange()

        # -- drawing --------------------------------------------------------------------------

        def initializeGL(self):
            self.pieces, self.gone, self.uploaded, self.texture, self.room = {}, [], 0, 0, 0
            self.gl = self.context().extraFunctions()
            self.program = QOpenGLShaderProgram(self)
            ok = (self.program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, VERTEX_CODE)
                  and self.program.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, FRAGMENT_CODE)
                  and self.program.link())
            if not ok:
                self.works, self.error = False, "The 3D preview could not start on this computer. Everything else works."
                QTimer.singleShot(0, lambda: self.note(""))
                return
            self.array = QOpenGLVertexArrayObject(self)
            self.array.create()
            self.index = QOpenGLBuffer(QOpenGLBuffer.Type.IndexBuffer)
            self.index.create()
            self.index_faces = 0

        def free(self):
            """Give the graphics memory back, before the window goes."""
            if self.context() and self.works:
                self.makeCurrent()
                self.drop_all()
                for buffer in self.gone:
                    buffer.destroy()
                self.gone = []
                if self.texture:
                    self.holder.destroy()
                    self.texture = self.uploaded = self.room = 0
                self.doneCurrent()

        def upload(self):
            gl = self.gl
            for buffer in self.gone:
                buffer.destroy()
            self.gone = []
            if self.uploaded < len(self.layers) or self.layers and not self.texture:
                if self.texture:
                    gl.glBindTexture(GL_ARRAY, self.texture)
                else:
                    self.holder = QOpenGLTexture(QOpenGLTexture.Target.Target2DArray)
                    self.holder.create()
                    self.texture = self.holder.textureId()
                    gl.glBindTexture(GL_ARRAY, self.texture)
                    gl.glTexParameteri(GL_ARRAY, 0x2801, 0x2702)        # smaller: nearest, between two sizes
                    gl.glTexParameteri(GL_ARRAY, 0x2800, 0x2600)        # larger: nearest
                    gl.glTexParameteri(GL_ARRAY, 0x2802, 0x812F)
                    gl.glTexParameteri(GL_ARRAY, 0x2803, 0x812F)
                if len(self.layers) > self.room:
                    self.room = max(128, 2 * len(self.layers))
                    self.uploaded = 0
                    gl.glTexImage3D(GL_ARRAY, 0, GL_RGBA8, LAYER, LAYER, self.room, 0, GL_RGBA, GL_UBYTE, VoidPtr(0))
                new = np.array(self.layers[self.uploaded:], np.uint8).tobytes()
                gl.glTexSubImage3D(GL_ARRAY, 0, 0, 0, self.uploaded, LAYER, LAYER,
                                   len(self.layers) - self.uploaded, GL_RGBA, GL_UBYTE, VoidPtr(new))
                gl.glGenerateMipmap(GL_ARRAY)
                self.uploaded = len(self.layers)
            for place, (key, piece) in list(self.waiting.items()):
                old = self.pieces.pop(place, None)
                if old:
                    old[1].destroy()
                if piece.faces:
                    buffer = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
                    buffer.create()
                    buffer.bind()
                    data = piece.vertices.tobytes()
                    buffer.allocate(data, len(data))
                    self.pieces[place] = key, buffer, piece.faces, piece.solid
                    if piece.faces > self.index_faces:
                        self.index_faces = piece.faces * 2
                        quad = np.array([0, 1, 2, 0, 2, 3], np.uint32)
                        data = (np.arange(self.index_faces, dtype=np.uint32)[:, None] * 4 + quad).tobytes()
                        self.index.bind()
                        self.index.allocate(data, len(data))
                del self.waiting[place]

        def paintGL(self):
            try:
                self.draw()
            except Exception as e:      # an odd graphics driver must not take the window down
                self.works, self.error = False, f"The 3D preview stopped ({e}). Everything else works."
                QTimer.singleShot(0, lambda: self.note(""))

        def draw(self):
            back = QColor("#22292d")
            gl = self.gl
            gl.glClearColor(back.redF(), back.greenF(), back.blueF(), 1)
            gl.glClear(GL_COLOR | GL_DEPTH)
            if self.works:
                self.array.bind()
                self.upload()
                gl.glEnable(GL_DEPTH_TEST)
                gl.glDepthMask(True)
                self.program.bind()
                self.program.setUniformValue(self.program.uniformLocation("view"), self.matrix())
                self.program.setUniformValue1i(self.program.uniformLocation("looks"), 0)
                gl.glActiveTexture(0x84C0)
                gl.glBindTexture(GL_ARRAY, self.texture)
                self.index.bind()
                clear = self.program.uniformLocation("clear")
                for see_through in (False, True):
                    self.program.setUniformValue1i(clear, int(see_through))
                    if see_through:
                        gl.glEnable(GL_BLEND)
                        gl.glBlendFuncSeparate(0x0302, 0x0303, 1, 0x0303)
                        gl.glDepthMask(False)
                    for _, buffer, faces, solid in self.pieces.values():
                        first, count = (solid, faces - solid) if see_through else (0, solid)
                        if count:
                            buffer.bind()
                            for i, (kind, at, n) in enumerate(((GL_FLOAT, 0, 3), (GL_FLOAT, 12, 2), (GL_FLOAT, 20, 1),
                                                              (GL_UBYTE, 24, 4))):
                                self.program.enableAttributeArray(i)
                                self.program.setAttributeBuffer(i, kind, at, n, VERTEX.itemsize)
                            gl.glDrawElements(GL_TRIANGLES, count * 6, GL_UINT, VoidPtr(first * 24))
                gl.glDepthMask(True)
                gl.glDisable(GL_BLEND)
                gl.glDisable(GL_DEPTH_TEST)
                self.program.release()
                self.array.release()

    return Preview3D
