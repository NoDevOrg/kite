#!/usr/bin/env bash
# Writes the C, header and bindings for examples/rules.kite into a folder.
# Every app's build calls this. Set KITE to use a kite that is already built.
set -euo pipefail
[ $# -eq 1 ] || { echo "usage: generate.sh <folder>" >&2; exit 2; }
apps=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$1"
out=$(cd "$1" && pwd)
cd "$apps/../.."
if [ -z "${KITE:-}" ]; then
  swift build -c release
  KITE="$PWD/.build/release/kite"
fi
rule=examples/rules.kite
"$KITE" emit-c "$rule" > "$out/rules.c"
"$KITE" emit-header "$rule" > "$out/rules.h"
"$KITE" emit-swift "$rule" > "$out/rules.swift"
"$KITE" emit-ts "$rule" > "$out/rules.ts"
awk -f "$apps/names.awk" "$out/rules.swift" > "$out/rules_names.h"
echo "generated the checkout rule in $out with $KITE"
