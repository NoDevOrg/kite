// Runs the shared cases through decide(), the function the window calls.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cart.h"

static int find(const char *const *names, const char *name) {
  for (int i = 0; names[i]; i++)
    if (strcmp(names[i], name) == 0) return i;
  fprintf(stderr, "the rule has no case named %s\n", name);
  exit(1);
}

static bool flag(const char *text) { return strcmp(text, "true") == 0; }

int main(int argc, char **argv) {
  FILE *file = argc == 2 ? fopen(argv[1], "r") : NULL;
  if (!file) { fprintf(stderr, "usage: test <cases.txt>\n"); return 2; }
  char row[256];
  int rows = 0, failed = 0;
  while (fgets(row, sizeof row, file)) {
    if (row[0] == '#' || row[0] == '\n') continue;
    char name[64], signed_in[8], card[16], lines[64], blocked[8], label[16], disabled[8];
    long long items, waiting;
    if (sscanf(row, "%63s %7s %15s %63s %lld %lld %7s %15s %7s",
               name, signed_in, card, lines, &items, &waiting, blocked, label, disabled) != 9) {
      fprintf(stderr, "unreadable row: %s", row);
      return 1;
    }
    struct cart cart = { .signed_in = flag(signed_in) };
    cart.card = strcmp(card, "none") == 0 ? NO_CARD : find(KiteCard_names, card);
    if (strcmp(lines, "-") != 0) {
      for (char *line = strtok(lines, ","); line; line = strtok(NULL, ",")) {
        char stock[16];
        if (cart.count == CART_LINES ||
            sscanf(line, "%lld:%15s", &cart.lines[cart.count].quantity, stock) != 2) {
          fprintf(stderr, "%s: unreadable line %s\n", name, line);
          return 1;
        }
        cart.lines[cart.count++].stock = find(KiteStock_names, stock);
      }
    }
    struct decision got = decide(&cart);
    const char *got_label = got.label >= 0 && got.label < KiteLabel_count ? KiteLabel_names[got.label] : "invalid";
    bool ok = got.items == items && got.waiting == waiting && got.blocked == flag(blocked) &&
              strcmp(got_label, label) == 0 && got.disabled == flag(disabled);
    printf("%s %s: %lld %lld %d %s %d\n", ok ? "ok  " : "FAIL", name,
           got.items, got.waiting, got.blocked, got_label, got.disabled);
    rows++;
    failed += !ok;
  }
  fclose(file);
  printf("%d cases, %d failed\n", rows, failed);
  return rows == 0 || failed > 0;
}
