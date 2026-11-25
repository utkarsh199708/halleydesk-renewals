#!/bin/sh
# Start the demo on Linux or macOS. Extra arguments go to run.py (--dev, --check).
cd "$(dirname "$0")/.." && exec "${PYTHON:-python3}" run.py "$@"
