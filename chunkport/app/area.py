"""The box of blocks to export. Every view shows it and may change it."""
from PySide6.QtCore import QObject, Signal

LARGEST = 8192
EDGE = 29_999_000
LOWEST, HIGHEST = -2048, 2047


class Area(QObject):
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.x, self.z, self.width, self.length, self.low, self.high = 0, 0, 128, 128, 40, 319

    def set(self, **new):
        old = self.values()
        for name, value in new.items():
            setattr(self, name, int(value))
        self.width, self.length = (max(1, min(LARGEST, v)) for v in (self.width, self.length))
        self.x, self.z = (max(-EDGE, min(EDGE, v)) for v in (self.x, self.z))
        self.low, self.high = (max(LOWEST, min(HIGHEST, v)) for v in (self.low, self.high))
        if self.low > self.high:        # the line that moves stops at the other one
            if "low" in new and "high" not in new:
                self.low = self.high
            else:
                self.high = self.low
        if self.values() != old:
            self.changed.emit()

    def values(self):
        return self.x, self.z, self.width, self.length, self.low, self.high

    def box(self):
        """(x0, y0, z0, x1, y1, z1), upper ends exclusive."""
        return self.x, self.low, self.z, self.x + self.width, self.high + 1, self.z + self.length
