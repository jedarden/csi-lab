#!/usr/bin/env bash
# The repository's own definition of done, for clean-extraction verification.
# Default (and --fast) runs the required unittest suite; hardware is never touched.
set -euo pipefail
cd "$(dirname "$0")/.."
exec python3 -m unittest discover -s tests
