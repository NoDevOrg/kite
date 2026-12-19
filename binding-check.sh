#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
# Put the tools pinned in mise.toml on PATH. The script changes directory later.
eval "$(mise env -s bash)"
kite="$PWD/.build/release/kite"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

cat > api.kite <<'KITE'
enum Choice { default, other }
type Request { item: Item, fallback: Int }
type Item { choice: Option<Choice>, amount: Option<Int>, active: Option<Bool> }
fn selectItem(x: Request) -> Int {
  match x.item.choice {
    some(c) -> if c == default && enabled(x.item.active) {
      match x.item.amount { some(n) -> n none -> x.fallback }
    } else { 0 }
    none -> x.fallback
  }
}
type Data { class: Choice, enabled: Bool, amount: Int }
type Underscore { _: Int }
fn underscore() -> Underscore { Underscore { _: 42 } }
fn switch(input: Data) -> Choice {
  if input.enabled && input.amount >= 9007199254740993 { input.class } else { other }
}
fn unpack(x: Data) -> Data { echoData(copy(x)) }
fn copy(x: Data) -> Data {
  match x.class {
    default -> Data { amount: x.amount, class: other, enabled: !x.enabled }
    other -> if x.enabled { x } else { echoData(x) }
  }
}
fn echoData(x: Data) -> Data { x }
fn read(x: Data) -> Int { unpack(x).amount }
fn flag(x: Bool) -> Bool { x }
fn maybe(x: Int, keep: Bool) -> Option<Int> { if keep { some(x) } else { none } }
fn resolve(x: Option<Int>) -> Result<Int, Choice> {
  match x { some(n) -> ok(n) none -> err(other) }
}
fn enabled(x: Option<Bool>) -> Bool { match x { some(b) -> b none -> false } }
fn value(x: Result<Int,Choice>) -> Int {
  match x { ok(n) -> n err(reason) -> if reason == other { 7 } else { 8 } }
}
fn probe(n: Int, keep: Bool) -> Int { value(resolve(maybe(n, enabled(some(keep))))) }
enum Box { empty, full(Int) }
fn box(n: Int) -> Box { full(n) }
fn number(x: Int) -> Int { nested(box(x), 0) }
fn nested(b: Box, x: Int) -> Int {
  match b {
    empty -> 0
    full(x) -> match box(x) { full(y) -> if y == x { x } else { 0 } empty -> 0 }
  }
}
KITE
cp api.kite interpreter.kite
cat >> interpreter.kite <<'KITE'
test "present field" { expect selectItem(Request { item: Item { choice: some(default), amount: some(42), active: some(true) }, fallback: 4 }) == 42 }
test "absent field" { expect selectItem(Request { item: Item { choice: none, amount: none, active: none }, fallback: 4 }) == 4 }
test "nested match" { expect number(9007199254740993) == 9007199254740993 }
test "optional result" { expect probe(42, true) == 42 }
test "error result" { expect probe(42, false) == 7 }
KITE
"$kite" test interpreter.kite --json |
  jq -e '.passed == 5 and .failed == 0 and .snapshots_written == 0' >/dev/null
"$kite" emit-swift api.kite > api.swift
"$kite" emit-ts api.kite > api.ts
"$kite" emit-header api.kite > api.h
"$kite" emit-c api.kite > api.c
if grep -E 'KiteBox|(kite|call)_(nested|box|maybe|resolve|enabled|value)' api.h api.swift api.ts; then exit 1; fi
clang -c api.c -o api.o
cat > main.swift <<'SWIFT'
precondition(call_selectItem(KiteRequest(item: KiteItem(choice: .default, amount: 9007199254740993, active: true), fallback: 4)) == 9007199254740993)
precondition(call_selectItem(KiteRequest(item: KiteItem(choice: nil, amount: nil, active: nil), fallback: 4)) == 4)
precondition(call_underscore().`_` == 42)
let input = KiteData(class: .default, enabled: true, amount: 9007199254740993)
precondition(call_switch(input) == .default)
let output = call_unpack(input)
precondition(output.class == .other && !output.enabled && output.amount == input.amount)
precondition(call_read(input) == input.amount)
precondition(call_flag(true) && !call_flag(false))
precondition(call_probe(.max, true) == Int64.max && call_probe(.min, false) == 7)
precondition(call_number(.min) == Int64.min)
SWIFT
swiftc -warnings-as-errors -import-objc-header api.h api.swift main.swift api.o -o native
./native

