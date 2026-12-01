#!/usr/bin/env bash
# Stdlib-Python entrypoint for Claude Code Agent Teams quality-gate hooks
# (TaskCompleted and TeammateIdle).
set -u

SCRIPT_DIR="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
exec python3 "$SCRIPT_DIR/enforce-team-quality.py"
