#!/usr/bin/env bash
# Checks the release archives of kite: that two builds give the same bytes, that SHA256SUMS matches the files, what
# the archives hold, and that the binaries that can run here do their work.
#
# usage: ./dist-check.sh [folder]
#
# With no folder it builds the archives twice with dist.sh, the second time from a copy of the sources in another
# folder, and compares them. With a folder it checks the archives that dist.sh wrote there, as the release
# workflow does on each kind of machine. TARGETS has the targets to check, separated by spaces, and is all five
# unless you set it.
#
# The binary for this machine and kite.wasm have to run: `kite check examples/todos.kite`, `kite test
# examples/effects.kite`, and `kite emit-program` of the compiler must print seed/compiler.c byte for byte, as
# cross-check.sh checks. The other binaries are only run if this machine can, and the script says which ones it didn't.
set -euo pipefail
case "$#:${1:-}" in [2-9]:* | ?*:-*) echo "usage: ./dist-check.sh [folder]" >&2; exit 2 ;; esac
folder="${1:-}"
[ -z "$folder" ] || folder=$(cd "$folder" && pwd)
cd "$(dirname "$0")"
eval "$(mise env -s bash)"
root="$PWD"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
fail() { echo "dist-check: $*" >&2; exit 1; }
say() { echo "dist-check: $*"; }

case "$(uname -sm)" in
  "Linux x86_64") host=linux-x86_64 ;;
  "Linux aarch64") host=linux-arm64 ;;
  "Darwin x86_64") host=macos-x86_64 ;;
  "Darwin arm64") host=macos-arm64 ;;
  *) fail "no archive is for $(uname -sm)" ;;
esac
all="macos-arm64 macos-x86_64 linux-arm64 linux-x86_64 wasm"
targets=$(printf '%s\n' ${TARGETS:-$all} | sort -u)
for t in $targets; do
  case " $all " in *" $t "*) ;; *) fail "there is no target '$t'" ;; esac
done
export TARGETS="$targets"

if [ -z "$folder" ]; then
  # A fixed version and time, so that nothing but the sources and the paths can make two builds differ.
  export VERSION=check SOURCE_DATE_EPOCH=1700000000
  ./dist.sh "$work/first" > "$work/first.log" || { cat "$work/first.log" >&2; fail "dist.sh failed"; }
  copy="$work/elsewhere/kite-copy"
  mkdir -p "$copy"
  cp -R build.sh dist.sh compiler runtime seed tools LICENSE mise.toml "$copy"
  (cd "$copy" && MISE_TRUSTED_CONFIG_PATHS="$copy" ./dist.sh "$work/second") > "$work/second.log" ||
    { cat "$work/second.log" >&2; fail "dist.sh failed in a copy of the sources"; }
  diff -r "$work/first" "$work/second" > /dev/null ||
    fail "two builds, one from a copy in another folder, wrote archives that differ: $(cd "$work/first" && for f in *; do cmp -s "$f" "$work/second/$f" || printf '%s ' "$f"; done)"
  say "two builds, the second from a copy in another folder, wrote the same bytes in all $(echo $targets | wc -w | tr -d ' ') archives"
  folder="$work/first"
fi

# The archives are the ones that SHA256SUMS lists, one for each target, and nothing else.
cd "$folder"
[ -f SHA256SUMS ] || fail "there is no SHA256SUMS in $folder"
if command -v sha256sum > /dev/null; then sha256sum -c SHA256SUMS > "$work/sums.log" 2>&1 || { cat "$work/sums.log" >&2; fail "SHA256SUMS doesn't match the archives"; }
else shasum -a 256 -c SHA256SUMS > "$work/sums.log" 2>&1 || { cat "$work/sums.log" >&2; fail "SHA256SUMS doesn't match the archives"; }
fi
listed=$(awk '{print $2}' SHA256SUMS | sort | tr '\n' ' ')
version=$(echo "${listed%% *}" | sed -E 's/^kite-(.*)-(macos|linux|wasm).*$/\1/')
expected=$(for t in $targets; do echo "kite-$version-$t.tar.gz"; done | sort | tr '\n' ' ')
[ "$listed" = "$expected" ] || fail "SHA256SUMS lists $listed, not $expected"
found=$(ls | grep -v '^SHA256SUMS$' | sort | tr '\n' ' ')
[ "$found" = "$expected" ] || fail "the folder holds $found, not $expected"
say "SHA256SUMS matches the $(echo $targets | wc -w | tr -d ' ') archives of version $version"
cd "$root"

