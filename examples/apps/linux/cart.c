#include "cart.h"

#include "generated/rules.h"

// A record result has one export per field, numbered in declaration order.
// FIELD(KiteSummary_items, summary) is kiter_0_summary while items comes first.
#define PASTE(index, fn) kiter_##index##_##fn
#define FIELD(index, fn) PASTE(index, fn)

struct decision decide(const struct cart *cart) {
  // Each line takes one slot per field. A line with no items isn't in the cart.
  long long rows[CART_LINES * KiteLine_fields];
  int count = 0;
  for (int i = 0; i < cart->count; i++) {
    if (cart->lines[i].quantity == 0) continue;
    long long *row = rows + count++ * KiteLine_fields;
    row[KiteLine_quantity] = cart->lines[i].quantity;
    row[KiteLine_stock] = cart->lines[i].stock;
  }
  struct decision result = {
    .items = FIELD(KiteSummary_items, summary)(rows, count),
    .waiting = FIELD(KiteSummary_waiting, summary)(rows, count),
    .blocked = FIELD(KiteSummary_blocked, summary)(rows, count),
  };

  // checkout_button_args lists these variables in the order the rule takes them.
  int buyer_signedIn = cart->signed_in;
  int buyer_card_absent = cart->card == NO_CARD;
  int buyer_card = buyer_card_absent ? 0 : cart->card;
  long long items = result.items, limit = 10;
  int blocked = result.blocked;
  result.label = FIELD(KiteButton_label, checkout_button)(checkout_button_args);
  result.disabled = FIELD(KiteButton_disabled, checkout_button)(checkout_button_args);
  return result;
}
