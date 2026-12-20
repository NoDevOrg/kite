// The cart in the window, and the compiled rule that decides its button.
#pragma once
#include <stdbool.h>

#include "generated/rules_names.h"

enum { CART_LINES = 3, NO_CARD = -1 };

struct cart {
  bool signed_in;
  int card;  // A KiteCard tag, or NO_CARD.
  int count;
  struct { long long quantity; int stock; } lines[CART_LINES];
};

struct decision {
  long long items, waiting;
  bool blocked;
  int label;  // A KiteLabel tag.
  bool disabled;
};

struct decision decide(const struct cart *cart);
