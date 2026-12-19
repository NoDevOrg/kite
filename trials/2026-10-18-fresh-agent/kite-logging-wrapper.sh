#!/bin/sh
# Runs kite and appends the command, exit code and output to kite-log.txt.
DIR="$(cd "$(dirname "$0")" && pwd)"
OUT=$("$DIR/.kite-bin" "$@" 2>&1)
CODE=$?
{ printf '=== %s | kite %s | exit %s\n' "$(date +%H:%M:%S)" "$*" "$CODE"; printf '%s\n' "$OUT"; } >> "$DIR/kite-log.txt"
printf '%s\n' "$OUT"
exit $CODE
