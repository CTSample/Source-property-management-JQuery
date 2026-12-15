#!/bin/sh
# Create and seed the local database (synthetic data only).  Usage: scripts/setup.sh [--reset]
cd "$(dirname "$0")/.." || exit 1
python3 server/seed.py "$@"
