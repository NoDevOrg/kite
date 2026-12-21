#!/usr/bin/env bash
# Compiles examples/rules.kite and calls it from Swift (native) and Node (Wasm).
#
# usage: [KITE=<kite>] [CC=<compiler>] ./rules-check.sh
#
# KITE is the kite to check. Without it the script builds build/kite from the seed. The caller in Swift runs where
# there is a swiftc, and is skipped with a line that says so where there isn't.
set -euo pipefail
cd "$(dirname "$0")"
if [ "$#" -ne 0 ]; then echo "usage: ./rules-check.sh" >&2; exit 2; fi
# Put the tools pinned in mise.toml on PATH. The script changes directory later.
eval "$(mise env -s bash)"
# Without KITE, build kite from the seed first.
[ -n "${KITE:-}" ] || ./build.sh build/kite
kite=$(realpath "${KITE:-build/kite}")
source="$PWD/examples/rules.kite"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"
"$kite" emit-c "$source" > rules.c
"$kite" emit-header "$source" > rules.h
"$kite" emit-swift "$source" > rules.swift
"$kite" emit-ts "$source" > rules.ts
cat >main.swift <<'SWIFT'
let lines = [
  KiteLine(quantity: 2, stock: .inStock),
  KiteLine(quantity: 3, stock: .backordered),
  KiteLine(quantity: 1, stock: .soldOut),
]
let total = call_summary(lines)
precondition(total.items == 6 && total.waiting == 3 && total.blocked)
precondition(call_room_left(lines, 10) == 4)
precondition(call_room_left([], 10) == 10)
func button(signedIn: Bool = true, card: KiteCard? = .cardValid, items: Int64 = 2, blocked: Bool = false) -> KiteButton {
  call_checkout_button(KiteCheckout(
    buyer: KiteBuyer(signedIn: signedIn, card: card), items: items, blocked: blocked, limit: 10))
}
precondition(button().label == .placeOrder && !button().disabled)
precondition(button(signedIn: false, items: 0).label == .signIn)
precondition(button(items: 0).label == .addItems && button(items: 0).disabled)
precondition(button(blocked: true).label == .removeSoldOut)
precondition(button(items: 11).label == .overLimit)
precondition(button(card: nil).label == .addCard && !button(card: nil).disabled)
precondition(button(card: .cardExpired).label == .updateCard)
SWIFT
${CC:-clang} -O2 -Wall -Wextra -Werror -include rules.h -c rules.c
if command -v swiftc >/dev/null; then
  swiftc -import-objc-header rules.h rules.swift main.swift rules.o -o native
  ./native
else
  echo "rules-check: skipped the Swift caller, because there is no swiftc"
fi
zig cc -target wasm32-freestanding -Oz -s -nostdlib -Wl,--no-entry \
  -Wl,--export=__heap_base -Wl,--export=kite_room_left \
  -Wl,--export=kiter_0_summary -Wl,--export=kiter_1_summary -Wl,--export=kiter_2_summary \
  -Wl,--export=kiter_0_checkout_button -Wl,--export=kiter_1_checkout_button rules.c -o rules.wasm
npm exec --yes --package=typescript@6.0.3 -- tsc --strict --target es2022 --module esnext rules.ts
node --input-type=module <<'JS'
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { call_summary, call_checkout_button, call_room_left } from "./rules.js";
const { instance: { exports: w } } = await WebAssembly.instantiate(readFileSync("rules.wasm"));
const lines = [
  { quantity: 2n, stock: "inStock" },
  { quantity: 3n, stock: "backordered" },
  { quantity: 1n, stock: "soldOut" },
];
assert.deepEqual(call_summary(w, lines), { items: 6n, waiting: 3n, blocked: true });
assert.equal(call_room_left(w, lines, 10n), 4n);
assert.equal(call_room_left(w, [], 10n), 10n);
const button = (change = {}, buyer = {}) => call_checkout_button(w, {
  buyer: { signedIn: true, card: "cardValid", ...buyer }, items: 2n, blocked: false, limit: 10n, ...change,
});
assert.deepEqual(button(), { label: "placeOrder", disabled: false });
assert.deepEqual(button({ items: 0n }, { signedIn: false }), { label: "signIn", disabled: false });
assert.deepEqual(button({ items: 0n }), { label: "addItems", disabled: true });
assert.deepEqual(button({ blocked: true }), { label: "removeSoldOut", disabled: true });
assert.deepEqual(button({ items: 11n }), { label: "overLimit", disabled: true });
assert.deepEqual(button({}, { card: null }), { label: "addCard", disabled: false });
assert.deepEqual(button({}, { card: "cardExpired" }), { label: "updateCard", disabled: false });
assert.throws(() => button({}, { card: "stolen" }), TypeError);
JS
