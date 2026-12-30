#!/usr/bin/env bash
# Test runner for EclipseWorkBench_copy.
#
# The project itself needs no third-party packages, but pytest does: the suite
# is run with the shared venv (same convention as the other projects in
# ~/Documents/Dev/Python). Override with TEST_VENV=/path/to/venv.
#
# Usage:
#   bash tests/run_tests.sh              # whole suite
#   bash tests/run_tests.sh -k guard     # only the cancel guards
#   bash tests/run_tests.sh -k regressions   # only the fixed-defect regressions
#   bash tests/run_tests.sh -x -q        # any other pytest arguments are passed on
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "${HERE}/.." && pwd)"
VENV="${TEST_VENV:-/home/alex/Documents/Dev/_Source_Code_Libraries/.venv}"
PYTHON="${VENV}/bin/python"

if [ ! -x "${PYTHON}" ]; then
    echo "ERROR: venv python not found: ${PYTHON}" >&2
    echo "       set TEST_VENV to a venv that has pytest installed" >&2
    exit 2
fi

cd "${ROOT}"
exec "${PYTHON}" -m pytest -q "$@"
