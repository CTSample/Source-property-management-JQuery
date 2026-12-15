#!/bin/sh
# Start the server on loopback.  Usage: scripts/start.sh
cd "$(dirname "$0")/.." || exit 1
[ -f data/propins.db ] || python3 server/seed.py
exec python3 server/app.py
