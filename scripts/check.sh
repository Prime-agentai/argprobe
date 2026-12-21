#!/usr/bin/env bash
# The one gate: strict types, tests, and smoke runs of the real entrypoint.
# Locally:  uv run --no-project --with pytest --with mypy --with click bash scripts/check.sh
set -euo pipefail
trap 'echo "check.sh: FAILED at line $LINENO: $BASH_COMMAND" >&2' ERR
cd "$(dirname "$0")/.."
PY="${PYTHON:-python3}"
"$PY" -m mypy --strict src
"$PY" -m pytest -q
export PYTHONPATH="$PWD/src"
"$PY" -m argprobe --version
"$PY" -m argprobe --list-rules > /dev/null
# 1. The planted-defect CLI must fail the gate, with the exact rule set in JSON.
code=0
"$PY" -m argprobe --json --timeout 3 -- "$PY" tests/clis/sloppy_cli.py > sloppy.json || code=$?
[ "$code" = 1 ] || { echo "sloppy_cli: expected exit 1, got $code" >&2; exit 1; }
"$PY" -c 'import json,sys; d=json.load(open("sloppy.json")); s=d["summary"]; assert (s["error"],s["warn"],s["info"])==(9,3,1), s' 
rm -f sloppy.json
# 2. Its strict twin must pass, conclusively.
"$PY" -m argprobe --timeout 3 --fill 'export=--out x.json' -- "$PY" tests/clis/strict_cli.py > /dev/null
# 3. argprobe passes its own probe.
"$PY" -m argprobe --depth 0 --fill ".=--plan -- '$PY' -c pass" -- "$PY" -m argprobe > /dev/null
echo "check.sh: all green"
