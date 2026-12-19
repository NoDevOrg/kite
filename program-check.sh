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
trials="$root/trials/2026-12-08-fresh-agent/cores-after-docs"
cp fixtures/*.kite examples/*.kite "$trials"/*.kite "$work"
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

# Random functions and a random app core, also under the sanitizers. The seed is fixed.
random() {
  python3 "$root/tools/randomcheck.py" random.kite 80 1 > random.txt || { cat random.txt; fail "a random program differs"; }
}
# It takes the longest and keeps one core busy, so it starts first. The end of the script waits for it.
random &
random=$!

cflags=(-std=c11 -Wall -Wextra -Werror -pthread -I "$root/runtime")
sanitizers=(-O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all)
# Every program links the same runtime, so it is compiled once for each set of flags.
clang "${cflags[@]}" -O2 -c "$root/runtime/kite.c" -o runtime.o &
runtime=$!
clang "${cflags[@]}" "${sanitizers[@]}" -c "$root/runtime/kite.c" -o runtime.sanitized.o
wait "$runtime"
build() {
  "$kite" emit-program "$1.kite" > "$1.c"
  clang "${cflags[@]}" -O2 "$1.c" runtime.o -o "$1"
}
# Failures that print a NUL. The file is made here because git would call it binary.
printf 'test "diff" { expect "a\0b" == "c" }\ntest "bare" { expect "a\0b" }\n' > nul.kite
printf 'fn update(s: Int, a: String) -> Int { if a == "x\0y" { 1 / 0 } else { s.then(http.get(a)) } }
test "action" { start(1).send("x\0y") }
test "effect" {
  let app = start(1)
  app.send("a\0b")
  app.expect_effect(http.get("a\0c"))
}
test "failure" {
  let app = start(1)
  app.send("x\0y")
  app.expect_failure("x\0y")
  app.expect_failure("\0z")
}\n' > app-nul.kite
# Swift reads a carriage return and a newline as one character, which prints as it is.
printf 'fn update(s: Int, a: String) -> Int { if a == "go" { s.then(http.get("/a\r\\nb")) } else { 1 / 0 } }
test "action" { start(1).send("x\r\\ny") }
test "search" {
  let app = start(1)
  app.send("x\r\\ny")
  app.expect_failure("\\\\n")
}
test "effect" { start(1).send("go") }
test "diff" { expect "a\r\\nb" == "c" }
test "value" { expect ["\r\\n", "\r", "\\n\r"] }\n' > crlf.kite
# app.send uses whatever the global name `update` means.
printf 'fn update(s: Int) -> Int { s }\ntest "function" { start(1).send(2) }\n' > update-arity.kite
printf 'enum A { update(Int) }\ntest "case" { start(1).send(2) }\n' > update-case.kite
printf 'enum A { update }\ntest "plain case" { start(1).send(2) }\n' > update-plain.kite
printf 'enum A { update(Int, Int) }\ntest "pair" {\n  let app = start(1)\n  app.send(2)\n  expect app.state\n}\n' > update-pair.kite
small=(nul app-nul crlf update-arity update-case update-plain update-pair)
# One test in language.kite needs a step budget, which compiled programs don't have. This is the
# same file with that test's lines left blank, so every place in it stays the same.
sed '/^test "a runaway update/,/^}/s/.*//' language.kite > language-without-runaway.kite
examples=(algorithms effects language-without-runaway rules todos)
cores=(cart search)
passing=(programs cycles apps rollback "${examples[@]}" "${cores[@]}")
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

for name in failures limits app-failures app-limits language "${small[@]}" "${passing[@]}"; do start build "$name"; done
join

for flags in "--json" "" "--quiet" "--max-failures 0" "--max-failures 3" "--max-failures 1000"; do
  start same failures "$flags"
  start same app-failures "$flags"
done
# The interpreter needs a bigger budget than its default to reach these limits.
INTERPRETER="--max-memory 8000 --max-steps 100000000" start same limits --json
INTERPRETER="--max-memory 8000 --max-steps 100000000 --max-update-steps 100000000" start same app-limits --json
for name in "${small[@]}"; do start same "$name" --json; done
start same crlf ""
for name in "${passing[@]}"; do
  start same "$name" --json
  start same "$name" ""
