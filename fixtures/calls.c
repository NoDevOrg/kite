// Calls the functions in calls.kite and checks what comes back. With `--deep` it also calls a
// function that recurses too deep, which the address sanitizer can't follow, and with `--traps`
// the functions that trap, which leave memory behind.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "kite.h"

extern KFn kv_greet, kv_same, kv_sizes, kv_nothing, kv_number, kv_number_in_ok, kv_past_the_end, kv_forever;
extern KFn kv_run_app, kv_run_app_and_trap, kv_twice, kv_nine;

static int calls, wrong;

#define TEXT(s) ((KText){s, sizeof(s) - 1})

static void check(const char *name, KFn *function, int count, KText a, KText b, KStatus status, KText expected) {
  KText arguments[] = {a, b}, result;
  KStatus actual = k_call_strings(function, arguments, count, &result);
  calls++;
  if (actual != status || result.size != expected.size || memcmp(result.bytes, expected.bytes, result.size) != 0 ||
      result.bytes[result.size] != 0) {
    wrong++;
    fprintf(stderr, "%s: got %d and \"%s\", not %d and \"%s\"\n", name, actual, result.bytes, status, expected.bytes);
  }
  free(result.bytes);
}

static void check_returns(void) {
  KText none = {NULL, 0};
  check("a String", &kv_greet, 1, TEXT("ada"), none, K_RETURNED, TEXT("hello ada"));
  check("an empty String", &kv_greet, 1, none, none, K_RETURNED, TEXT("hello "));
  check("NULs and bytes that aren't UTF-8", &kv_same, 1, TEXT("\0a\xff\xe2\0"), none, K_RETURNED, TEXT("\0a\xff\xe2\0"));
  check("no arguments", &kv_nothing, 0, none, none, K_RETURNED, TEXT(""));
  check("ok", &kv_sizes, 2, TEXT("a\0c"), TEXT("\xff\xfe"), K_RETURNED, TEXT("3 2"));
  check("err", &kv_sizes, 2, TEXT("a"), TEXT("bc"), K_RETURNED_ERR, TEXT("1 2"));
  check("an app", &kv_run_app, 1, TEXT("b"), none, K_RETURNED, TEXT("sab"));
}

static void check_item_limit(void) {
  KText none = {NULL, 0};
  KText over_7 = TEXT("calls.kite:33:41: this String would hold 8 items; a value can hold at most 7 (--max-items)");
  static char half_a_million[500001];
  memset(half_a_million, 'a', sizeof half_a_million);
  check("over the default limit", &kv_twice, 1, (KText){half_a_million, 500001}, none, K_TRAPPED,
        TEXT("calls.kite:33:41: this String would hold 1000002 items; a value can hold at most 1000000 (--max-items)"));
  k_set_max_items(7);
  check("over a lower limit", &kv_twice, 1, TEXT("abcd"), none, K_TRAPPED, over_7);
  k_set_max_items(-1);
  check("a limit below 0", &kv_twice, 1, TEXT("abcd"), none, K_TRAPPED, over_7);
  k_set_max_items(1000000001);
  check("a limit that's too high", &kv_twice, 1, TEXT("abcd"), none, K_TRAPPED, over_7);
  k_set_max_items(8);
  check("at the limit", &kv_twice, 1, TEXT("abcd"), none, K_RETURNED, TEXT("abcdabcd"));
  check("a range over the limit", &kv_nine, 1, none, none, K_TRAPPED,
        TEXT("calls.kite:34:47: range(0, 9) would hold 9 items; a value can hold at most 8 (--max-items)"));
  k_set_max_items(0);
  check("an empty String at a limit of 0", &kv_twice, 1, none, none, K_RETURNED, TEXT(""));
  check("over a limit of 0", &kv_twice, 1, TEXT("a"), none, K_TRAPPED,
        TEXT("calls.kite:33:41: this String would hold 2 items; a value can hold at most 0 (--max-items)"));
  k_set_max_items(1000000);
}

static void check_traps(void) {
  KText none = {NULL, 0};
  check("a trap", &kv_past_the_end, 1, TEXT("a"), none, K_TRAPPED,
        TEXT("calls.kite:14:7: index 1 is out of range for a list of 1 item(s)"));
  check_returns();
  check("a failed update", &kv_run_app, 1, TEXT("fail"), none, K_RETURNED, TEXT("sa"));
  check("a trap after a failed update", &kv_run_app_and_trap, 1, TEXT("fail"), none, K_TRAPPED,
        TEXT("calls.kite:31:14: index 1 is out of range for a list of 1 item(s)"));
  check("too many arguments", &kv_greet, 2, TEXT("a"), TEXT("b"), K_TRAPPED, TEXT("expected 1 argument(s), got 2"));
  check("an Int", &kv_number, 1, TEXT("abc"), none, K_TRAPPED,
        TEXT("a function called from C returned 3, not a String or a Result of Strings"));
  check("a list in ok", &kv_number_in_ok, 1, TEXT("a"), none, K_TRAPPED,
        TEXT("a function called from C returned ok([\"a\", 1]), not a String or a Result of Strings"));
  check_returns();
  check_item_limit();
}

int main(int argc, char **argv) {
  bool deep = argc > 1 && strcmp(argv[1], "--deep") == 0, traps = argc > 1 && strcmp(argv[1], "--traps") == 0;
  check_returns();
  if (deep || traps) check_traps();
  if (deep) {
    KText none = {NULL, 0};
    for (int i = 0; i < 2; i++) {
      check("recursion", &kv_forever, 1, TEXT("a"), none, K_TRAPPED,
            TEXT("calls.kite:16:45: recursion is deeper than 100000 calls"));
      check_returns();
    }
  }
  printf("%d calls, %d wrong\n", calls, wrong);
  return wrong != 0;
}
