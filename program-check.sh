#!/usr/bin/env bash
# Compiles whole programs to C and compares each one's report with the interpreter's.
set -euo pipefail
cd "$(dirname "$0")"
# Put the tools pinned in mise.toml on PATH. The script changes directory later.
eval "$(mise env -s bash)"
root="$PWD"
kite="$root/.build/release/kite"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

# build <name>: compiles <name>.kite to the program ./<name>.
build() {
  "$kite" emit-program "$1.kite" > "$1.c"
  clang -std=c11 -O2 -Wall -Wextra -Werror -pthread -I "$root/runtime" "$1.c" "$root/runtime/kite.c" -o "$1"
}

# same <name> [flag...]: runs both versions and compares exit status and output, without the timing.
same() {
  local name="$1" expected=0 actual=0
  shift
  "$kite" test "$name.kite" "$@" > expected.raw || expected=$?
  "./$name" "$@" > actual.raw || actual=$?
  sed -E '/^  "milliseconds" : /d; s/ in [0-9.]+ ms$//' expected.raw > expected.txt
  sed -E '/^  "milliseconds" : /d; s/ in [0-9.]+ ms$//' actual.raw > actual.txt
  diff expected.txt actual.txt || { echo "program-check: $name $* differs from the interpreter" >&2; exit 1; }
  [ "$expected" = "$actual" ] || { echo "program-check: $name $* exited $actual, not $expected" >&2; exit 1; }
}

# counts <passed> <failed>: checks the last JSON report, so two empty reports can't agree.
counts() {
  jq -e --argjson p "$1" --argjson f "$2" '.passed == $p and .failed == $f and .snapshots_written == 0' \
    actual.raw >/dev/null || { echo "program-check: expected $1 passed and $2 failed" >&2; exit 1; }
}

cp "$root"/fixtures/*.kite .

failing=$(grep -c '^test ' failures.kite)
build failures
same failures --json
counts 0 "$failing"
for flags in "" "--quiet" "--max-failures 0" "--max-failures 3" "--max-failures 40" "--max-failures 1000"; do
  # shellcheck disable=SC2086
  same failures $flags
done
echo "program-check: $failing failing tests report the same messages and locations"

passing=$(grep -c '^test ' programs.kite)
build programs
same programs --json
counts "$passing" 0
same programs
same programs --quiet
echo "program-check: $passing fixture tests pass in both"
