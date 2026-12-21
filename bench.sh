#!/bin/sh
# Times `kite test` and compiled programs on the files in fixtures/bench and on the compiler's own tests.
#
# usage: ./bench.sh [kite]
#        ./bench.sh --floor [kite]
#
# It prints the median of three runs of each, in milliseconds. Run it on a quiet machine, before and after a change. The
# kite is build/kite, built from the seed, unless you name another one. CC compiles the programs, with -O2.
#
# `--floor` is the one check here, and CI runs it. It fails if `kite test` takes fewer steps in a second than FLOOR. That is
# far below what the interpreter does, and above what it did when it walked the tree of the source.
set -eu
FLOOR=6000000
floor=
if [ "${1:-}" = --floor ]; then
  floor=yes
  shift
fi
case "$#:${1:-}" in
  0: | 1:[!-]*) ;;
  *) echo "usage: ./bench.sh [--floor] [kite]" >&2; exit 2 ;;
esac
root=$(cd "$(dirname "$0")" && pwd)
fail() { echo "bench: $*" >&2; exit 1; }
if [ "$#" = 1 ]; then
  [ -f "$1" ] && [ -x "$1" ] || fail "there is no program $1"
  kite=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
else
  "$root/build.sh" "$root/build/kite" > /dev/null
  kite=$root/build/kite
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM
# Each file with its number of tests, so that a run that ends early isn't a fast one.
for name in loop collections text app; do cp "$root/fixtures/bench/$name.kite.txt" "$work/$name.kite"; done
"$root/seed/join.sh" "$work"
cd "$work"

# median <tests> <command>: runs it three times and prints the middle time, in milliseconds.
median() {
  tests=$1
  shift
  for _ in 1 2 3; do
    "$@" > report.txt || { cat report.txt >&2; fail "$* fails"; }
    grep -q "^$tests passed, 0 failed in " report.txt || { cat report.txt >&2; fail "$* should pass $tests tests"; }
    sed -n 's/^[0-9]* passed, 0 failed in \([0-9.]*\) ms$/\1/p' report.txt
  done | sort -n > times.txt
  [ "$(wc -l < times.txt)" -eq 3 ] || fail "$* has no time"
  sed -n 2p times.txt
}
# loop.kite takes 11 steps in each of its 3,000,000 rounds, and 9 more. One step less isn't enough for it.
steps=33000009
budget="--max-steps 1000000000 --quiet"

if [ -n "$floor" ]; then
  if "$kite" test loop.kite --quiet --max-steps $((steps - 1)) > /dev/null; then fail "loop.kite takes fewer than $steps steps"; fi
  time=$(median 1 "$kite" test loop.kite --quiet --max-steps $steps)
  speed=$(awk "BEGIN { printf \"%d\", $steps / $time * 1000 }")
  [ "$speed" -ge "$FLOOR" ] || fail "kite test takes $speed steps a second, and it should take at least $FLOOR. ./bench.sh shows more"
  echo "bench: kite test takes at least $FLOOR steps a second"
  exit
fi

printf '%-12s %12s %12s\n' "" "kite test" "compiled"
while read -r name tests; do
  "$kite" emit-program "$name.kite" > "$name.c"
  # shellcheck disable=SC2086
  ${CC:-cc} -std=gnu11 -O2 -pthread -I "$root/runtime" "$name.c" "$root/runtime/kite.c" -o "$name"
  # shellcheck disable=SC2086
  interpreted=$(median "$tests" "$kite" test "$name.kite" $budget)
  compiled=$(median "$tests" "./$name" --quiet)
  printf '%-12s %9.0f ms %9.1f ms\n' "$name" "$interpreted" "$compiled"
done <<END
loop 1
collections 3
text 1
app 1
compiler 62
END
