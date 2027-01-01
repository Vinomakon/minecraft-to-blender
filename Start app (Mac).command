#!/bin/bash
# Double-click to start Chunkport. The first start downloads what the window needs.
cd "$(dirname "$0")" || exit 1
DATA="$HOME/Library/Application Support"
OWN="$DATA/Chunkport"
# The name up to version 0.7.2. Whoever has that folder keeps it.
if [ -d "$DATA/MC to Blender" ] && [ ! -d "$OWN" ]; then OWN="$DATA/MC to Blender"; fi
ENV="${MCB_ENV:-$OWN/python}"

if ! "$ENV/bin/python" -c "import numpy, PySide6.QtWidgets" 2>/dev/null; then
    echo "First start: setting things up. This takes a minute or two..."
    # Any Python from 3.10 will do. Blender brings its own.
    for p in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 \
             /Library/Frameworks/Python.framework/Versions/*/bin/python3 \
             /Applications/Blender*.app/Contents/Resources/*/python/bin/python3.*; do
        if command -v "$p" >/dev/null 2>&1 && "$p" -c "import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 10))" 2>/dev/null; then
            PYTHON="$p"
            break
        fi
    done
    if [ -z "$PYTHON" ]; then
        echo "Python 3.10 or newer was not found. Install it from https://www.python.org/downloads/ and try again."
        read -r -p "Press Enter to close."
        exit 1
    fi
    if ! { "$PYTHON" -m venv --clear "$ENV" && "$ENV/bin/python" -m pip install --disable-pip-version-check -q -r chunkport/app/requirements.txt; }; then
        echo "The setup did not work. Check your internet connection and try again. The lines above say what went wrong."
        read -r -p "Press Enter to close."
        exit 1
    fi
fi
exec "$ENV/bin/python" chunkport/app/main.py
