#!/usr/bin/env bash
# Calls compiled records and optionals from Swift (native), TypeScript and Node (Wasm).
#
# usage: [KITE=<kite>] [CC=<compiler>] ./binding-check.sh
#
# KITE is the kite to check. Without it the script builds build/kite from the seed. The caller in Swift runs where
# there is a swiftc, and is skipped with a line that says so where there isn't.
set -euo pipefail
cd "$(dirname "$0")"
if [ "$#" -ne 0 ]; then echo "usage: ./binding-check.sh" >&2; exit 2; fi
# Put the tools pinned in mise.toml on PATH. The script changes directory later.
eval "$(mise env -s bash)"
# Without KITE, build kite from the seed first.
[ -n "${KITE:-}" ] || ./build.sh build/kite
kite=$(realpath "${KITE:-build/kite}")
source="$PWD/fixtures/typed/records.kite"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

cp "$source" interpreter.kite
cat >> interpreter.kite <<'KITE'
test "present field" { expect selectItem(Request { item: Item { choice: some(default), amount: some(42), active: some(true) }, fallback: 4 }) == 42 }
test "absent field" { expect selectItem(Request { item: Item { choice: none, amount: none, active: none }, fallback: 4 }) == 4 }
test "nested match" { expect number(9007199254740993) == 9007199254740993 }
test "optional result" { expect probe(42, true) == 42 }
test "error result" { expect probe(42, false) == 7 }
KITE
"$kite" test interpreter.kite --json |
  jq -e '.passed == 5 and .failed == 0 and .snapshots_written == 0' >/dev/null
"$kite" emit-swift "$source" > api.swift
"$kite" emit-ts "$source" > api.ts
"$kite" emit-header "$source" > api.h
"$kite" emit-c "$source" > api.c
if grep -E 'KiteBox|(kite|call)_(nested|box|maybe|resolve|enabled|value)' api.h api.swift api.ts; then exit 1; fi
${CC:-clang} -c api.c -o api.o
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
if command -v swiftc >/dev/null; then
  swiftc -warnings-as-errors -import-objc-header api.h api.swift main.swift api.o -o native
  ./native
else
  echo "binding-check: skipped the Swift caller, because there is no swiftc"
fi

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
