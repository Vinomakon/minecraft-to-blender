"""Creates the Python environment for the window: first_start.py FOLDER

Prints one line per step. The last line says what went wrong, if anything did."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def say(text):
    sys.stdout.buffer.write((text + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()


def run(command, progress=False):
    """(worked?, all output). With `progress`, pip's own numbers become lines like 'Downloading PySide6: 40%'."""
    more = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    p = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                         encoding="utf-8", errors="replace", **more)
    lines, name, shown = [], "", -1
    for line in p.stdout:
        line = line.strip()
        if progress and line.startswith("Progress "):
            done, _, total = line[9:].partition(" of ")
            if done.isdigit() and total.isdigit() and int(total) > 1_000_000:
                percent = 100 * int(done) // int(total)
                if percent != shown:
                    say(f"Downloading {name}: {percent}%")
                    shown = percent
            continue
        if progress and line.startswith("Downloading "):
            name, shown = os.path.basename(line.split()[1]).split("-")[0].replace("_", " "), -1
        elif progress and line.startswith("Installing collected"):
            say("Installing…")
        lines.append(line)
    return p.wait() == 0, lines


def main(folder):
    if sys.version_info < (3, 10):
        say("Python 3.10 or newer is needed.")
        return 1
    say("Preparing…")
    os.makedirs(os.path.dirname(folder), exist_ok=True)
    good, lines = run([sys.executable, "-m", "venv", "--clear", folder])
    if not good:
        say("The folder for the map's Python could not be created: " + (lines[-1] if lines else folder))
        return 1
    python = os.path.join(folder, *(("Scripts", "python.exe") if sys.platform == "win32" else ("bin", "python")))
    pip = [python, "-m", "pip", "--disable-pip-version-check", "--no-input"]
    say("Downloading…")
    _, version = run(pip + ["--version"])
    number = tuple(int(n) for n in (version[-1].split() + ["", "0"])[1].split(".")[:2] if n.isdigit()) if version else ()
    raw = ["--progress-bar", "raw"] if number >= (24, 1) else []
    good, lines = run(pip + ["install", *raw, "-r", os.path.join(HERE, "requirements.txt")], progress=True)
    if not good:
        for line in lines[-20:]:
            say(line)
        say("The download did not work. Check your internet connection and try again.")
        return 1
    say("Checking…")
    good, lines = run([python, "-c", "import numpy, PySide6.QtWidgets"])
    if not good:
        say("The parts were downloaded but do not work here: " + (lines[-1] if lines else "no reason given"))
        return 1
    say("Ready")
    return 0


if __name__ == "__main__":
    sys.exit(main(os.path.abspath(sys.argv[1])))
