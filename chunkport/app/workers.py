"""Everything slow, on threads of its own: reading the map, building the 3D view, exporting."""
import threading
import time
import traceback

import numpy as np
from PySide6.QtCore import QThread, Signal

from core import obj
from core.job import Job
from core.preview import Preview, terrain
from core.world import WorldError
from core.worldmap import TILE, WorldMap

FULL_TILES = 150            # regions kept in full detail, about 4 MB each
MAX_FACES = 3_500_000       # more than this and the 3D view shows plain ground


class Worker(QThread):
    """A thread that waits for wishes. Only the newest wish of each kind counts."""
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.wake = threading.Condition()
        self.stopping = False

    def want(self, **wishes):
        with self.wake:
            for name, value in wishes.items():
                setattr(self, name, value)
            self.wake.notify()

    def stop(self):
        self.want(stopping=True)

    def run(self):
        try:
            self.work()
        except (WorldError, OSError) as e:
            self.failed.emit(str(e))
        except Exception:
            self.failed.emit("Something unexpected went wrong:\n\n" + traceback.format_exc())


class MapWorker(Worker):
    opened = Signal(object)         # the WorldMap, only to look at
    started = Signal(object)        # x, z, width, length, lowest, highest
    painted = Signal(object)        # regions that changed
    waiting = Signal(int)           # chunks still to read
    profiled = Signal(object)
    ground = Signal(object, int)    # Piece, blocks per column

    def __init__(self, settings, home, area=None):
        super().__init__()
        self.settings, self.home = settings, home
        self.view = None            # x0, z0, x1, z1, far away?
        self.area = area            # x0, y0, z0, x1, y1, z1
        self.simple = None          # origin for the ground mesh, or None if it is not wanted

    def work(self):
        world_map = WorldMap(self.settings)
        try:
            self.opened.emit(world_map)
            if self.area is None:
                start = world_map.start(*self.home)
                with self.wake:
                    if self.area is None:
                        x, z, w, l, low, high = start
                        self.area = x, low, z, x + w, high + 1, z + l
                self.started.emit(start)
                self.painted.emit(list(world_map.tiles))
            self.loop(world_map)
        finally:
            world_map.close()

    def loop(self, world_map):
        seen_area = seen_simple = None
        queue, dirty, planned = [], set(), None
        shown = made = time.monotonic()
        fresh = True                    # was something read since the last profile and ground?
        while True:
            with self.wake:
                while True:
                    if self.stopping:
                        return
                    area, view, simple = self.area, self.view, self.simple
                    plan = area, view
                    if queue or plan != planned or fresh or simple != seen_simple:
                        break
                    self.wake.wait()
            top = area[4] - 1
            now = time.monotonic()
            if area != seen_area or fresh and (not queue and plan == planned or now - made > 0.7):
                x0, _, z0, x1, _, z1 = area
                self.profiled.emit(world_map.profile(x0, z0, x1 - x0, z1 - z0))
                if simple is not None:
                    self.ground.emit(*terrain(world_map, area, simple))
                seen_area, seen_simple, made = area, simple, time.monotonic()
                fresh = False
            elif simple != seen_simple:
                if simple is not None:
                    self.ground.emit(*terrain(world_map, area, simple))
                seen_simple = simple
            if plan != planned or not queue:
                planned = plan
                queue, left = self.next_chunks(world_map, area, view, top)
                self.waiting.emit(left)
            stop_at = time.monotonic() + 0.03
            while queue and time.monotonic() < stop_at:
                cx, cz = queue.pop()
                world_map.read(cx, cz, top, self.keep(world_map, cx >> 5, cz >> 5, view))
                dirty |= {((cx + a) >> 5, (cz + b) >> 5) for a, b in ((0, 0), (1, 0), (0, 1))}
                fresh = True
            if dirty and (not queue or time.monotonic() - shown > 0.08):
                self.painted.emit(list(dirty))
                dirty, shown = set(), time.monotonic()
            time.sleep(0.001)           # let the window have its turn

    @staticmethod
    def next_chunks(world_map, area, view, top):
        """The most useful chunks to read next, best one last."""
        x0, _, z0, x1, _, z1 = area
        far = bool(view and view[4])
        detail = view[:4] if view and not far else None
        chunks = world_map.pending(top, detail)
        if not len(chunks):
            return [], 0
        at = chunks * 16 + 8
        box = view[:4] if view else (x0, z0, x1, z1)
        middle = np.array([(box[0] + box[2]) / 2, (box[1] + box[3]) / 2])
        cost = ((at - middle) ** 2).sum(axis=1).astype(float)
        outside = (at[:, 0] < box[0] - 16) | (at[:, 0] > box[2] + 16) | (at[:, 1] < box[1] - 16) | (at[:, 1] > box[3] + 16)
        cost += outside * 1e13
        if far:         # a rough picture of everything first, then finer and finer
            for step, late in ((8, 1e12), (4, 2e12), (2, 4e12)):
                cost += (chunks % step != 0).any(axis=1) * late
        else:
            inside = (at[:, 0] > x0 - 16) & (at[:, 0] < x1 + 16) & (at[:, 1] > z0 - 16) & (at[:, 1] < z1 + 16)
            cost -= inside * 1e14
        n = min(256, len(chunks))
        best = np.argpartition(cost, n - 1)[:n]
        return chunks[best[np.argsort(-cost[best])]].tolist(), len(chunks)

    @staticmethod
    def keep(world_map, rx, rz, view):
        """Room for this region in full detail? Regions far from the view make way."""
        tiles = world_map.tiles
        if (rx, rz) in tiles or len(tiles) < FULL_TILES:
            return True
        if not view or view[4]:
            return False
        x, z = (view[0] + view[2]) / 2 / TILE - .5, (view[1] + view[3]) / 2 / TILE - .5
        far = max(tiles, key=lambda k: (k[0] - x) ** 2 + (k[1] - z) ** 2)
        if (far[0] - x) ** 2 + (far[1] - z) ** 2 <= (rx - x) ** 2 + (rz - z) ** 2:
            return False
        del tiles[far]
        return True


