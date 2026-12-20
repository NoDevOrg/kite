// Runs the shared cases through the files the page loads.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { decide } from "./dist/cart.js";

const read = (path) => readFileSync(new URL(path, import.meta.url));
const { instance } = await WebAssembly.instantiate(read("dist/rules.wasm"));
const rows = read("../cases/cases.txt").toString().split("\n").filter((row) => row && !row.startsWith("#"));
assert.ok(rows.length > 0, "cases.txt has no rows");
console.log(`read ${rows.length} cases`);

for (const row of rows) {
  const [name, signedIn, card, lines, items, waiting, blocked, label, disabled] = row.split(" ");
  test(name, () => {
    const cart = {
      signedIn: signedIn === "true",
      card: card === "none" ? null : card,
      lines: lines === "-" ? [] : lines.split(",").map((line) => {
        const [quantity, stock] = line.split(":");
        return { quantity: BigInt(quantity), stock };
      }),
    };
    assert.deepEqual(decide(instance.exports, cart), {
      total: { items: BigInt(items), waiting: BigInt(waiting), blocked: blocked === "true" },
      button: { label, disabled: disabled === "true" },
    });
  });
}
