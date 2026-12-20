#!/bin/sh
# Builds the kite CLI from the committed seed and copies it to $PREFIX/bin.
#
# usage: [PREFIX=<folder>] [CC=<compiler>] ./install.sh
#
# PREFIX defaults to ~/.local. It needs a C compiler (GCC or Clang), a shell and a libc with pthreads, as build.sh
# says. CC and CFLAGS go to build.sh.
set -eu
[ "$#" -eq 0 ] || { echo "usage: ./install.sh" >&2; exit 2; }
root=$(cd "$(dirname "$0")" && pwd)
prefix=${PREFIX:-$HOME/.local}
work=$(mktemp -d)
staged=
trap 'rm -rf "$work"; [ -z "$staged" ] || rm -f -- "$staged"' EXIT
trap 'exit 1' HUP INT TERM

"$root/build.sh" "$work/kite"
mkdir -p "$prefix/bin"
# Copy next to the old kite and rename, so a kite that is running isn't overwritten in place.
staged=$(mktemp "$prefix/bin/.kite.XXXXXX")
cp "$work/kite" "$staged"
chmod 755 "$staged"
mv -f "$staged" "$prefix/bin/kite"
echo "installed $prefix/bin/kite"

case ":$PATH:" in
  *":$prefix/bin:"*) ;;
  *) echo "$prefix/bin is not on your PATH. Add it to run kite by name." ;;
esac
