#!/bin/sh
# Builds kite from the committed seed and checks it, with a C compiler and a shell. It uses no Swift, no
# mise and no jq. The last step also needs Python 3, and says so when it is missing.
#
# usage: ./seed-check.sh [--no-swift]
#
# CC and CFLAGS choose the compiler and add flags. With --no-swift it first fails if the machine has a Swift.
set -eu
fail() { echo "seed-check: $*" >&2; exit 1; }
case "$#:${1:-}" in
  0:) ;;
  1:--no-swift)
    found=
    for name in swift swiftc; do
      if at=$(command -v "$name"); then
        echo "seed-check: $name is on the PATH, at $at"
        found=1
      else
        echo "seed-check: no $name on the PATH"
      fi
    done
    [ -z "$found" ] || fail "this has to run on a machine without Swift"
    found=$(find / \( -path /proc -o -path /sys \) -prune -o \( -name swift -o -name swiftc -o -name swift-frontend \) \
      ! -type d -perm -u+x -print) || fail "can't search the whole file system for Swift"
    [ -z "$found" ] || fail "this has to run on a machine without Swift, which is at" $found
    echo "seed-check: no program named swift, swiftc or swift-frontend in any folder either"
    ;;
  *) echo "usage: ./seed-check.sh [--no-swift]" >&2; exit 2 ;;
esac

root=$(cd "$(dirname "$0")" && pwd)
work=$(mktemp -d)
watching=
trap '[ -z "$watching" ] || kill "$watching" 2> /dev/null; rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM
CC=${CC:-cc}
CFLAGS="-O2 -Wall -Wextra -Werror ${CFLAGS:-}"
export CC CFLAGS
kite=$work/kite

# Independent steps run side by side. `join` waits for all of them and fails if any did.
jobs=
start() { "$@" & jobs="$jobs $!"; }
join() {
  status=0
  for job in $jobs; do wait "$job" || status=1; done
  jobs=
  [ "$status" = 0 ] || fail "a step above failed"
}

# The seed is what its own kite prints for compiler/ as it is now.
update="After a change to compiler/, run ./seed/update.sh and commit seed/compiler.c. If the seed is too old for that, build the Swift kite and run ./seed/update.sh .build/release/kite"
began=$(date +%s)
"$root/build.sh" "$kite" || fail "the seed doesn't build. $update"
echo "seed-check: that took $(($(date +%s) - began)) s"
"$root/seed/join.sh" "$work"
cd "$work"
"$kite" emit-program compiler.kite > second.c || fail "the kite from the seed can't compile compiler/. $update"
cmp "$root/seed/compiler.c" second.c || fail "seed/compiler.c is stale or was edited. $update"
fixed_point() {
  "$root/build.sh" "$work/second" second.c > /dev/null || fail "the C that the seed's kite prints doesn't build"
  ./second emit-program compiler.kite > third.c || fail "the second kite can't compile compiler/"
  cmp "$root/seed/compiler.c" third.c || fail "the second kite prints other C than the seed"
  # shellcheck disable=SC2046
  set -- $(cksum < third.c)
  echo "seed-check: the seed is a fixed point: $2 bytes, cksum $1, from the kite it builds and from the one that kite builds"
}

# Every .kite file in the checkout. The seven with errors continue another file. Change the numbers when you
# add or remove a file.
files=37 clean=30 errors=525
check_files() {
  (cd "$root" && find . \( -name .git -o -name .build -o -name build \) -prune -o -name '*.kite' -type f -print) > files.txt
  seen=0 good=0 bad=0
  while IFS= read -r file; do
    status=0
    "$kite" check "$root/$file" > checked.txt || status=$?
    count=$(grep -c ': error: ' checked.txt) || true
    last=$(sed -n '$s/ error(s) in [0-9.]* ms$//p' checked.txt)
    [ "$last" = "$count" ] || fail "kite check $file lists $count error(s) and ends with '$last'"
    [ "$status" = "$((count > 0))" ] || fail "kite check $file found $count error(s) and exited with $status"
    seen=$((seen + 1))
    if [ "$count" = 0 ]; then good=$((good + 1)); else bad=$((bad + count)); fi
  done < files.txt
  [ "$seen $good $bad" = "$files $clean $errors" ] ||
    fail "$seen .kite files, $good of them clean and $bad errors in the others, not $files, $clean and $errors. If that's right, change the numbers in seed-check.sh"
  echo "seed-check: kite check passes on $good of $seen .kite files and finds $bad errors in the other $((seen - good))"
}

