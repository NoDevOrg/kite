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
cp fixtures/*.kite examples/algorithms.kite examples/rules.kite "$work"
cd "$work"

fail() { echo "program-check: $*" >&2; exit 1; }

# Independent steps run side by side. `join` waits for all of them and fails if any did.
jobs=()
start() { "$@" & jobs+=($!); }
join() {
  local status=0 job
  for job in "${jobs[@]}"; do wait "$job" || status=1; done
  jobs=()
  [ "$status" = 0 ] || fail "a step above failed"
}

cflags=(-std=c11 -Wall -Wextra -Werror -pthread -I "$root/runtime")
build() {
  "$kite" emit-program "$1.kite" > "$1.c"
  clang "${cflags[@]}" -O2 "$1.c" "$root/runtime/kite.c" -o "$1"
}
tests() { grep -c '^test ' "$1.kite"; }

# Drops the timing, the only part of a report that may differ.
untimed() { sed -E '/^  "milliseconds" : /d; s/ in [0-9.]+ ms$//' "$1"; }

# same <name> <flags>: runs both versions with the flags and compares exit status and output.
# Flags in INTERPRETER go only to `kite test`. Reports stay in <name><flags>.{expected,actual}.
same() {
  local name="$1" out="$1${2// /}" expected=0 actual=0
  # shellcheck disable=SC2086
  "$kite" test "$name.kite" $2 ${INTERPRETER:-} > "$out.expected" || expected=$?
  # shellcheck disable=SC2086
  "./$name" $2 > "$out.actual" || actual=$?
  diff <(untimed "$out.expected") <(untimed "$out.actual") ||
    fail "$name $2 differs from the interpreter"
  [ "$expected" = "$actual" ] || fail "$name $2 exited $actual, not $expected"
}

# counts <name> <passed> <failed>: checks a JSON report, so two empty reports can't agree.
counts() {
  jq -e --argjson p "$2" --argjson f "$3" '.passed == $p and .failed == $f and .snapshots_written == 0' \
    "$1--json.actual" >/dev/null || fail "$1 should have $2 passed and $3 failed"
}

for name in failures limits programs algorithms rules; do start build "$name"; done
join

for flags in "--json" "" "--quiet" "--max-failures 0" "--max-failures 3" "--max-failures 1000"; do
  start same failures "$flags"
done
join
# The interpreter needs a bigger budget than its default to reach these limits.
INTERPRETER="--max-memory 8000 --max-steps 100000000" start same limits --json
for name in programs algorithms rules; do
  start same "$name" --json
  start same "$name" ""
done
join
counts failures 0 "$(tests failures)"
counts limits 0 "$(tests limits)"
for name in programs algorithms rules; do counts "$name" "$(tests "$name")" 0; done
echo "program-check: $(($(tests failures) + $(tests limits))) failing tests report the same messages and places"
echo "program-check: $(tests programs) fixture tests, $(tests algorithms) of algorithms.kite and $(tests rules) of rules.kite pass in both"

# refuses <place> <message> <source>: emit-program fails with the message and prints no C. An
# empty place matches any.
refuses() {
  local status=0
  echo "$3" > refused.kite
  "$kite" emit-program refused.kite > refused.c 2> refused.err || status=$?
  if [ "$status" != 1 ] || [ -s refused.c ] || ! grep -Fq "${1:+:$1: }error: $2" refused.err; then
    cat refused.err >&2
    fail "emit-program should refuse this at $1 with '$2', but exited $status: $3"
  fi
}
refuses 1:24 "emit-program can't compile 'start' yet" 'test "app" { let app = start(1) }'
refuses 1:24 "emit-program can't compile 'http' yet" 'fn load() -> Effect { [http.get("/")] }'
refuses 1:27 "emit-program can't compile '.then' yet" 'fn f(s: Int) -> Next { (s).then() }'
refuses 1:24 "emit-program can't compile '.then' yet" 'fn f(s: Int) -> Int { s.then }'
refuses 1:12 "unknown name 'nope'" 'test "x" { nope }'
for name in language effects todos; do
  refuses "" "emit-program can't compile" "$(cat "$root/examples/$name.kite")"
done
# A compiled program refuses flags it doesn't have, and nothing here wrote to a source file.
for flag in --record --max-steps --max-failures; do
  status=0
  ./failures "$flag" > refused.txt || status=$?
  if [ "$status" != 2 ] || ! grep -q '^usage' refused.txt; then fail "a compiled program should refuse $flag"; fi
done
for file in "$root"/fixtures/*.kite; do cmp "$file" "$(basename "$file")"; done
echo "program-check: app cores, bad files and unknown flags are refused"
