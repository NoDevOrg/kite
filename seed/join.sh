#!/bin/sh
# Writes <folder>/compiler.kite, the parts of the compiler as one program. Each part uses only itself and
# the parts before it. The C that kite prints holds the path it was given, so run kite in that folder and
# give it the path `compiler.kite`.
set -eu
[ "$#" = 1 ] || { echo "usage: seed/join.sh <folder>" >&2; exit 2; }
parts=$(cd "$(dirname "$0")/../compiler" && pwd)
cat "$parts/lexer.kite" "$parts/parser.kite" "$parts/checker.kite" "$parts/emitter.kite" \
  "$parts/interpreter.kite" "$parts/typed.kite" > "$1/compiler.kite"
