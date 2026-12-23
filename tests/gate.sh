#!/usr/bin/env bash
# Run the bladectl regression gate; exit 0 only when every check passes.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

failed=0
run() {
  local label="$1"; shift
  printf '%-14s ' "$label"
  if out="$("$@" 2>&1)"; then echo OK; else echo FAILED; printf '%s\n' "$out" | tail -20 | sed 's/^/    /'; failed=1; fi
}

run ruff ruff check .
run format ruff format --check .
run shellcheck shellcheck tests/gate.sh
run unit env PYTHONPATH=src python3 -m unittest discover -s tests -t tests
exit "$failed"
