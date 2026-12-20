// The cart on the page, and the compiled rule that decides its button.
import { call_checkout_button, call_summary } from "./generated/rules.js";
import type { KiteButton, KiteCard, KiteLine, KiteSummary } from "./generated/rules.js";

export type Cart = { signedIn: boolean; card: KiteCard | null; lines: KiteLine[] };

const limit = 10n;

export function decide(wasm: WebAssembly.Exports, cart: Cart): { total: KiteSummary; button: KiteButton } {
  // A line with no items isn't in the cart.
  const total = call_summary(wasm, cart.lines.filter((line) => line.quantity > 0n));
  const button = call_checkout_button(wasm, {
    buyer: { signedIn: cart.signedIn, card: cart.card },
    items: total.items,
    blocked: total.blocked,
    limit,
  });
  return { total, button };
}
