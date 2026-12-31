"""Runs the map window for Blender as a program of its own, and sets up the Python it needs.

Nothing here waits: Blender asks `poll` a few times a second."""
import glob
import os
import shutil
import subprocess
import sys
import tempfile

from . import detect, handover

APP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "app")
WINDOWS = sys.platform == "win32"


def env_folder():
    """The same place that the app's starters use."""
    return os.environ.get("MCB_ENV") or os.path.join(os.path.dirname(detect.memory_file()), "python")


def env_python(folder=None):
    return os.path.join(folder or env_folder(), *(("Scripts", "python.exe") if WINDOWS else ("bin", "python")))


def ready():
    """Is everything there that the window needs? Only looks at files, as this is asked for every redraw."""
    folder = env_folder()
    packages = os.path.join(folder, "Lib", "site-packages") if WINDOWS else \
        next(iter(glob.glob(os.path.join(glob.escape(folder), "lib", "python3*", "site-packages"))), "")
    return bool(packages and os.path.isfile(env_python()) and os.path.isfile(os.path.join(packages, "numpy", "__init__.py"))
                and glob.glob(os.path.join(glob.escape(packages), "PySide6", "QtWidgets.*")))


def own_python():
    """The Python that Blender brings along."""
    names = ("python.exe",) if WINDOWS else (f"python{sys.version_info[0]}.{sys.version_info[1]}", "python3")
    for path in [sys.executable] + [os.path.join(sys.prefix, "bin", n) for n in names]:
        if path and os.path.basename(path).lower().startswith("python") and os.path.isfile(path):
            return path
    return ""


def launch(command, log, **more):
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHOME", "PYTHONPATH")}
    if WINDOWS:
        more["creationflags"] = subprocess.CREATE_NO_WINDOW
    with open(log, "wb") as out:
        # Not inside the add-on's folder, or Windows could not update the add-on meanwhile.
        return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=out, stderr=out, env=env,
                                cwd=tempfile.gettempdir(), **more)


def last_line(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return next((line.strip() for line in reversed(f.read().splitlines()) if line.strip()), "")
    except OSError:
        return ""


class Program:
    """A program with a private folder. `state` is 'running', 'done' or 'failed'."""

    def __init__(self):
        self.folder = tempfile.mkdtemp(prefix="mc_to_blender_")
        self.log = os.path.join(self.folder, "log.txt")
        self.state, self.error, self.process = "running", "", None

    def tell(self, word):
        try:
            self.process.stdin.write(word.encode() + b"\n")
            self.process.stdin.flush()
        except (OSError, ValueError):
            pass        # it is closing; the next poll notices

    def stop(self):
        """Ends the program if it still runs, and removes its folder."""
        if self.process:
            try:
                self.process.stdin.close()
            except OSError:
                pass
            if self.process.poll() is None:
                self.process.terminate()
            try:
                self.process.wait(3)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        shutil.rmtree(self.folder, ignore_errors=True)


class Map(Program):
    """The map window. `choice` holds the Settings once the user has pressed the button."""

    def __init__(self, start, command=None):
        super().__init__()
        self.choice = None
        handover.write(self.folder, handover.START, start)
        command = command or [env_python(), "-B", os.path.join(APP, "main.py")]
        try:
            self.process = launch(command + ["--for-blender", self.folder], self.log)
        except OSError as e:
            self.state, self.error = "failed", f"The map could not be opened: {e.strerror}"

    def show(self):
        self.tell("show")

    def poll(self):
        if self.state != "running":
            return self.state
        ended = self.process.poll()         # before looking for the file: it is written before the end
        data = handover.read(self.folder, handover.CHOICE)
        if data is not None:
            self.choice, self.state = handover.unpack(data), "done"
        elif ended:
            self.state = "failed"
            self.error = "The map window stopped: " + (last_line(self.log) or f"code {ended}")
        elif ended == 0:
            self.state = "done"             # closed without a choice
        return self.state


class Setup(Program):
    """Creates the Python environment. Downloads PySide6 and numpy, so start it only on the user's click."""

    def __init__(self, python=None):
        super().__init__()
        self.message = "Starting…"
        python = python or own_python()
        if not python:
            self.state, self.error = "failed", "Blender's own Python was not found."
            return
        try:
            self.process = launch([python, "-B", os.path.join(APP, "first_start.py"), env_folder()], self.log)
        except OSError as e:
            self.state, self.error = "failed", f"The setup could not start: {e.strerror}"

    def poll(self):
        if self.state == "running":
            ended = self.process.poll()
            line = last_line(self.log)
            if ended is None:
                self.message = line if line.endswith(("…", "%")) else self.message
            elif ended == 0:
                self.state = "done"
            else:
                self.state, self.error = "failed", line or f"The setup stopped with code {ended}."
        return self.state
