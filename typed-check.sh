#!/usr/bin/env bash
# Runs the checks of the typed compiler: what it rejects, and calls from C, Swift, TypeScript and Node into what
# it compiles.
#
# usage: [KITE=<kite>] [CC=<compiler>] ./typed-check.sh [--no-swift]
#
# KITE is the kite to check, .build/release/kite unless it's set. CC compiles the C, and is clang unless it's set.
# --no-swift leaves out the callers in Swift.
set -euo pipefail
cd "$(dirname "$0")"
callers="C, Swift, TypeScript and Node"
case "$#:${1:-}" in
  0:) ;;
  1:--no-swift) callers="C, TypeScript and Node" ;;
  *) echo "usage: ./typed-check.sh [--no-swift]" >&2; exit 2 ;;
esac
KITE=$(realpath "${KITE:-.build/release/kite}")
export KITE
./compiler-check.sh
./arithmetic-check.sh
./binding-check.sh "$@"
./fold-check.sh "$@"
./rules-check.sh "$@"
echo "typed-check: what $KITE compiles works from $callers"
