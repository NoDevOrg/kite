#!/usr/bin/env bash
# Cross-compiles kite from the seed with the Zig pinned in mise.toml, and runs the one for this host.
set -euo pipefail
cd "$(dirname "$0")"
eval "$(mise env -s bash)"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
fail() { echo "cross-check: $*" >&2; exit 1; }

# cross <target> <header>: builds for the target and checks the first bytes of the file, which say the
# format and the processor.
cross() {
  local target="$1" header="$2" output="$work/kite-$1" found
  CC="zig cc -target $target" CFLAGS="-O2 -Wall -Wextra -Werror" ./build.sh "$output" > "$output.log" ||
    fail "kite doesn't build for $target"
  # The processor is at byte 18 of an ELF file and at byte 4 of a Mach-O file.
  case "$target" in
    *linux*) found=$({ od -An -tx1 -N4 "$output"; od -An -tx1 -j18 -N2 "$output"; } | tr -d ' \n') ;;
    *) found=$(od -An -tx1 -N8 "$output" | tr -d ' \n') ;;
  esac
  [ "$found" = "$header" ] || fail "the file for $target starts with $found, not $header"
  echo "cross-check: built kite for $target, $(($(wc -c < "$output"))) bytes"
}
jobs=()
cross x86_64-linux-musl 7f454c463e00 & jobs+=($!)
cross aarch64-linux-musl 7f454c46b700 & jobs+=($!)
cross x86_64-macos cffaedfe07000001 & jobs+=($!)
cross aarch64-macos cffaedfe0c000001 & jobs+=($!)
status=0
for job in "${jobs[@]}"; do wait "$job" || status=1; done
[ "$status" = 0 ] || fail "a step above failed"

case "$(uname -sm)" in
  "Linux x86_64") host=x86_64-linux-musl ;;
  "Linux aarch64") host=aarch64-linux-musl ;;
  "Darwin x86_64") host=x86_64-macos ;;
  "Darwin arm64") host=aarch64-macos ;;
  *) fail "no target here is for $(uname -sm)" ;;
esac
./seed/join.sh "$work"
(cd "$work" && "./kite-$host" emit-program compiler.kite) > "$work/out.c" || fail "the kite for $host doesn't run here"
cmp seed/compiler.c "$work/out.c" || fail "the kite for $host doesn't reproduce the seed"
echo "cross-check: the one for $host runs here and reproduces the seed"
