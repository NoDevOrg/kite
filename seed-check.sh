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
trap 'rm -rf "$work"' EXIT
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

# Every .kite file in the checkout. The six with errors continue another file. Change the numbers when you
# add or remove a file.
files=32 clean=26 errors=489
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
  for command in watch emit-c emit-header emit-swift emit-ts; do
    says 2 "" "kite: $command needs the kite that is built with Swift for now, see README.md" "$kite" "$command" checker.kite
  done
  says 2 "" "usage: $kite dump-tokens|dump-ast|emit-program <file.kite>
       $kite check <file.kite> [--json]
       $kite test <file.kite> [--json] [--quiet] [--max-failures N]
       $(printf '%*s' "${#kite}" "")                  [--max-steps N] [--max-memory MB] [--max-items N]" "$kite"
  echo "seed-check: $said commands with an error print the message and exit with the status they should"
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
compiler 53 0"
# The cksum of all the reports without their times. program-check.sh compares the same reports with the
# interpreter's. This one says that they don't depend on the C compiler, the C library or the host.
reports="2014545822 145504"
number() { sed -n "s/^  \"$2\" : \([0-9]*\),\$/\1/p" "$1.json"; }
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
# The seed's kite interprets the same tests and has to print what the compiled program does. An app core needs
# the kite that is built with Swift for now, and these are the programs with one.
apps=" effects language todos apps rollback failures app-failures app-limits app-nul crlf update-arity update-case update-plain update-pair cart search "
tested() {
  interpreted=0
  "$kite" test "$1.kite" --json > "$1.tested" 2> "$1.err" || interpreted=$?
  case "$apps" in
    *" $1 "*)
      [ "$interpreted" = 2 ] && [ ! -s "$1.tested" ] &&
        [ "$(cat "$1.err")" = "kite: $1.kite uses an app core, and testing that needs the kite that is built with Swift for now, see README.md" ] ||
        fail "kite test $1.kite should refuse its app core, but exited with $interpreted: $(cat "$1.err")" ;;
    *)
      [ "$interpreted" = "$2" ] && [ ! -s "$1.err" ] || fail "kite test $1.kite exited with $interpreted, not $2: $(cat "$1.err")"
      grep -v '^  "milliseconds" : ' "$1.json" > "$1.wanted"
      grep -v '^  "milliseconds" : ' "$1.tested" | cmp "$1.wanted" - || fail "kite test $1.kite and the compiled program print different reports" ;;
  esac
}
cp "$root"/fixtures/*.kite "$root"/examples/*.kite "$root"/trials/2026-12-08-fresh-agent/cores-after-docs/*.kite .
"$root/tools/small-programs.sh" .
# shellcheck disable=SC2086
$CC -std=gnu11 $CFLAGS -pthread -I "$root/runtime" -c "$root/runtime/kite.c" -o runtime.o

start fixed_point
start check_files
start check_messages
passed=0 failed=0 names= run=0 ran=0 refused=0
while read -r name p f; do
  start program "$name" "$p" "$f"
  passed=$((passed + p)) failed=$((failed + f)) names="$names $name"
  case "$apps" in
    *" $name "*) refused=$((refused + 1)) ;;
    *) run=$((run + 1)) ran=$((ran + p + f)) ;;
  esac
done <<END
$programs
END
join
sum=$(for name in $names; do grep -v '^  "milliseconds" : ' "$name.json"; done | cksum)
[ "$sum" = "$reports" ] ||
  fail "the cksum of the reports is $sum, not $reports. If program-check.sh passes and you changed a test or a message, change it in seed-check.sh"
set -- $names
echo "seed-check: $# programs built with the seed's kite have $passed tests that pass and $failed that fail, as they should, and their reports have the cksum $sum"
[ "$run $ran $refused" = "8 544 16" ] || fail "kite test ran $ran tests of $run programs and refused $refused, not 544 of 8 and 16"
echo "seed-check: kite test gives the same reports as $run of those programs, with $ran tests, and refuses the $refused with an app core"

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