cat > caller.ts <<'TS'
import { call_switch } from "./api.js";
export function check(wasm: WebAssembly.Exports) {
  // @ts-expect-error misspelled enum case
  call_switch(wasm, { class: "defualt", enabled: true, amount: 5n });
  return call_switch(wasm, { class: "default", enabled: true, amount: 5n });
}
TS
npm exec --yes --package=typescript@6.0.3 -- tsc --strict --target es2022 --module esnext --moduleResolution bundler --noEmit caller.ts
zig cc -target wasm32-freestanding -nostdlib -Wl,--no-entry \
  -Wl,--export=kiter_0_unpack -Wl,--export=kiter_1_unpack -Wl,--export=kiter_2_unpack -Wl,--export=kite_read \
  -Wl,--export=kite_selectItem -Wl,--export=kite_probe -Wl,--export=kite_switch -Wl,--export=kite_number -Wl,--export=kite_flag api.c -o api.wasm
cat > test.mjs <<'JS'
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { call_selectItem, call_probe, call_switch, call_number, call_flag, call_unpack, call_read } from "./api.ts";
const { instance: { exports: wasm } } = await WebAssembly.instantiate(readFileSync("api.wasm"));
const item = { choice: "default", active: true, amount: 9007199254740993n };
const request = { item, fallback: 4n };
let parents = 0, leaves = 0;
assert.equal(call_selectItem(wasm, { ...request, get item() {
  parents++;
  return { ...item, get choice() { leaves++; assert.equal(call_selectItem(wasm, request), item.amount); return "default"; } };
} }), item.amount);
assert.deepEqual([parents, leaves], [1, 1]);
assert.equal(call_selectItem(wasm, { ...request, item: { choice: null, active: null, amount: null } }), 4n);
for (const invalid of [{ choice: undefined }, { choice: "bogus" }, { amount: 1 }, { amount: 2n ** 63n }, { active: 0 }])
  assert.throws(() => call_selectItem(wasm, { ...request, item: { ...item, ...invalid } }), TypeError);
const input = { class: "default", enabled: true, amount: 9007199254740993n };
assert.deepEqual(call_unpack(wasm, input), { class: "other", enabled: false, amount: input.amount });
assert.equal(call_read(wasm, input), input.amount);
let reads = 0;
const changing = { ...input, get amount() { reads++; return BigInt(reads); } };
assert.equal(call_unpack(wasm, changing).amount, 1n);
assert.equal(reads, 1);
const second = { ...input, class: "other", enabled: false, amount: -(2n ** 63n) };
assert.deepEqual(call_unpack(wasm, second), second);
assert.throws(() => call_unpack({ ...wasm, kiter_1_unpack: undefined }, input), /missing/);
assert.throws(() => call_unpack({ ...wasm, kiter_0_unpack: () => 2 }, input), /invalid enum/);
assert.throws(() => call_unpack({ ...wasm, kiter_1_unpack: () => 2 }, input), /invalid boolean/);
assert.throws(() => call_unpack({ ...wasm, kiter_2_unpack: () => 42 }, input), /bigint/);
assert.equal(call_switch(wasm, input), "default");
assert.equal(call_switch(wasm, { ...input, amount: input.amount - 1n }), "other");
assert.equal(call_number(wasm, -(2n ** 63n)), -(2n ** 63n));
assert.equal(call_probe(wasm, -(2n ** 63n), true), -(2n ** 63n));
assert.equal(call_probe(wasm, 1n, false), 7n);
assert.equal(call_flag(wasm, false), false);
for (const amount of [1, 2n ** 64n + 5n, -(2n ** 63n) - 1n])
  assert.throws(() => call_number(wasm, amount));
for (const enabled of [undefined, "false", 0])
  assert.throws(() => call_switch(wasm, { ...input, enabled }));
assert.throws(() => call_switch(wasm, { ...input, class: "toString" }));
assert.throws(() => call_flag({}, true));
assert.throws(() => call_flag({ kite_flag: () => 2 }, true));
assert.throws(() => call_switch({ kite_switch: () => -1 }, input));
assert.throws(() => call_switch({ kite_switch: () => 2 }, input));
JS
node test.mjs
