#!/usr/bin/env bash
# Replays locally the same sequence as .github/workflows/tests.yml,
# handy to check before a `git push`.
set -e

cd "$(dirname "$0")/.."

python3 tests/run_all.py
python3 examples/end_to_end.py

echo ""
echo "All green."
