#!/bin/sh
# Builds kite from the seed of another commit, to use as the reference when a pin fails:
#
#   tools/kite-at.sh HEAD build/kite-head
#   KITE_REFERENCE=build/kite-head ./bootstrap-check.sh lexer
#
# The checks then print the first line that differs between that build and the driver for each input. It also builds
# the kite for ./seed/update.sh when the committed seed no longer fits runtime/.
#
# usage: tools/kite-at.sh <commit> <output>
set -eu
if [ "$#" != 2 ]; then
  echo "usage: tools/kite-at.sh <commit> <output>" >&2
  exit 2
fi
root=$(cd "$(dirname "$0")/.." && pwd)
case "$2" in
  /*) output=$2 ;;
  *) output=$PWD/$2 ;;
esac
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git -C "$root" archive "$1" build.sh seed compiler/main.c runtime | tar -x -C "$work"
"$work/build.sh" "$output"
