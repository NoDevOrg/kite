#!/usr/bin/env bash
# Builds the kite CLI from this checkout and copies it to $PREFIX/bin.
# PREFIX defaults to ~/.local. Needs Swift 6.2 or later.
set -euo pipefail
cd "$(dirname "$0")"
prefix="${PREFIX:-$HOME/.local}"

swift build -c release
mkdir -p "$prefix/bin"
install -m 755 .build/release/kite "$prefix/bin/kite"
echo "installed $prefix/bin/kite"

case ":$PATH:" in
  *":$prefix/bin:"*) ;;
  *) echo "$prefix/bin is not on your PATH. Add it to run kite by name." ;;
esac
