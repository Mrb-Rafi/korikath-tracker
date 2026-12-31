#!/bin/sh
# Opens the dashboard (same as the Reoa shortcut). Start crawls with its buttons.
cd "$(dirname "$(readlink -f "$0")")" || exit 1
mkdir -p logs
nohup python3 server.py >>logs/server.log 2>&1 </dev/null &
