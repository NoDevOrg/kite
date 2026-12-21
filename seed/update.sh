#!/bin/sh
# Regenerates seed/compiler.c from compiler/*.kite, with only a C compiler.
#
# usage: ./seed/update.sh [kite]
#
# It starts from the committed seed, or from another kite, such as one that tools/kite-at.sh builds from an older
# commit's seed.
# That kite compiles the compiler, the C it prints makes the next kite, and so on until a kite prints the C
# that it was built from. One round finds nothing to do, a change usually takes two, and a change to the C
# that the emitter prints takes three.
set -eu
[ "$#" -le 1 ] || { echo "usage: ./seed/update.sh [kite]" >&2; exit 2; }
root=$(cd "$(dirname "$0")/.." && pwd)
fail() { echo "seed/update.sh: $*" >&2; exit 1; }
old="If the seed is too old for compiler/ or runtime/, build the kite of the last commit whose seed builds, with tools/kite-at.sh <commit> build/kite-old, and run ./seed/update.sh build/kite-old"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
trap 'exit 1' HUP INT TERM

if [ "$#" = 1 ]; then
  [ -f "$1" ] && [ -x "$1" ] || fail "there is no program $1"
  kite=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
else
  cp "$root/seed/compiler.c" "$work/previous.c"
  "$root/build.sh" "$work/kite" "$work/previous.c" > /dev/null || fail "the seed doesn't build. $old"
  kite=$work/kite
fi
"$root/seed/join.sh" "$work"
cd "$work"
round=1
while :; do
  "$kite" emit-program compiler.kite > next.c || fail "round $round can't compile compiler/. $old"
  if [ -f previous.c ] && cmp -s previous.c next.c; then break; fi
  [ "$round" -lt 5 ] || fail "the C still changes after $round rounds, so compiler/ never reproduces itself"
  mv next.c previous.c
  "$root/build.sh" "$work/kite$round" previous.c > /dev/null || fail "the C from round $round doesn't build"
  kite=$work/kite$round
  round=$((round + 1))
done
if cmp -s next.c "$root/seed/compiler.c"; then what="is current"; else
  what="is new"
  cp next.c "$root/seed/compiler.c"
fi
# shellcheck disable=SC2046
set -- $(cksum < next.c)
echo "seed/compiler.c $what after $round round(s): $2 bytes, cksum $1"
