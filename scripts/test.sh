#!/bin/sh
# Run server tests; add --ui to include the browser acceptance test (needs Playwright + Chromium).
cd "$(dirname "$0")/.." || exit 1
python3 -m unittest discover -s tests -p "test_*.py" -v || exit 1
if [ "$1" = "--ui" ]; then python3 tests/ui/run_ui.py; fi
