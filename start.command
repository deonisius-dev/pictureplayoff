#!/bin/bash
# Double-click this file on a Mac to start PicturePlayoff.
# (The first time, macOS may ask you to confirm: right-click the file and choose Open.)
cd "$(dirname "$0")"
./start.sh
echo
read -n 1 -s -r -p "PicturePlayoff has stopped. Press any key to close this window."
