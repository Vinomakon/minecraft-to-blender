"""MC to Blender as its own window, for Mac and Windows. Start it with the file in the main folder.

`main.py --for-blender FOLDER` is how the add-on opens it: the choice then goes back to Blender."""
import os
import sys
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..")]
sys.setswitchinterval(0.001)        # the window gets its turn quickly while a thread is busy

from PySide6.QtCore import QObject, Qt, Signal  # noqa: E402
from PySide6.QtGui import QSurfaceFormat        # noqa: E402
from PySide6.QtWidgets import QApplication      # noqa: E402

from core import handover                       # noqa: E402
from preview3d import surface_format            # noqa: E402
from window import TITLE, Window                # noqa: E402


class Blender(QObject):
    """The other side, when Blender opened this window."""
    show, gone = Signal(), Signal()

    def __init__(self, folder):
        super().__init__()
        self.folder = folder
        self.start = handover.read(folder, handover.START) or {}

    def send(self, settings):
        handover.write(self.folder, handover.CHOICE, handover.pack(settings))

    def listen(self):
        """Blender sends a line to bring the window to the front. The end of the input means that Blender is gone."""
        def run():
            # os.read, because a thread inside sys.stdin would block Python's own shutdown.
            while True:
                try:
                    data = os.read(0, 1024)
                except OSError:
                    data = b""
                (self.show if data else self.gone).emit()
                if not data:
                    return
        threading.Thread(target=run, daemon=True).start()


def main():
    QSurfaceFormat.setDefaultFormat(surface_format())
    app = QApplication(sys.argv[:1])
    app.setApplicationName(TITLE)
    app.setStyle("Fusion")
    blender = Blender(sys.argv[2]) if sys.argv[1:2] == ["--for-blender"] and len(sys.argv) > 2 else None
    window = Window(blender)

    def front():
        window.setWindowState(window.windowState() & ~Qt.WindowState.WindowMinimized)
        window.show()
        window.raise_()
        window.activateWindow()
    if blender:
        blender.show.connect(front)
        blender.gone.connect(window.close)
        front()
        blender.listen()
    else:
        window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
