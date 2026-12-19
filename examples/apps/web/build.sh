#!/usr/bin/env bash
# Builds dist/ for index.html. Needs zig and node from the repo's mise.toml.
set -euo pipefail
cd "$(dirname "$0")"
eval "$(mise env -s bash)"
../generate.sh generated
npm exec --yes --package=typescript@6.0.3 -- tsc -p .
# Export every function the generated header declares.
exports=$(sed -nE 's/^.* (kiter?_[A-Za-z0-9_]+)\(.*$/-Wl,--export=\1/p' generated/rules.h)
# shellcheck disable=SC2086 # One flag per export.
zig cc -target wasm32-freestanding -Oz -s -nostdlib -Wl,--no-entry \
  -Wl,--export=__heap_base $exports generated/rules.c -o dist/rules.wasm
