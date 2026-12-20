#!/bin/sh
# Fails if this machine has a Swift: a swift or swiftc on the PATH, or a program or link named swift, swiftc or
# swift-frontend anywhere in the file system. That includes folders that GitHub mounts into a container, such as its
# tool cache. It also fails when it can't search part of the file system. The Linux jobs in CI run it, to show that
# their checks need no Swift.
#
# usage: tools/no-swift.sh
set -eu
[ "$#" -eq 0 ] || { echo "usage: tools/no-swift.sh" >&2; exit 2; }
fail() { echo "no-swift: $*" >&2; exit 1; }
found=
for name in swift swiftc; do
  if at=$(command -v "$name"); then
    echo "no-swift: $name is on the PATH, at $at"
    found=1
  else
    echo "no-swift: no $name on the PATH"
  fi
done
[ -z "$found" ] || fail "this has to run on a machine without Swift"
found=$(find / \( -path /proc -o -path /sys \) -prune -o \( -name swift -o -name swiftc -o -name swift-frontend \) \
  ! -type d -perm -u+x -print) || fail "can't search the whole file system for Swift"
# The list is of paths, one to a word.
# shellcheck disable=SC2086
[ -z "$found" ] || fail "this has to run on a machine without Swift, which is at" $found
echo "no-swift: no program named swift, swiftc or swift-frontend in any folder either"
