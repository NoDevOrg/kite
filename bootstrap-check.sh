#!/usr/bin/env bash
# Compiles the parts of the compiler that are written in Kite, and compares each with its Swift
# counterpart. Also checks the calls from C that their drivers make.
set -euo pipefail
cd "$(dirname "$0")"
# Put the tools pinned in mise.toml on PATH. The script changes directory later.
eval "$(mise env -s bash)"
root="$PWD"
kite="$root/.build/release/kite"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp fixtures/calls.kite fixtures/calls.c "$work"
# Each part uses only itself and the parts before it, so the files make one program in this order.
parts=(lexer)
for part in "${parts[@]}"; do cat "compiler/$part.kite"; done > "$work/compiler.kite"
cd "$work"

fail() { echo "bootstrap-check: $*" >&2; exit 1; }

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
# build <output> <flags and files>: a plain build.
build() {
  local output="$1"
  shift
  clang "${cflags[@]}" -O2 "$@" "$root/runtime/kite.c" -o "$output"
}
# sanitize <output> <flags and files>: with the sanitizers. Clang's output shows only if it fails,
# because some linkers warn about the sanitizers' symbols.
sanitize() {
  local output="$1"
  shift
  clang "${cflags[@]}" -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all \
    "$@" "$root/runtime/kite.c" -o "$output" 2> "$output.err" || { cat "$output.err" >&2; return 1; }
}
leaks=1
if [ "$(uname)" = Darwin ]; then
  leaks=0
  echo "bootstrap-check: skipped leak detection, which Apple's clang doesn't support"
fi

"$kite" emit-program calls.kite > calls.gen.c
"$kite" emit-program compiler.kite > compiler.gen.c
start build calls -DKITE_NO_MAIN calls.gen.c calls.c
start sanitize calls.sanitized -DKITE_NO_MAIN calls.gen.c calls.c
start build tests compiler.gen.c
start build lexer -DKITE_NO_MAIN compiler.gen.c "$root/compiler/main.c"
start sanitize lexer.sanitized -DKITE_NO_MAIN compiler.gen.c "$root/compiler/main.c"
join

# called <count> <command>: runs the calls and checks how many there were.
called() {
  local count="$1" status=0
  shift
  "$@" > called.txt || status=$?
  if [ "$status" != 0 ] || [ "$(cat called.txt)" != "$count calls, 0 wrong" ]; then
    cat called.txt >&2
    fail "$* should make $count calls and exit 0, but exited $status"
  fi
}
called 43 ./calls --deep
called 7 env ASAN_OPTIONS="detect_leaks=$leaks" ./calls.sanitized
# A trap leaves what its call held in memory.
called 27 env ASAN_OPTIONS=detect_leaks=0 ./calls.sanitized --traps
echo "bootstrap-check: 43 calls from C return, fail or trap as they should, also with the sanitizers"

# The compiler's own tests, in the interpreter and compiled.
tests=11
untimed() { grep -v '^  "milliseconds" : ' "$1"; }
"$kite" test compiler.kite --json > interpreted.json || { cat interpreted.json >&2; fail "a test fails in the interpreter"; }
./tests --json > compiled.json || { cat compiled.json >&2; fail "a test fails when compiled"; }
diff <(untimed interpreted.json) <(untimed compiled.json) || fail "the two reports differ"
jq -e --argjson n "$tests" '.passed == $n and .failed == 0 and .snapshots_written == 0' compiled.json >/dev/null ||
  fail "compiler/ should have $tests tests"
echo "bootstrap-check: $tests tests in compiler/ pass in the interpreter and compiled"

# The compiled lexer against `kite dump-tokens`. The number of .kite files that git tracks keeps
# an empty list from passing. Change it when you add or remove a file.
files=27
export ASAN_OPTIONS="detect_leaks=$leaks"
lexcheck() { python3 "$root/tools/lexcheck.py" "$@"; }
# group <label> <arguments>: runs one group and prints its line.
group() {
  local label="$1" line
  shift
  line=$(lexcheck "$@") || { echo "$line" >&2; fail "lexcheck.py ${*:2} fails"; }
  echo "bootstrap-check: $label, $line"
}
group "lexer" ./lexer files "$files"
group "lexer" ./lexer errors
group "lexer" ./lexer edges
group "lexer" ./lexer limits
group "lexer with sanitizers" ./lexer.sanitized files "$files"
group "lexer with sanitizers" ./lexer.sanitized errors
group "lexer with sanitizers" ./lexer.sanitized random 400 1
group "lexer" "$root/compiler/lexer.kite" interpreter "$files"
for command in "$kite dump-tokens" ./lexer ./lexer.sanitized; do
  status=0
  # shellcheck disable=SC2086
  $command > usage.txt 2>&1 || status=$?
  [ "$status" = 2 ] || fail "$command should exit with 2 without a file, not $status"
done
