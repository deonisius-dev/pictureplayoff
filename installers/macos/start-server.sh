#!/bin/bash
# PicturePlayoff.app/Contents/Resources/start-server: runs the game in this Terminal window instead of the app's own, to
# see what it's doing. Options are passed on, e.g. start-server --log-level debug
resources="$(cd "$(dirname "$0")" && pwd -P)"

# -I: use only the Python inside the app, whatever else is installed; -B: never write into the app.
exec "$resources/python/bin/python3" -I -B -m pictureplayoff "$@"
