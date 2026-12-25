#!/usr/bin/env bash
# Start PicturePlayoff on macOS or Linux.
# The first run creates a private Python environment in .venv and installs what the game needs.
# Extra options are passed through, e.g.  ./start.sh --port 9000
set -euo pipefail
cd "$(dirname "$0")"

find_python() {
  for candidate in python3.13 python3.12 python3.11 python3.10 python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 &&
      "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

if [ ! -x .venv/bin/python ]; then
  if ! PYTHON="$(find_python)"; then
    echo "PicturePlayoff needs Python 3.10 or newer."
    echo "Get it from https://www.python.org/downloads/ and run this script again."
    exit 1
  fi
  echo "First run: setting up PicturePlayoff (this takes a minute)..."
  if ! "$PYTHON" -m venv .venv; then
    echo "Could not create a Python environment."
    echo "On Debian or Ubuntu, install it with:  sudo apt install python3-venv"
    exit 1
  fi
fi

# Install or update the requirements whenever requirements.txt changes.
if ! cmp -s requirements.txt .venv/installed-requirements.txt 2>/dev/null; then
  .venv/bin/python -m pip install --disable-pip-version-check --quiet --upgrade pip || true
  .venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
  cp requirements.txt .venv/installed-requirements.txt
fi

exec .venv/bin/python -m pictureplayoff "$@"