done
join
for name in failures limits app-failures app-limits "${small[@]}"; do counts "$name" 0 "$(tests "$name")"; done
for name in programs cycles apps rollback "${cores[@]}"; do counts "$name" "$(tests "$name")" 0; done
# The same numbers as in check.sh, less the runaway test.
counts algorithms 9 0
counts effects 5 0
counts language-without-runaway 8 0
counts rules 3 0
counts todos 3 0
sum() {
  local total=0 name
  for name in "$@"; do total=$((total + $(tests "$name"))); done
  echo "$total"
}
echo "program-check: $(sum failures limits app-failures app-limits "${small[@]}") failing tests report the same messages and places, $(sum app-failures app-limits) of them about an app"
echo "program-check: $(sum programs cycles apps rollback) fixture tests, $(sum "${examples[@]}") tests in the five examples and $(sum "${cores[@]}") in two trial cores pass in both"

# The whole language.kite, with the one failure that the missing step budget causes.
status=0
./language --json > language.actual || status=$?
jq -e --arg message "the next failed update doesn't mention \"ran out of steps\"
+ actual   update(spin) failed and was rolled back: while loop at 164:7 hit its cap of 1000000000 iterations" \
  '.passed == 8 and .failed == 1 and .failures[0].message == $message
    and .failures[0].test == "a runaway update runs out of steps and is rolled back"' language.actual >/dev/null ||
  fail "language.kite should fail only its runaway test, at the loop's cap"
[ "$status" = 1 ] || fail "language exited $status, not 1"
echo "program-check: compiled, the runaway update in language.kite stops at its loop's cap instead of a step budget"

# The generated cases, through both. algocheck.py prints how many passed.
mkdir interpreted compiled
start env ALGO_RUNNER=interpreter python3 "$root/tools/algocheck.py" interpreted/cases.kite 20 42
start env ALGO_RUNNER=compiled python3 "$root/tools/algocheck.py" compiled/cases.kite 20 42
join
echo "program-check: algocheck.py passes through the interpreter and through the compiled program"

# sanitized <name> <leaks>: the same report under the address and undefined behavior sanitizers.
sanitized() {
  local status=0 expected=1
  [ "$(jq .failed "$1--json.actual")" != 0 ] || expected=0
  clang "${cflags[@]}" "${sanitizers[@]}" "$1.c" runtime.sanitized.o -o "$1.sanitized" 2> "$1.link.err" || { cat "$1.link.err" >&2; return 1; }
  ASAN_OPTIONS="detect_leaks=$2" "./$1.sanitized" --json > "$1.sanitized.actual" 2> "$1.sanitized.err" || status=$?
  if [ -s "$1.sanitized.err" ] || ! diff <(untimed "$1--json.actual") <(untimed "$1.sanitized.actual"); then
    head -40 "$1.sanitized.err" >&2
    fail "$1 fails under the sanitizers"
  fi
  [ "$status" = "$expected" ] || fail "$1 exited $status under the sanitizers, not $expected"
}
leaks=1
if [ "$(uname)" = Darwin ]; then
  leaks=0
  echo "program-check: skipped leak detection, which Apple's clang doesn't support"
fi
clean=(algorithms programs rules apps todos "${cores[@]}")
for name in "${clean[@]}"; do start sanitized "$name" "$leaks"; done
# A trap leaves what its test or its update held, and a lambda that reaches itself is never freed.
leaky=(failures app-failures cycles rollback effects language-without-runaway "${small[@]}")
for name in "${leaky[@]}"; do start sanitized "$name" 0; done
join
wait "$random" || fail "a step above failed"
echo "program-check: the sanitizers found nothing in ${clean[*]} (leaks=$leaks)"
echo "program-check: the sanitizers found nothing in ${leaky[*]} (leaks=0)"
echo "program-check: randomcheck.py, $(cat random.txt)"

# refuses <place> <message> <source>: emit-program fails with the message and prints no C.
refuses() {
  local status=0
  echo "$3" > refused.kite
  "$kite" emit-program refused.kite > refused.c 2> refused.err || status=$?
  if [ "$status" != 1 ] || [ -s refused.c ] || ! grep -Fq ":$1: error: $2" refused.err; then
    cat refused.err >&2
    fail "emit-program should refuse this at $1 with '$2', but exited $status: $3"
  fi
}
refuses 1:12 "unknown name 'nope'" 'test "x" { nope }'
refuses 1:14 "expected an expression but found '}'" 'test "x" { ( }'
# A compiled program refuses flags it doesn't have, and nothing here wrote to a source file.
for flag in --record --max-steps --max-failures; do
  status=0
  ./failures "$flag" > refused.txt || status=$?
  if [ "$status" != 2 ] || ! grep -q '^usage' refused.txt; then fail "a compiled program should refuse $flag"; fi
done
for file in "$root"/fixtures/*.kite "$root"/examples/*.kite "$trials"/*.kite; do cmp "$file" "$(basename "$file")"; done
echo "program-check: bad files and unknown flags are refused, and no source file changed"
