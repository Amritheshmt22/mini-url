#!/bin/sh
# Runs the test suite. `discover` picks up every test_*.py in this directory.
set -u
cd "$(dirname "$0")/.." || exit 1
exec python3 -m unittest discover -s tests -p 'test_*.py' -v
