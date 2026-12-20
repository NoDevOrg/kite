#!/bin/sh
# Builds kite from the committed seed. It needs GCC or Clang, a shell, and a libc with pthreads.
#
# usage: ./build.sh [output] [compiler.c]
#
# The output is build/kite unless you name another file. CC is the C compiler and can have arguments, as in
# CC="zig cc -target x86_64-linux-musl". CFLAGS replaces the default, -O2. The second argument is for the
# other scripts, which build kite from C that isn't the seed. EXTRA is more C files for the link, and dist.sh uses
# it for the WebAssembly build.
set -eu
case "$#:${1:-}" in
  [012]:-* | [3-9]:* | ??*:*) echo "usage: ./build.sh [output] [compiler.c]" >&2; exit 2 ;;
esac
root=$(cd "$(dirname "$0")" && pwd)
output=${1:-$root/build/kite}
source=${2:-$root/seed/compiler.c}
CC=${CC:-cc}

mkdir -p "$(dirname "$output")"
# CC and CFLAGS are lists of words.
# shellcheck disable=SC2086
$CC -std=gnu11 ${CFLAGS--O2} -pthread -DKITE_NO_MAIN -I "$root/runtime" \
  "$source" "$root/compiler/main.c" "$root/runtime/kite.c" ${EXTRA-} -o "$output"
# shellcheck disable=SC2086
echo "built $output, $(($(wc -c < "$output"))) bytes, with $($CC --version 2>&1 | sed q)"
