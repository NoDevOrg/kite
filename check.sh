#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

swift build -c release
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT

# A bare expectation records its own answer and passes. Never run on the originals.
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
check language 8
check rules 3
check todos 3

./compiler-check.sh
./binding-check.sh
./arithmetic-check.sh
./fold-check.sh
./rules-check.sh
