#!/usr/bin/env bash
# Builds kite from the seed and runs every check. CI runs it in parts, as separate jobs.
#
# usage: ./check.sh [programs | <part of bootstrap-check.sh>...]
#
# `./check.sh lexer checker` checks those two parts of the compiler that is written in Kite against their pins, as
# ./bootstrap-check.sh does. `./seed-check.sh` checks the kite that a C compiler builds from the seed,
# `./cross-check.sh` builds it for other systems, and `./check.sh programs` checks everything else. CC is the C
# compiler, clang unless it's set.
set -euo pipefail
cd "$(dirname "$0")"
# Put the tools pinned in mise.toml on PATH. The script changes directory later.
eval "$(mise env -s bash)"

part="${1:-all}"
if [ "$#" -gt 0 ] && [ "$*" != programs ]; then exec ./bootstrap-check.sh "$@"; fi
CC="${CC:-clang}" ./build.sh build/kite
export KITE="$PWD/build/kite"
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT

# Run on copies, and fail if a run wrote to one.
check() {
  local file="$1.kite" count="$2"
  cp "examples/$file" "$scratch/$file"
  echo "$file"
  "$KITE" test "$scratch/$file" --json |
    tee "$scratch/report.json"
  jq -e --argjson count "$count" \
    '.passed == $count and .failed == 0 and .snapshots_written == 0' \
    "$scratch/report.json" >/dev/null
  cmp "examples/$file" "$scratch/$file"
}

check algorithms 9
check effects 5
check language 9
check rules 3
check todos 3

# Before the others, because it measures time.
./bench.sh --floor "$KITE"
./expect-check.sh
./typed-check.sh
if [ "$part" = programs ]; then
  ./program-check.sh
  exit
fi
./cross-check.sh
./seed-check.sh
# The two long ones run side by side, because neither keeps every core busy. Each has its own scratch
# folder, and both finish even if one fails.
./program-check.sh &
program=$!
./bootstrap-check.sh &
bootstrap=$!
status=0
wait "$program" || { echo "check: program-check.sh failed" >&2; status=1; }
wait "$bootstrap" || { echo "check: bootstrap-check.sh failed" >&2; status=1; }
exit "$status"