# says <status> <stdout> <stderr> <command>: the command has to print and exit with exactly that. The time
# that kite check prints is left out.
said=0
says() {
  wanted=$1 out=$2 err=$3 status=0
  shift 3
  "$@" > said.out 2> said.err || status=$?
  if [ "$status" != "$wanted" ] || [ "$(sed 's/ in [0-9.]* ms$//' said.out)" != "$out" ] || [ "$(cat said.err)" != "$err" ]; then
    cat said.out said.err >&2
    fail "'$*' exited with $status. It should exit with $wanted and print '$out' on stdout and '$err' on stderr"
  fi
  said=$((said + 1))
}
check_messages() {
  echo 'test "x" { "a }' > lexer.kite
  echo 'test "x" { ( }' > parser.kite
  printf 'fn f(a: Int) -> Int { b }\ntest "x" { expect f(1) == nope }\n' > checker.kite
  says 1 "lexer.kite:1:12: error: unterminated string" "" "$kite" check lexer.kite
  says 1 '[
  {
    "col" : 12,
    "file" : "lexer.kite",
    "line" : 1,
    "message" : "unterminated string"
  }
]' "" "$kite" check lexer.kite --json
  says 1 "parser.kite:1:14: error: expected an expression but found '}'" "" "$kite" check parser.kite
  says 1 "checker.kite:1:23: error: unknown name 'b'; did you mean 'a'?
checker.kite:2:27: error: unknown name 'nope'; did you mean 'none'?
2 error(s)" "" "$kite" check checker.kite
  says 1 "" "checker.kite:1:23: error: unknown name 'b'; did you mean 'a'?" "$kite" emit-program checker.kite
  says 1 "" "gone.kite:1:1: error: can't read gone.kite" "$kite" emit-program gone.kite
  echo 'fn f(x: Int) -> Int { 1 * x }' > typed.kite
  for command in emit-c emit-header emit-swift emit-ts; do
    says 1 "" "typed.kite:1:25: error: unsupported operator *" "$kite" "$command" typed.kite
    says 1 "" "gone.kite:1:1: error: can't read gone.kite" "$kite" "$command" gone.kite
  done
  says 2 "" "usage: $kite dump-tokens|dump-ast|emit-program <file.kite>
       $kite emit-c|emit-header|emit-swift|emit-ts <file.kite>
       $kite check <file.kite> [--json]
       $kite test <file.kite> [--json] [--quiet] [--record] [--max-failures N]
       $(printf '%*s' "${#kite}" "")                  [--max-steps N] [--max-update-steps N] [--max-memory MB] [--max-items N]
       $kite watch <file.kite>" "$kite"
  echo "seed-check: $said commands with an error print the message and exit with the status they should"
}