# What each archive holds, and the first bytes of the file, which say its format and its processor. The processor
# is at byte 18 of an ELF file and at byte 4 of a Mach-O file.
header() {
  case "$1" in
    linux-*) { od -An -tx1 -N4 "$2"; od -An -tx1 -j18 -N2 "$2"; } | tr -d ' \n' ;;
    *) od -An -tx1 -N8 "$2" | tr -d ' \n' ;;
  esac
}
for t in $targets; do
  stem="kite-$version-$t"
  mkdir -p "$work/x/$t"
  tar -xzf "$folder/$stem.tar.gz" -C "$work/x/$t"
  files=$(cd "$work/x/$t" && find . -type f | LC_ALL=C sort | tr '\n' ' ')
  case "$t" in
    wasm) want="./$stem/LICENSE ./$stem/kite.mjs ./$stem/kite.wasm " ;;
    *) want="./$stem/LICENSE ./$stem/kite " ;;
  esac
  want=$(printf '%s\n' $want | LC_ALL=C sort | tr '\n' ' ')
  [ "$files" = "$want" ] || fail "$stem.tar.gz holds $files, not $want"
  case "$t" in
    macos-arm64) want=cffaedfe0c000001 ;;
    macos-x86_64) want=cffaedfe07000001 ;;
    linux-arm64) want=7f454c46b700 ;;
    linux-x86_64) want=7f454c463e00 ;;
    wasm) want=0061736d01000000 ;;
  esac
  file="$work/x/$t/$stem/kite"
  [ "$t" != wasm ] || file="$file.wasm"
  found=$(header "$t" "$file")
  [ "$found" = "$want" ] || fail "the file for $t starts with $found, not $want"
  [ "$t" = wasm ] || [ -x "$file" ] || fail "the file for $t isn't executable"
done
say "all $(echo $targets | wc -w | tr -d ' ') archives hold the right files, and each file starts as its target says"

# Runs one build on the examples and the compiler. Returns 3 if the machine can't run it, and exits on any other failure.
mkdir "$work/run"
cp examples/todos.kite examples/effects.kite "$work/run"
./seed/join.sh "$work/run"
exercise() {
  local label="$1" status=0 out
  shift
  out=$(cd "$work/run" && "$@" check todos.kite 2>&1) || status=$?
  # 126 is what a shell says for a file it can't execute, as for a processor that isn't this one's.
  if [ "$status" = 126 ] || [ "$status" = 127 ]; then return 3; fi
  [ "$status" = 0 ] || fail "$label: check todos.kite exits $status and says: $out"
  echo "$out" | grep -Eq '^0 error\(s\) in [0-9.]+ ms$' || fail "$label: check todos.kite says: $out"
  out=$(cd "$work/run" && "$@" test effects.kite 2>&1) || fail "$label: test effects.kite exits $? and says: $out"
  echo "$out" | grep -q '^5 passed, 0 failed in ' || fail "$label: test effects.kite says: $(echo "$out" | tail -n 1)"
  (cd "$work/run" && "$@" emit-program compiler.kite) > "$work/run/out.c" || fail "$label: emit-program of the compiler fails"
  cmp -s seed/compiler.c "$work/run/out.c" || fail "$label: emit-program of the compiler doesn't print seed/compiler.c"
  # --record replaces the file through a temporary one, which the WebAssembly build makes in its own way.
  rm -rf "$work/record"
  mkdir "$work/record"
  printf 'test "sum" {\n  expect 1 + 2\n}\n' > "$work/record/sum.kite"
  out=$(cd "$work/record" && "$@" test sum.kite --record 2>&1) || fail "$label: test --record exits $? and says: $out"
  [ "$(cat "$work/record/sum.kite")" = "$(printf 'test "sum" {\n  expect 1 + 2 == 3\n}')" ] ||
    fail "$label: test --record left: $(cat "$work/record/sum.kite")"
  [ "$(ls -A "$work/record")" = sum.kite ] || fail "$label: test --record left other files: $(ls -A "$work/record" | tr '\n' ' ')"
  say "ran $label: check, test, --record and the seed, which it reproduces byte for byte"
}

ran=0
skipped=""
for t in $targets; do
  stem="kite-$version-$t"
  status=0
  case "$t" in
    wasm) exercise "$t" node "$work/x/$t/$stem/kite.mjs" || status=$? ;;
    macos-x86_64)
      # An Apple silicon Mac runs it with Rosetta, if that is installed.
      if [ "$host" = macos-arm64 ]; then exercise "$t" arch -x86_64 "$work/x/$t/$stem/kite" || status=$?; else exercise "$t" "$work/x/$t/$stem/kite" || status=$?; fi ;;
    *) exercise "$t" "$work/x/$t/$stem/kite" || status=$? ;;
  esac
  if [ "$status" = 3 ]; then
    [ "$t" != "$host" ] || fail "the archive for this machine, $host, doesn't run here"
    skipped="$skipped $t"
    say "did not run $t, which this machine can't execute"
  else
    ran=$((ran + 1))
  fi
done
say "ok, $ran of $(echo $targets | wc -w | tr -d ' ') ran here${skipped:+, and$skipped did not}"
