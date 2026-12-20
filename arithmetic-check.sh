#!/usr/bin/env bash
# Calls compiled arithmetic from C and from Node (Wasm), up to the first sum that overflows.
#
# usage: [KITE=<kite>] [CC=<compiler>] ./arithmetic-check.sh
#
# KITE is the kite to check. Without it the script builds build/kite from the seed.
set -euo pipefail
cd "$(dirname "$0")"
# Put the tools pinned in mise.toml on PATH. The script changes directory later.
eval "$(mise env -s bash)"
# Without KITE, build kite from the seed first.
[ -n "${KITE:-}" ] || ./build.sh build/kite
kite=$(realpath "${KITE:-build/kite}")
source="$PWD/fixtures/typed/arithmetic.kite"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
ulimit -c 0

"$kite" emit-c "$source" > math.c
"$kite" emit-header "$source" > math.h
cat > main.c <<'C'
#include "math.h"
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>
static void trapped(int sig) { (void)sig; _exit(42); }
int main(int argc, char **argv) {
  if (argc != 4) return 1;
  signal(SIGILL, trapped);
  signal(SIGTRAP, trapped);
  long long (*ops[])(long long, long long) = {kite_add, kite_sub, kite_neg, kite_chained, kite_lazy};
  printf("%lld\n", ops[atoi(argv[1])](strtoll(argv[2], NULL, 10), strtoll(argv[3], NULL, 10)));
}
C
${CC:-clang} -O2 -std=c11 -Wall -Wextra -Werror main.c math.c -o native
zig cc -target wasm32-freestanding -Oz -nostdlib -Wl,--no-entry \
  -Wl,--export=kite_add -Wl,--export=kite_sub -Wl,--export=kite_neg \
  -Wl,--export=kite_chained -Wl,--export=kite_lazy math.c -o math.wasm
node --input-type=module <<'JS'
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { readFileSync } from "node:fs";
const { instance } = await WebAssembly.instantiate(readFileSync("math.wasm"));
const max = (1n << 63n) - 1n, min = -max - 1n;
for (const [op, a, b, expected] of [
  ["add", max - 1n, 1n, max], ["sub", min + 1n, 1n, min], ["neg", max, 0n, -max],
  ["chained", 2n, 9n, 9n], ["lazy", max, 1n, max],
  ["add", max, 1n], ["add", min, -1n], ["sub", min, 1n], ["sub", max, -1n],
  ["neg", min, 0n], ["chained", 0n, min], ["lazy", min, -1n],
]) {
  const index = ["add", "sub", "neg", "chained", "lazy"].indexOf(op);
  const native = spawnSync("./native", [index, a, b].map(String), { encoding: "utf8" });
  const wasm = () => instance.exports["kite_" + op](a, b);
  if (expected === undefined) {
    assert.throws(wasm, WebAssembly.RuntimeError);
    assert.equal(native.status, 42);
  } else {
    assert.equal(wasm(), expected);
    assert.equal(native.status, 0);
    assert.equal(native.stdout.trim(), String(expected));
  }
}
JS