# The typed compiler: what it rejects, calls from C into what it compiles, and the cksum of all that it prints
# for five files. typedcheck.py compares the same output with the Swift build's, and typed-check.sh calls the C,
# the Swift and the TypeScript. Those need Swift or Node.
printed="3390840754 48090"
typed() {
  KITE="$kite" "$root/compiler-check.sh" || fail "compiler-check.sh fails"
  mkdir typed
  for name in arithmetic folds records rules scalars; do
    file=$root/fixtures/typed/$name.kite
    [ "$name" != rules ] || file=$root/examples/rules.kite
    for command in emit-c emit-header emit-swift emit-ts; do
      "$kite" "$command" "$file" > "typed/$name.$command" || fail "kite $command $file fails"
      [ -s "typed/$name.$command" ] || fail "kite $command $file prints nothing"
    done
    cp "typed/$name.emit-c" "typed/$name.c"
    # shellcheck disable=SC2086
    $CC -std=gnu11 $CFLAGS -Wno-tautological-compare -include "typed/$name.emit-header" -c "typed/$name.c" -o typed/object.o ||
      fail "what kite emit-c prints for $file doesn't build with its header"
  done
  sum=$(cat typed/*.emit-* | cksum)
  [ "$sum" = "$printed" ] ||
    fail "the cksum of what the typed compiler prints is $sum, not $printed. If bootstrap-check.sh typed passes and you changed one of the files, change it here"
  echo "seed-check: emit-c, emit-header, emit-swift and emit-ts print what they should for 5 files, with the cksum $sum. The C builds and returns, traps and is rejected as it should"
}

# Programs, each with how many of its tests pass and fail. The same files as in program-check.sh, then the
# compiler. Only a file whose tests should fail has failures, so a program that reports nothing can't pass.
# language.kite has one test for a step budget, which compiled programs don't have.
programs="algorithms 9 0
effects 5 0
language 8 1
rules 3 0
todos 3 0
programs 35 0
cycles 2 0
apps 11 0
rollback 7 0
failures 0 293
interpreter 21 414
limits 0 5
app-failures 0 48
app-limits 0 1
nul 0 2
app-nul 0 3
crlf 0 5
update-arity 0 1
update-case 0 1
update-plain 0 1
update-pair 0 1
cart 9 0
search 6 0
compiler 62 0"
# The cksum of all the reports without their times. program-check.sh compares the same reports with the
# interpreter's. This one says that they don't depend on the C compiler, the C library or the host.
reports="2369560478 145504"
number() { sed -n "s/^  \"$2\" : \([0-9]*\),\$/\1/p" "$1.${3:-json}"; }
program() {
  "$kite" emit-program "$1.kite" > "$1.c" || fail "kite can't compile $1.kite"
  # shellcheck disable=SC2086
  $CC -std=gnu11 $CFLAGS -pthread -I "$root/runtime" "$1.c" runtime.o -o "$1.run" || fail "the C for $1.kite doesn't build"
  status=0
  "./$1.run" --json > "$1.json" || status=$?
  [ "$(number "$1" passed) $(number "$1" failed)" = "$2 $3" ] ||
    fail "$1.kite has $(number "$1" passed) passed and $(number "$1" failed) failed, not $2 and $3"
  [ "$status" = "$(($3 > 0))" ] || fail "$1.kite exited with $status"
  tested "$1" "$status"
}
# The seed's kite interprets the same tests and has to print what the compiled program does. Two programs have a
# test for a step budget, which compiled programs don't have. Their counts and the cksum of their reports are here.
budgets="language 9 0 3407789353 113
app-limits 0 1 619867006 500"
tested() {
  interpreted=0
  "$kite" test "$1.kite" --json > "$1.tested" 2> "$1.err" || interpreted=$?
  grep -v '^  "milliseconds" : ' "$1.json" > "$1.wanted"
  grep -v '^  "milliseconds" : ' "$1.tested" > "$1.untimed" || true
  wanted=$2
  budget=$(echo "$budgets" | sed -n "s/^$1 //p")
  if [ -n "$budget" ]; then
    # shellcheck disable=SC2086
    set -- "$1" $budget
    wanted=$(($3 > 0))
    found="$(number "$1" passed tested) $(number "$1" failed tested) $(cksum < "$1.untimed")"
    [ "$found" = "$2 $3 $4 $5" ] || fail "kite test $1.kite has the counts and cksum '$found', not '$2 $3 $4 $5'"
  else
    cmp "$1.wanted" "$1.untimed" || fail "kite test $1.kite and the compiled program print different reports"
  fi
  [ "$interpreted" = "$wanted" ] && [ ! -s "$1.err" ] || fail "kite test $1.kite exited with $interpreted, not $wanted: $(cat "$1.err")"
}
# What --record does to a file, byte by byte. The names and places in the report are pinned too.
record() {
  mkdir recorded
  cat > recorded/wanted.kite <<'END'
// é
type P { name: String, items: List<Int> }
enum A { add(Int), got(Int) }
fn update(s: Int, a: A) -> Next<Int, A> {
  match a { add(n) -> (s + n).then(http.get("/a", on: got)), got(n) -> s / n }
}
test "values" {
  expect "é \"q\" \\ \n \t" + "" == "é \"q\" \\ \n \t" expect 1 + 1 == 2 expect [some(1), none] == [some(1), none]
  expect range(0, 3).map(i -> P { name: "long enough to wrap", items: [i] }) == [
    P { name: "long enough to wrap", items: [0] },
    P { name: "long enough to wrap", items: [1] },
    P { name: "long enough to wrap", items: [2] },
  ]
}
test "an app" {
  let app = start(1)
  app.send(add(2))
  expect app.state == 3
  app.expect_effect(http.get("/a"))
  app.respond(0)
  app.expect_failure("division by zero")
  expect app.state == 3
}
test "fails" { for i in [1, 2] { expect i == 1 } }
END
  # The last line has no newline at its end.
  printf 'test "last" { expect 5 == 5 }' >> recorded/wanted.kite
  sed -e 's/^  expect "\(.*\)" + "" == ".*" expect 1 + 1 == 2 expect \(.*\) == .*/  expect "\1" + "" expect 1 + 1 == 33333 expect \2/' \
    -e 's/^\(  expect range.*)\) == \[$/\1/' -e '/^    P {/d' -e '/^  \]$/d' -e 's/^\(  expect app.state\) == 3/\1/' \
    -e 's/expect i == 1 }/expect i }/' -e 's/expect 5 == 5/expect 5 == 4/' recorded/wanted.kite > recorded/a.kite
  # Some versions of sed add the newline.
  text=$(cat recorded/a.kite)
  printf '%s' "$text" > recorded/a.kite
  cp recorded/a.kite recorded/before.kite
  : > recorded/older
  status=0
  "$kite" test recorded/a.kite > recorded/out || status=$?
  [ "$status" = 1 ] && cmp recorded/a.kite recorded/before.kite || fail "kite test without --record exited with $status, or changed the file"
  [ -z "$(find recorded -name a.kite -newer recorded/older)" ] || fail "kite test without --record wrote to the file"
  status=0
  "$kite" test recorded/a.kite --record > recorded/out 2> recorded/err || status=$?
  [ "$status" = 1 ] && [ ! -s recorded/err ] || fail "kite test --record exited with $status: $(cat recorded/out recorded/err)"
  cmp recorded/a.kite recorded/wanted.kite || fail "kite test --record wrote other text"
  cat > recorded/report <<'END'
