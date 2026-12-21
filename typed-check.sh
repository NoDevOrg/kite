#!/usr/bin/env bash
# Runs the checks of the typed compiler: what it rejects, and calls from C, Swift, TypeScript and Node into what
# it compiles. The calls from Swift need a swiftc, and are skipped with a line that says so where there isn't one.
#
# usage: [KITE=<kite>] [CC=<compiler>] ./typed-check.sh
#
# KITE is the kite to check. Without it the script builds build/kite from the seed. CC compiles the C, and is clang
# unless it's set.
set -euo pipefail
cd "$(dirname "$0")"
if [ "$#" -ne 0 ]; then echo "usage: ./typed-check.sh" >&2; exit 2; fi
# Without KITE, build kite from the seed first.
[ -n "${KITE:-}" ] || ./build.sh build/kite
KITE=$(realpath "${KITE:-build/kite}")
export KITE
./compiler-check.sh
./arithmetic-check.sh
./binding-check.sh
./fold-check.sh
./rules-check.sh
if command -v swiftc >/dev/null; then
  echo "typed-check: what $KITE compiles works from C, Swift, TypeScript and Node"
else
  echo "typed-check: what $KITE compiles works from C, TypeScript and Node, and not from Swift, because there is no swiftc"
fi
