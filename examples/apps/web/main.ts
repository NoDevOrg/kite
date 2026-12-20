import { decide } from "./cart.js";
import type { Cart } from "./cart.js";
import type { KiteCard, KiteLabel, KiteStock } from "./generated/rules.js";

const labels: Record<KiteLabel, string> = {
  signIn: "Sign in to check out",
  addItems: "Add an item",
  removeSoldOut: "Remove sold-out items",
  overLimit: "Over the 10-item limit",
  addCard: "Add a card",
  updateCard: "Update your card",
  placeOrder: "Place order",
};

const { instance } = await WebAssembly.instantiate(await (await fetch("dist/rules.wasm")).arrayBuffer());
const form = document.querySelector("form")!;
const total = document.querySelector("output")!;
const button = document.querySelector("button")!;

function render() {
  const data = new FormData(form);
  const stocks = data.getAll("stock") as KiteStock[];
  const cart: Cart = {
    signedIn: data.has("signedIn"),
    card: (data.get("card") || null) as KiteCard | null,
    lines: data.getAll("quantity").map((quantity, i) => ({ quantity: BigInt(quantity as string), stock: stocks[i]! })),
  };
  const decision = decide(instance.exports, cart);
  total.textContent = `${decision.total.items} items, ${decision.total.waiting} backordered`;
  button.textContent = labels[decision.button.label];
  button.disabled = decision.button.disabled;
}

form.addEventListener("input", render);
form.addEventListener("submit", (event) => event.preventDefault());
render();