class PreviewWorker(Worker):
    planned = Signal(object)            # all keys of the new box
    built = Signal(object, object)      # key, Piece
    textures = Signal(object)           # new layers
    finished_box = Signal(object, int)  # box, faces
    too_big = Signal(object)            # box

    def __init__(self, settings, origin):
        super().__init__()
        self.settings, self.origin = settings, origin
        self.box = None

    def work(self):
        preview = Preview(self.settings, self.origin)
        try:
            self.loop(preview)
        finally:
            preview.close()

    def loop(self, preview):
        have, layers, done = {}, 0, None
        while True:
            with self.wake:
                while self.box in (None, done) and not self.stopping:
                    if self.box is None:
                        have, done = {}, None
                    self.wake.wait()
                if self.stopping:
                    return
                box = self.box
            keys = preview.plan(box)
            have = {k: have[k] for k in keys if k in have}
            self.planned.emit(keys)
            for key in keys:
                if self.box != box or self.stopping:
                    break
                if key in have:
                    continue
                piece = preview.build(key)
                new = preview.layers(layers)
                if len(new):
                    layers += len(new)
                    self.textures.emit(new)
                have[key] = piece.faces
                self.built.emit(key, piece)
                if sum(have.values()) > MAX_FACES:
                    self.too_big.emit(box)
                    have = {}
                    break
                time.sleep(0.001)
            else:
                self.finished_box.emit(box, sum(have.values()))
            if self.box == box:
                done = box


class Exporter(QThread):
    """Writes the files, away from the window, so that the window keeps reacting."""
    progress = Signal(int)
    ended = Signal(str, str)        # result ('done', 'stopped' or 'failed'), text

    def __init__(self, settings, path, parent=None):
        super().__init__(parent)
        self.settings, self.path = settings, path

    def run(self):
        job = Job(self.settings)
        try:
            for steps, start, share in ((job.run(), 0, 60), (obj.write(self.path, job), 60, 40)):
                for done in steps:
                    if self.isInterruptionRequested():
                        steps.close()
                        self.ended.emit("stopped", "Stopped. Nothing was exported.")
                        return
                    self.progress.emit(int(start + share * done))
            self.ended.emit("done", "\n".join(job.report()[0]))
        except (WorldError, OSError) as e:
            self.ended.emit("failed", str(e))
        except MemoryError:
            self.ended.emit("failed", "Not enough memory for this area. Try a smaller size.")
        except Exception:
            self.ended.emit("failed", "Something unexpected went wrong:\n\n" + traceback.format_exc())
        finally:
            job.close()
