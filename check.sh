#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# Put the tools pinned in mise.toml on PATH. The script changes directory later.
eval "$(mise env -s bash)"

swift build -c release
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT

# Run on copies, and fail if a run wrote to one.
check() {
  local file="$1.kite" count="$2"
  cp "examples/$file" "$scratch/$file"
  echo "$file"
  .build/release/kite test "$scratch/$file" --json |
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

./expect-check.sh
./compiler-check.sh
./binding-check.sh
./arithmetic-check.sh
./fold-check.sh
./rules-check.sh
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