ok    values
ok    an app
ok    last
FAIL  fails  (recorded/a.kite:20:34)
      expect i gives different values, and --record can write only one
        first: 1
        now:   2
wrote 8 snapshot(s) into recorded/a.kite
3 passed, 1 failed
END
  sed 's/ in [0-9.]* ms$//' recorded/out | cmp recorded/report - || fail "kite test --record reports: $(cat recorded/out)"
  "$kite" test recorded/a.kite --record > recorded/out || true
  cmp recorded/a.kite recorded/wanted.kite || fail "a second kite test --record wrote again"
  ! grep -q wrote recorded/out || fail "a second kite test --record says that it wrote"
  [ "$(ls -A recorded | sort | tr '\n' ' ')" = "a.kite before.kite err older out report wanted.kite " ] || fail "kite test --record left a file: $(ls -A recorded)"
  echo "seed-check: kite test --record writes 8 values into a file, as it should to the byte, and nothing the second time. Without it the file stays"
}
# awaits <count> <text>: waits until watch has ended that many reports, and the last one has the text.
awaits() {
  waited=0
  until [ "$(grep -c ' failed in ' watched/out)" -ge "$1" ]; do
    kill -0 "$watching" 2> /dev/null || fail "kite watch ended by itself"
    waited=$((waited + 1))
    [ "$waited" -le 60 ] || fail "kite watch gave no report $1 in 60 s: $(cat watched/out)"
    sleep 1
  done
  [ "$(grep -c ' failed in ' watched/out)" = "$1" ] && tail -n 2 watched/out | grep -q "$2" || fail "report $1 of kite watch should have '$2': $(cat watched/out)"
}
watch() {
  mkdir watched
  echo 'test "first" { expect 1 == 1 }' > watched/a.kite
  "$kite" watch watched/a.kite > watched/out 2>&1 &
  watching=$!
  awaits 1 '^ok    first$'
  # An editor's write can show in two steps. A rename can't, so the number of reports is sure.
  echo 'test "second" { expect 2 }' > watched/b.kite
  mv watched/b.kite watched/a.kite
  awaits 2 '^0 passed, 1 failed in '
  echo 'test "third" { expect 3 == 3 }' > watched/b.kite
  mv watched/b.kite watched/a.kite
  awaits 3 '^ok    third$'
  kill "$watching"
  wait "$watching" 2> /dev/null || true
  watching=
  echo "seed-check: kite watch runs the tests at its start and after each of two changes"
}
cp "$root"/fixtures/*.kite "$root"/examples/*.kite "$root"/trials/2026-12-08-fresh-agent/cores-after-docs/*.kite .
"$root/tools/small-programs.sh" .
# shellcheck disable=SC2086
$CC -std=gnu11 $CFLAGS -pthread -I "$root/runtime" -c "$root/runtime/kite.c" -o runtime.o

start fixed_point
start check_files
start check_messages
start typed
start record
passed=0 failed=0 names=
while read -r name p f; do
  start program "$name" "$p" "$f"
  passed=$((passed + p)) failed=$((failed + f)) names="$names $name"
done <<END
$programs
END
join
sum=$(for name in $names; do grep -v '^  "milliseconds" : ' "$name.json"; done | cksum)
[ "$sum" = "$reports" ] ||
  fail "the cksum of the reports is $sum, not $reports. If program-check.sh passes and you changed a test or a message, change it in seed-check.sh"
set -- $names
echo "seed-check: $# programs built with the seed's kite have $passed tests that pass and $failed that fail, as they should, and their reports have the cksum $sum"
pinned=$(echo "$budgets" | wc -l | tr -d ' ')
echo "seed-check: kite test gives the same reports as $(($# - pinned)) of those programs, and its own pinned reports for the $pinned with a test for a step budget"
# This one runs in the main shell, whose trap stops what it started.
watch

if command -v python3 > /dev/null; then
  KITE="$kite" ALGO_RUNNER=compiled PYTHONDONTWRITEBYTECODE=1 python3 "$root/tools/algocheck.py" cases.kite 20 42 > cases.txt || { cat cases.txt >&2; fail "algocheck.py fails"; }
  grep -q '^789 passed, 0 failed ' cases.txt || { cat cases.txt >&2; fail "algocheck.py should pass 789 tests"; }
  echo "seed-check: algocheck.py passes 789 tests compiled with the seed's kite"
  KITE="$kite" ALGO_RUNNER=interpreter PYTHONDONTWRITEBYTECODE=1 python3 "$root/tools/algocheck.py" cases.kite 20 42 > cases.txt || { cat cases.txt >&2; fail "algocheck.py fails with kite test"; }
  grep -q '^789 passed, 0 failed ' cases.txt || { cat cases.txt >&2; fail "algocheck.py should pass 789 tests with kite test"; }
  echo "seed-check: algocheck.py passes 789 tests with the seed's kite test"
else
  echo "seed-check: skipped algocheck.py, because there is no python3"
fi
