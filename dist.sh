#!/usr/bin/env bash
# Builds the release archives of kite from the seed with the Zig that mise.toml pins, and writes SHA256SUMS.
#
# usage: ./dist.sh [folder]
#
# The folder is dist/ unless you name another one. It gets one .tar.gz per target and SHA256SUMS:
#   kite-<version>-macos-arm64, -macos-x86_64, -linux-arm64 and -linux-x86_64 (static, with musl) hold `kite`,
#   kite-<version>-wasm holds kite.wasm and kite.mjs, which runs it with Node's WASI.
# TARGETS has the targets to build, separated by spaces, and is all five unless you set it.
# Every archive also holds the LICENSE. VERSION names the archives and is `git describe` unless you set it.
# SOURCE_DATE_EPOCH sets the time of the files in the archives and is the time of the last commit unless you
# set it. The same sources, version and time give the same archives, byte for byte. It needs GNU tar. On
# macOS that is `brew install gnu-tar`, which installs gtar.
set -euo pipefail
folder="${1:-dist}"
mkdir -p "$folder"
folder=$(cd "$folder" && pwd)
cd "$(dirname "$0")"
eval "$(mise env -s bash)"
root="$PWD"
fail() { echo "dist: $*" >&2; exit 1; }

version="${VERSION:-$(git describe --tags --always 2>/dev/null || echo dev)}"
epoch="${SOURCE_DATE_EPOCH:-$(git log -1 --format=%ct 2>/dev/null || echo 0)}"
tar=tar
command -v gtar >/dev/null && tar=gtar
"$tar" --version 2>&1 | grep -q 'GNU tar' || fail "this needs GNU tar"
case "$version" in *[!A-Za-z0-9._-]* | "") fail "the version '$version' has characters that a file name shouldn't" ;; esac

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
rm -f "$folder"/kite-*.tar.gz "$folder/SHA256SUMS"

# Stripped, and with the same warnings as cross-check.sh, which are errors here.
flags="-O2 -s -Wall -Wextra -Werror"
# build <name> <zig target> [CC options]
build() {
  local name="$1" target="$2" extra="${3:-}" binary=kite
  local stem="kite-$version-$name" stage="$work/$1"
  mkdir -p "$stage/$stem"
  if [ "$name" = wasm ]; then
    # The stack of the program is in the memory of the module, which the linker sizes. The runtime reads its
    # size, so any size works. 64 MB is room for the 100000 calls that a program may nest.
    CC="zig cc -target $target $extra" CFLAGS="$flags -Wl,-z,stack-size=67108864" \
      EXTRA="$root/runtime/wasm-setjmp.c" ./build.sh "$stage/$stem/kite.wasm" > "$stage.log"
    cp tools/kite-wasm.mjs "$stage/$stem/kite.mjs"
    binary=kite.wasm
  else
    CC="zig cc -target $target" CFLAGS="$flags" ./build.sh "$stage/$stem/kite" > "$stage.log"
  fi
  cp LICENSE "$stage/$stem/LICENSE"
  find "$stage/$stem" -type f -exec chmod 644 {} +
  chmod 755 "$stage/$stem/kite" 2>/dev/null || true
  # Sorted names and no owner keep the archive the same wherever it is made. gzip -n leaves out the name and time.
  "$tar" --sort=name --mtime="@$epoch" --owner=0 --group=0 --numeric-owner -C "$stage" -cf - "$stem" |
    gzip -n -9 > "$folder/$stem.tar.gz"
  echo "dist: built $stem.tar.gz, $(($(wc -c < "$folder/$stem.tar.gz"))) bytes, $binary $(($(wc -c < "$stage/$stem/$binary"))) bytes"
}

jobs=()
# A target that is named twice is built once.
for name in $(printf '%s\n' ${TARGETS:-macos-arm64 macos-x86_64 linux-arm64 linux-x86_64 wasm} | sort -u); do
  case "$name" in
    macos-arm64) build "$name" aarch64-macos & ;;
    macos-x86_64) build "$name" x86_64-macos & ;;
    linux-arm64) build "$name" aarch64-linux-musl & ;;
    linux-x86_64) build "$name" x86_64-linux-musl & ;;
    wasm) build "$name" wasm32-wasi "-mexception-handling -mllvm -wasm-enable-sjlj" & ;;
    *) fail "there is no target '$name'" ;;
  esac
  jobs+=($!)
done
status=0
for job in "${jobs[@]}"; do wait "$job" || status=1; done
if [ "$status" != 0 ]; then
  cat "$work"/*.log >&2
  fail "a build above failed"
fi

cd "$folder"
if command -v sha256sum >/dev/null; then sha256sum kite-*.tar.gz > SHA256SUMS; else shasum -a 256 kite-*.tar.gz > SHA256SUMS; fi
echo "dist: wrote $(wc -l < SHA256SUMS | tr -d ' ') archives and SHA256SUMS to $folder"
