#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# Put the tools pinned in mise.toml on PATH. The script changes directory later.
eval "$(mise env -s bash)"
kite="$PWD/.build/release/kite"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
cat > folds.kite <<'KITE'
enum Sign { plusSign, minusSign }
type Row { amount: Int, active: Bool, sign: Sign }
type Stats { total: Int, seen: Bool }
fn stats(xs: List<Row>) -> Stats {
  xs.fold(Stats { total: 0, seen: false }, (a,x) -> Stats {
    total: if !x.active { a.total } else if x.sign == plusSign { a.total + x.amount } else { a.total - x.amount },
    seen: a.seen || x.active
  })
}
fn scan(start: Int, xs: List<Int>, plus: Bool) -> Int {
  xs.fold(start, (a, x) -> if plus { a + x } else { x - a })
}
fn shadow(xs: List<Int>, a: Int) -> Int { xs.fold(a, (a, x) -> a + x) - a }
fn ignore(xs: List<Int>) -> Int { xs.fold(8, (a, x) -> a) }
fn nested(xs: List<Int>) -> Int { xs.fold(0, (a, x) -> xs.fold(a, (b, y) -> b + x)) }
KITE
cp folds.kite tests.kite
cat >>tests.kite <<'KITE'
test "empty" { expect scan(7, [], false) == 7 }
test "order" { expect scan(7, [2, 4, 8], false) == -1 }
test "shadow" { expect shadow([1, 3], 5) == 4 }
test "nested" { expect nested([2, 3]) == 10 }
KITE
"$kite" test tests.kite --json | jq -e '.passed == 4 and .failed == 0 and .snapshots_written == 0' >/dev/null
"$kite" emit-c folds.kite > folds.c
"$kite" emit-header folds.kite > folds.h
"$kite" emit-swift folds.kite > folds.swift
"$kite" emit-ts folds.kite > folds.ts
cat >main.swift <<'SWIFT'
let stats = call_stats([KiteRow(amount: 5, active: true, sign: .plusSign),
                        KiteRow(amount: 2, active: true, sign: .minusSign)])
precondition(stats.total == 3 && stats.seen && !call_stats([]).seen)
precondition(call_scan(7, [], false) == 7)
precondition(call_scan(7, [2, 4, 8], false) == -1)
precondition(call_scan(0, [.min, .max], true) == -1)
precondition(call_shadow([1, 3], 5) == 4)
precondition(call_ignore([3]) == 8)
precondition(call_nested([2, 3]) == 10)
SWIFT
clang -O2 -Wall -Wextra -Werror -include folds.h -c folds.c
swiftc -import-objc-header folds.h folds.swift main.swift folds.o -o native
./native
zig cc -target wasm32-freestanding -Oz -s -nostdlib -Wl,--no-entry \
  -Wl,--export=__heap_base -Wl,--export=kite_scan -Wl,--export=kite_shadow \
  -Wl,--export=kiter_0_stats -Wl,--export=kiter_1_stats -Wl,--export=kite_ignore -Wl,--export=kite_nested folds.c -o folds.wasm
cat >caller.ts <<'TS'
import { call_scan } from "./folds.js";
export function sum(w: WebAssembly.Exports, xs: readonly bigint[]): bigint {
  return call_scan(w, 0n, xs, true);
}
TS
npm exec --yes --package=typescript@6.0.3 -- tsc --strict --target es2022 --module esnext caller.ts
node --input-type=module <<'JS'
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { call_stats, call_scan, call_shadow, call_ignore, call_nested } from "./folds.js";
const { instance: { exports: w } } = await WebAssembly.instantiate(readFileSync("folds.wasm"));
import { sum as checkedSum } from "./caller.js";
const sum = xs => checkedSum(w, xs);
assert.equal(call_scan(w, 7n, [], false), 7n);
assert.equal(call_scan(w, 7n, [2n, 4n, 8n], false), -1n);
assert.equal(sum([-(1n << 63n), (1n << 63n) - 1n]), -1n);
assert.equal(call_shadow(w, [1n, 3n], 5n), 4n);
assert.equal(call_ignore(w, [3n]), 8n);
assert.equal(call_nested(w, [2n, 3n]), 10n);
const row = { amount: 5n, active: true, sign: "plusSign" };
let fields = 0;
const second = { ...row, sign: "minusSign", get amount() { fields++; return sum([1n, 1n]); } };
assert.deepEqual(call_stats(w, [row, second]), { total: 3n, seen: true });
assert.equal(fields, 1);
for (const bad of [null, {}, [row,,row], [{...row, active: 1}], [{...row, sign: "toString"}], [{...row, amount: 1n << 63n}]])
  assert.throws(() => call_stats(w, bad), TypeError);
let writes = 0;
const counted = { ...w, get memory() { writes++; return w.memory; } };
assert.deepEqual(call_stats(counted, Array(20000).fill(row)), { total: 100000n, seen: true });
assert.equal(writes, 1);
assert.deepEqual(call_stats(w, []), { total: 0n, seen: false });
const before = w.memory.buffer.byteLength;
assert.equal(sum(Array(80000).fill(1n)), 80000n);
assert.ok(w.memory.buffer.byteLength > before);
assert.equal(sum([9n]), 9n);
let reads = 0;
const input = [4n, 0n];
Object.defineProperty(input, 1, { get() { reads++; return sum([8n, 2n]); } });
assert.equal(sum(input), 14n);
assert.equal(reads, 1);
for (const bad of [{}, [1n,,3n], [2], [1n << 63n]]) assert.throws(() => sum(bad), TypeError);
assert.throws(() => call_scan(w, 0n, [], "false"), TypeError);
assert.throws(() => call_scan({ ...w, __heap_base: new WebAssembly.Global({ value: "i32" }, -1) }, 0n, [], true), RangeError);
for (const key of ["memory", "__heap_base", "kite_scan"])
  assert.throws(() => call_scan({ ...w, [key]: undefined }, 0n, [], true), TypeError);
JS
