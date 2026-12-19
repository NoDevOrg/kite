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
# Failures that print a NUL. The file is made here because git would call it binary.
printf 'test "diff" { expect "a\0b" == "c" }\ntest "bare" { expect "a\0b" }\n' > nul.kite
passing=(programs cycles algorithms rules)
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

for name in failures limits nul "${passing[@]}"; do start build "$name"; done
join

for flags in "--json" "" "--quiet" "--max-failures 0" "--max-failures 3" "--max-failures 1000"; do
  start same failures "$flags"
done
join
# The interpreter needs a bigger budget than its default to reach these limits.
INTERPRETER="--max-memory 8000 --max-steps 100000000" start same limits --json
start same nul --json
for name in "${passing[@]}"; do
  start same "$name" --json
  start same "$name" ""
done
join
counts failures 0 "$(tests failures)"
counts limits 0 "$(tests limits)"
counts nul 0 2
for name in "${passing[@]}"; do counts "$name" "$(tests "$name")" 0; done
echo "program-check: $(($(tests failures) + $(tests limits))) failing tests report the same messages and places"
echo "program-check: $(($(tests programs) + $(tests cycles))) fixture tests, $(tests algorithms) of algorithms.kite and $(tests rules) of rules.kite pass in both"

# The generated cases, through both. algocheck.py prints how many passed.
mkdir interpreted compiled
start env ALGO_RUNNER=interpreter python3 "$root/tools/algocheck.py" interpreted/cases.kite 20 42
start env ALGO_RUNNER=compiled python3 "$root/tools/algocheck.py" compiled/cases.kite 20 42
join
echo "program-check: algocheck.py passes through the interpreter and through the compiled program"

# sanitized <name> <leaks>: the same report under the address and undefined behavior sanitizers.
sanitized() {
  clang "${cflags[@]}" -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all \
    "$1.c" "$root/runtime/kite.c" -o "$1.sanitized" 2> "$1.link.err" || { cat "$1.link.err" >&2; return 1; }
  ASAN_OPTIONS="detect_leaks=$2" "./$1.sanitized" --json > "$1.sanitized.actual" 2> "$1.sanitized.err" || true
  if [ -s "$1.sanitized.err" ] || ! diff <(untimed "$1--json.actual") <(untimed "$1.sanitized.actual"); then
    head -40 "$1.sanitized.err" >&2
    fail "$1 fails under the sanitizers"
  fi
}
leaks=1
if [ "$(uname)" = Darwin ]; then
  leaks=0
  echo "program-check: skipped leak detection, which Apple's clang doesn't support"
fi
for name in algorithms programs rules; do start sanitized "$name" "$leaks"; done
# A trap leaves what its test held, and a lambda that reaches itself is never freed.
for name in failures cycles; do start sanitized "$name" 0; done
join
echo "program-check: the sanitizers found nothing in algorithms, programs, rules, failures and cycles (leaks=$leaks)"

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
