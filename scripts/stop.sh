#!/bin/sh
# Stop a server started with start.sh (matches this app's server script only).
pkill -f "server/app.py" && echo stopped || echo "not running"
