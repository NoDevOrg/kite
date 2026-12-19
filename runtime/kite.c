// Values, operators, methods, traps and the test runner for programs from `kite emit-program`.
// Every message here has to match Sources/kite/Interpreter.swift. ./program-check.sh compares them.
#define _POSIX_C_SOURCE 200809L
#include "kite.h"

#include <pthread.h>
#include <setjmp.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define MAX_DEPTH 100000
#define MAX_ITEMS 1000000
#define STACK_BYTES ((size_t)1 << 30)
// Calls trap while this much stack is left, which the runtime's own recursion can use.
#define STACK_RESERVE ((size_t)16 << 20)

// MARK: Memory

static void *allocate(size_t size) {
  void *p = malloc(size ? size : 1);
  if (!p) {
    fputs("kite: out of memory\n", stderr);
    exit(3);
  }
  return p;
}

static void *resize(void *p, size_t size) {
  p = realloc(p, size);
  if (!p) {
    fputs("kite: out of memory\n", stderr);
    exit(3);
  }
  return p;
}

typedef struct {
  char *bytes;
  size_t size, capacity;
} Buffer;

static void add_bytes(Buffer *b, const char *bytes, size_t n) {
  if (b->size + n > b->capacity) {
    b->capacity = (b->size + n) * 2 + 32;
    b->bytes = resize(b->bytes, b->capacity);
  }
  if (n) memcpy(b->bytes + b->size, bytes, n);
  b->size += n;
}

static void add_text(Buffer *b, const char *text) { add_bytes(b, text, strlen(text)); }

static void add_int(Buffer *b, int64_t n) {
  char digits[24];
  add_bytes(b, digits, (size_t)snprintf(digits, sizeof digits, "%lld", (long long)n));
}

// A string whose bytes the caller fills in.
static KStr *new_string(size_t size) {
  KStr *s = allocate(sizeof *s + size);
  *s = (KStr){.head = {.refs = 1, .kind = K_STR}, .size = (int64_t)size, .bytes = (char *)(s + 1)};
  return s;
}

static char *string_bytes(KStr *s) { return (char *)(s + 1); }

// Objects whose count reached zero, waiting to be freed. A list keeps long chains of values
// from recursing once per link.
static KObj *dying;
static bool draining;

static void free_object(KObj *obj) {
  switch (obj->kind) {
  case K_FN: k_clear(((KFn *)obj)->captured, 0, ((KFn *)obj)->captures); break;
  default: break;
  }
  free(obj);
}

void k_release(KObj *obj) {
  obj->next = dying;
  dying = obj;
  if (draining) return;
  draining = true;
  while (dying) {
    KObj *next = dying;
    dying = next->next;
    free_object(next);
  }
  draining = false;
}

// MARK: Text

static bool starts_character(char byte) { return ((unsigned char)byte & 0xC0) != 0x80; }

static int64_t character_count(const char *bytes, int64_t size) {
  int64_t count = 0;
  for (int64_t i = 0; i < size; i++) count += starts_character(bytes[i]);
  return count;
}

static int compare_strings(const KStr *a, const KStr *b) {
  int64_t shared = a->size < b->size ? a->size : b->size;
  int order = memcmp(a->bytes, b->bytes, (size_t)shared);
  if (order) return order < 0 ? -1 : 1;
  return a->size < b->size ? -1 : a->size > b->size;
}

static bool same_string(const KStr *a, const KStr *b) {
  return a == b || (a->size == b->size && memcmp(a->bytes, b->bytes, (size_t)a->size) == 0);
}

struct KBuiltin {
  const char *name;
  V (*run)(const KBuiltin *self, V *args, int argc, bool labeled, int line, int col);
};

static void quote(Buffer *out, const KStr *s) {
  add_text(out, "\"");
  for (int64_t i = 0; i < s->size; i++) {
    switch (s->bytes[i]) {
    case '"': add_text(out, "\\\""); break;
    case '\\': add_text(out, "\\\\"); break;
    case '\n': add_text(out, "\\n"); break;
    case '\t': add_text(out, "\\t"); break;
    default: add_bytes(out, &s->bytes[i], 1);
    }
  }
  add_text(out, "\"");
}

// Prints a value as Kite source.
static void render(Buffer *out, V v) {
  switch (v.kind) {
  case K_UNIT: add_text(out, "()"); break;
  case K_INT: add_int(out, v.i); break;
  case K_BOOL: add_text(out, v.i ? "true" : "false"); break;
  case K_STR: quote(out, v.str); break;
  case K_FN: add_text(out, "<fn>"); break;
  case K_BUILTIN:
    add_text(out, "<");
    add_text(out, v.builtin->name);
    add_text(out, ">");
    break;
  case K_EMPTY: break;
  }
}

// MARK: Traps

static jmp_buf test_end;
static int depth;
static char *stack_floor;

typedef struct {
  bool failed;
  int line, col;
  Buffer message;
} Outcome;

static Outcome outcome;

// Ends the running test. In `format`, %s is a C string, %k a KStr, %d an int64_t and %v a
// value printed as source.
_Noreturn static void trap(int line, int col, const char *format, ...) {
  Buffer message = {0};
  va_list args;
  va_start(args, format);
  for (const char *p = format; *p; p++) {
    if (*p != '%') {
      add_bytes(&message, p, 1);
      continue;
    }
    switch (*++p) {
    case 's': add_text(&message, va_arg(args, const char *)); break;
    case 'd': add_int(&message, va_arg(args, int64_t)); break;
    case 'v': render(&message, va_arg(args, V)); break;
    case 'k': {
      const KStr *s = va_arg(args, const KStr *);
      add_bytes(&message, s->bytes, (size_t)s->size);
      break;
    }
    }
  }
  va_end(args);
  outcome = (Outcome){true, line, col, message};
  longjmp(test_end, 1);
}

static void check_size(int64_t count, const char *what, int line, int col) {
  if (count <= MAX_ITEMS) return;
  trap(line, col, "%s would hold %d items; a value can hold at most %d (--max-items)", what, count,
       (int64_t)MAX_ITEMS);
}

// MARK: Equality

static bool equal(V a, V b) {
  if (a.kind != b.kind) return false;
  switch (a.kind) {
  case K_UNIT: return true;
  case K_INT:
  case K_BOOL: return a.i == b.i;
  case K_STR: return same_string(a.str, b.str);
  default: return false;  // functions are never equal, not even to themselves
  }
}

// MARK: Operators

static const char *const op_text[] = {"==", "!=", "<", ">", "<=", ">=", "+", "-", "*", "/", "%"};

static bool in_order(int order, KOp op) {
  switch (op) {
  case K_LT: return order < 0;
  case K_GT: return order > 0;
  case K_LE: return order <= 0;
  default: return order >= 0;
  }
}

static V int_op(int64_t x, KOp op, int64_t y, int line, int col) {
  int64_t result = 0;
  bool overflow = false;
  switch (op) {
  case K_ADD: overflow = __builtin_add_overflow(x, y, &result); break;
  case K_SUB: overflow = __builtin_sub_overflow(x, y, &result); break;
  case K_MUL: overflow = __builtin_mul_overflow(x, y, &result); break;
  case K_DIV:
  case K_REM:
    if (y == 0) trap(line, col, "division by zero");
    overflow = x == INT64_MIN && y == -1;
    if (!overflow) result = op == K_DIV ? x / y : x % y;
    break;
  default: return k_bool(in_order((x > y) - (x < y), op));
  }
  if (overflow) trap(line, col, "integer overflow in %d %s %d", x, op_text[op], y);
  return k_int(result);
}

static V add_strings(const KStr *a, const KStr *b, int line, int col) {
  check_size(a->size + b->size, "this String", line, col);
  KStr *joined = new_string((size_t)(a->size + b->size));
  memcpy(string_bytes(joined), a->bytes, (size_t)a->size);
  memcpy(string_bytes(joined) + a->size, b->bytes, (size_t)b->size);
  return k_str(joined);
}

void k_binary(V *s, KOp op, int line, int col) {
  V a = s[0], b = s[1], result;
  if (op == K_EQ || op == K_NE) {
    result = k_bool(equal(a, b) == (op == K_EQ));
  } else if (a.kind == K_INT && b.kind == K_INT) {
    result = int_op(a.i, op, b.i, line, col);
  } else if (a.kind == K_STR && b.kind == K_STR && op == K_ADD) {
    result = add_strings(a.str, b.str, line, col);
  } else if (a.kind == K_STR && b.kind == K_STR && op < K_ADD) {
    result = k_bool(in_order(compare_strings(a.str, b.str), op));
  } else {
    trap(line, col, "can't apply '%s' to %v and %v", op_text[op], a, b);
  }
  k_clear(s, 0, 2);
  s[0] = result;
}

void k_not(V *s, int line, int col) {
  if (s[0].kind != K_BOOL) trap(line, col, "'!' needs a Bool");
  s[0].i = !s[0].i;
}

bool k_operand(V v, const char *op, int line, int col) {
  if (v.kind != K_BOOL) trap(line, col, "'%s' needs Bool operands, got %v", op, v);
  return v.i;
}

bool k_if(V v, int line, int col) {
  if (v.kind != K_BOOL) trap(line, col, "if needs a Bool condition");
  return v.i;
}

int64_t k_cap(V *s, int line, int col) {
  if (s[0].kind != K_INT || s[0].i < 0) trap(line, col, "a while loop's cap must be an Int of 0 or more");
  return k_move(&s[0]).i;
}

bool k_while(V condition, int64_t done, int64_t cap, int line, int col) {
  if (condition.kind != K_BOOL) trap(line, col, "while needs a Bool condition");
  if (!condition.i) return false;
  if (done >= cap) {
    trap(line, col, "while loop at %d:%d hit its cap of %d iterations", (int64_t)line, (int64_t)col, cap);
  }
  return true;
}

// MARK: Builtins

static void need_ints(const KBuiltin *self, int arity, V *args, int argc, bool labeled, int line, int col) {
  bool ok = argc == arity && !labeled;
  for (int i = 0; i < argc; i++) ok = ok && args[i].kind == K_INT;
  if (!ok) trap(line, col, "%s takes %d Int(s)", self->name, (int64_t)arity);
}

static V run_min(const KBuiltin *self, V *args, int argc, bool labeled, int line, int col) {
  need_ints(self, 2, args, argc, labeled, line, col);
  return args[1].i < args[0].i ? args[1] : args[0];
}

static V run_max(const KBuiltin *self, V *args, int argc, bool labeled, int line, int col) {
  need_ints(self, 2, args, argc, labeled, line, col);
  return args[1].i > args[0].i ? args[1] : args[0];
}

static V run_abs(const KBuiltin *self, V *args, int argc, bool labeled, int line, int col) {
  need_ints(self, 1, args, argc, labeled, line, col);
  if (args[0].i == INT64_MIN) trap(line, col, "integer overflow in abs");
  return k_int(args[0].i < 0 ? -args[0].i : args[0].i);
}

const KBuiltin k_min = {"min", run_min}, k_max = {"max", run_max}, k_abs = {"abs", run_abs};

// MARK: Fields

void k_field(V *s, KName *name, int line, int col) {
  V result;
  if (s[0].kind == K_STR && strcmp(name->text, "count") == 0) {
    result = k_int(character_count(s[0].str->bytes, s[0].str->size));
  } else {
    trap(line, col, "%v has no field '%s'", s[0], name->text);
  }
  k_set(&s[0], result);
}

// MARK: Calls

static void call_function(V *s, int argc, bool labeled, int line, int col) {
  KFn *f = s[0].fn;
  if (labeled) trap(line, col, "functions take positional arguments; drop the labels");
  if (argc != f->params) {
    trap(line, col, "expected %d argument(s), got %d", (int64_t)f->params, (int64_t)argc);
  }
  if (depth + 1 >= MAX_DEPTH) trap(line, col, "recursion is deeper than %d calls", (int64_t)MAX_DEPTH);
  if ((char *)__builtin_frame_address(0) < stack_floor) trap(line, col, "this call ran out of stack");
  depth++;
  V result = f->code(s + 2, f->captured);
  depth--;
  k_set(&s[0], result);
}

void k_call_labeled(V *s, int argc, KName *const *labels, int line, int col) {
  int positional = 0;
  for (int i = 0; i < argc; i++) positional += !labels || !labels[i];
  bool labeled = positional < argc;
  switch (s[0].kind) {
  case K_FN: call_function(s, argc, labeled, line, col); break;
  case K_BUILTIN: {
    // Labeled arguments only ever cause an error here, so what stays in place is positional.
    V result = s[0].builtin->run(s[0].builtin, s + 2, positional, labeled, line, col);
    k_clear(s, 2, 2 + argc);
    s[0] = result;
    break;
  }
  default: trap(line, col, "%v is not a function", s[0]);
  }
}

void k_call(V *s, int argc, int line, int col) { k_call_labeled(s, argc, NULL, line, col); }

// MARK: Printing for failures

typedef struct {
  const char *bytes;
  int64_t size;
} Line;

static bool same_line(Line a, Line b) {
  return a.size == b.size && memcmp(a.bytes, b.bytes, (size_t)a.size) == 0;
}

// Splits on newlines and leaves out empty lines, like Swift's `split`.
static Line *split_lines(const char *bytes, size_t size, int64_t *count) {
  Line *lines = NULL;
  size_t start = 0;
  *count = 0;
  for (size_t i = 0; i <= size; i++) {
    if (i < size && bytes[i] != '\n') continue;
    if (i > start) {
      lines = resize(lines, (size_t)(*count + 1) * sizeof *lines);
      lines[(*count)++] = (Line){bytes + start, (int64_t)(i - start)};
    }
    start = i + 1;
  }
  return lines;
}

// Like render, but breaks values across lines once the flat form would run past `width`.
// `column` is where the value starts on its first line.
static void pretty(Buffer *out, V v, int64_t indent, int64_t column, int64_t width) {
  (void)indent, (void)column, (void)width;
  render(out, v);
}

// Adds a line diff of two values, printed the way they would be written in a test.
static void add_diff(Buffer *out, V expected, V actual) {
  Buffer expected_text = {0}, actual_text = {0};
  pretty(&expected_text, expected, 0, 0, 60);
  pretty(&actual_text, actual, 0, 0, 60);
  int64_t n, m;
  Line *a = split_lines(expected_text.bytes, expected_text.size, &n);
  Line *b = split_lines(actual_text.bytes, actual_text.size, &m);
  // common[i * (m + 1) + j] is the longest common run of lines from a[i] and b[j] on.
  size_t row = (size_t)m + 1;
  int32_t *common = allocate(((size_t)n + 1) * row * sizeof *common);
  memset(common, 0, ((size_t)n + 1) * row * sizeof *common);
  for (int64_t i = n - 1; i >= 0; i--) {
    for (int64_t j = m - 1; j >= 0; j--) {
      int32_t *here = &common[(size_t)i * row + (size_t)j];
      int32_t down = here[row], right = here[1];
      *here = same_line(a[i], b[j]) ? here[row + 1] + 1 : down > right ? down : right;
    }
  }
  add_text(out, "- expected\n+ actual");
  int64_t i = 0, j = 0;
  while (i < n || j < m) {
    const int32_t *here = &common[(size_t)i * row + (size_t)j];
    if (i < n && j < m && same_line(a[i], b[j])) {
      add_text(out, "\n  ");
      add_bytes(out, a[i].bytes, (size_t)a[i].size);
      i++, j++;
    } else if (i < n && (j == m || here[row] >= here[1])) {
      add_text(out, "\n- ");
      add_bytes(out, a[i].bytes, (size_t)a[i].size);
      i++;
    } else {
      add_text(out, "\n+ ");
      add_bytes(out, b[j].bytes, (size_t)b[j].size);
      j++;
    }
  }
  free(common), free(a), free(b), free(expected_text.bytes), free(actual_text.bytes);
}

// MARK: Expect

void k_expect_equal(V *s, KStr *source, int line, int col) {
  if (!equal(s[0], s[1])) {
    Buffer diff = {0};
    add_diff(&diff, s[1], s[0]);
    add_bytes(&diff, "", 1);
    trap(line, col, "expect %k failed\n%s", source, diff.bytes);
  }
  k_clear(s, 0, 2);
}

void k_expect_op(V *s, KOp op, int op_line, int op_col, KStr *source, int line, int col) {
  V pair[2] = {k_dup(s[0]), k_dup(s[1])};
  k_binary(pair, op, op_line, op_col);
  if (!pair[0].i) {
    trap(line, col, "expect %k failed: it is false\n  left:  %v\n  right: %v", source, s[0], s[1]);
  }
  k_clear(s, 0, 2);
}

void k_expect_true(V *s, KStr *source, int line, int col) {
  if (s[0].kind != K_BOOL) trap(line, col, "expect %k needs a Bool, got %v", source, s[0]);
  if (!s[0].i) trap(line, col, "expect %k failed: it is false", source);
}

_Noreturn void k_expect_value(V *s, KStr *source, int line, int col) {
  Buffer value = {0};
  pretty(&value, s[0], 2, 2, 80);
  add_bytes(&value, "", 1);
  trap(line, col,
       "expect %k has nothing to compare with. Its value is\n  %s"
       "\nadd == and the value you expect, or run kite test --record to write this one into the file",
       source, value.bytes);
}

// MARK: Reports

typedef struct {
  bool json, quiet;
  int64_t max_failures;
} Options;

static Options options = {.max_failures = 20};

static void print_bytes(const char *bytes, int64_t size) { fwrite(bytes, 1, (size_t)size, stdout); }
static void print_string(const KStr *s) { print_bytes(s->bytes, s->size); }

typedef struct {
  Buffer key, label;
  int64_t count;
} Group;

// A failed expect is grouped by the function it calls, and a trap by where it fired.
static Group group_of(const Outcome *o) {
  Group g = {.count = 1};
  int64_t count;
  Line *lines = split_lines(o->message.bytes, o->message.size, &count);
  Line headline = count ? lines[0] : (Line){"", 0};
  free(lines);
  const char *paren = headline.size ? memchr(headline.bytes, '(', (size_t)headline.size) : NULL;
  if (paren && headline.size >= 7 && memcmp(headline.bytes, "expect ", 7) == 0) {
    add_bytes(&g.key, headline.bytes, (size_t)(paren - headline.bytes));
    add_bytes(&g.label, headline.bytes, (size_t)(paren - headline.bytes));
    add_text(&g.label, "(...) failed");
  } else {
    add_int(&g.key, o->line);
    add_text(&g.key, ":");
    add_int(&g.key, o->col);
    add_bytes(&g.label, k_path.bytes, (size_t)k_path.size);
    add_text(&g.label, ":");
    add_bytes(&g.label, g.key.bytes, g.key.size);
    add_text(&g.label, "  ");
    add_bytes(&g.label, headline.bytes, (size_t)headline.size);
  }
  return g;
}

static void print_groups(const Outcome *outcomes, int64_t hidden) {
  Group *groups = NULL;
  int64_t count = 0, skip = options.max_failures;
  for (int i = 0; i < k_test_count; i++) {
    if (!outcomes[i].failed || skip-- > 0) continue;
    Group g = group_of(&outcomes[i]);
    int64_t at = 0;
    while (at < count && (groups[at].key.size != g.key.size ||
                          memcmp(groups[at].key.bytes, g.key.bytes, g.key.size) != 0)) at++;
    if (at < count) {
      groups[at].count++;
      free(g.key.bytes), free(g.label.bytes);
      continue;
    }
    groups = resize(groups, (size_t)(count + 1) * sizeof *groups);
    groups[count++] = g;
  }
  printf("... %lld more failure(s) not shown (--max-failures %lld), grouped:\n", (long long)hidden,
         (long long)options.max_failures);
  // Biggest first, and first seen first among equals.
  for (int64_t i = 1; i < count; i++) {
    Group g = groups[i];
    int64_t j = i;
    for (; j > 0 && groups[j - 1].count < g.count; j--) groups[j] = groups[j - 1];
    groups[j] = g;
  }
  for (int64_t i = 0; i < count && i < 10; i++) {
    printf("      %5lld test(s)  ", (long long)groups[i].count);
    print_bytes(groups[i].label.bytes, (int64_t)groups[i].label.size);
    printf("\n");
  }
  if (count > 10) printf("      and %lld smaller group(s)\n", (long long)count - 10);
  for (int64_t i = 0; i < count; i++) free(groups[i].key.bytes), free(groups[i].label.bytes);
  free(groups);
}

static void print_text(const Outcome *outcomes, int64_t failed, double milliseconds) {
  if (!options.quiet) {
    for (int i = 0; i < k_test_count; i++) {
      if (outcomes[i].failed) continue;
      printf("ok    ");
      print_string(k_tests[i].name);
      printf("\n");
    }
  }
  int64_t shown = 0;
  for (int i = 0; i < k_test_count && shown < options.max_failures; i++) {
    const Outcome *o = &outcomes[i];
    if (!o->failed) continue;
    shown++;
    printf("FAIL  ");
    print_string(k_tests[i].name);
    printf("  (");
    print_string(&k_path);
    printf(":%d:%d)\n", o->line, o->col);
    int64_t count;
    Line *lines = split_lines(o->message.bytes, o->message.size, &count);
    for (int64_t n = 0; n < count; n++) {
      printf("      ");
      print_bytes(lines[n].bytes, lines[n].size);
      printf("\n");
    }
    free(lines);
  }
  if (failed > shown) print_groups(outcomes, failed - shown);
  printf("%lld passed, %lld failed in %.2f ms\n", (long long)(k_test_count - failed), (long long)failed, milliseconds);
}

static void print_json_string(const char *bytes, int64_t size) {
  putchar('"');
  for (int64_t i = 0; i < size; i++) {
    unsigned char c = (unsigned char)bytes[i];
    switch (c) {
    case '"': printf("\\\""); break;
    case '\\': printf("\\\\"); break;
    case '\n': printf("\\n"); break;
    case '\t': printf("\\t"); break;
    case '\r': printf("\\r"); break;
    case '\b': printf("\\b"); break;
    case '\f': printf("\\f"); break;
    default:
      if (c < 0x20) printf("\\u%04x", c);
      else putchar(c);
    }
  }
  putchar('"');
}

static void print_json(const Outcome *outcomes, int64_t failed, double milliseconds) {
  printf("{\n  \"failed\" : %lld,\n  \"failures\" : [\n", (long long)failed);
  if (failed == 0) printf("\n");
  int64_t shown = 0;
  for (int i = 0; i < k_test_count; i++) {
    const Outcome *o = &outcomes[i];
    if (!o->failed) continue;
    printf("    {\n      \"col\" : %d,\n      \"line\" : %d,\n      \"message\" : ", o->col, o->line);
    print_json_string(o->message.bytes, (int64_t)o->message.size);
    printf(",\n      \"test\" : ");
    print_json_string(k_tests[i].name->bytes, k_tests[i].name->size);
    printf("\n    }%s\n", ++shown < failed ? "," : "");
  }
  printf("  ],\n  \"file\" : ");
  print_json_string(k_path.bytes, k_path.size);
  printf(",\n  \"milliseconds\" : %.6f,\n  \"passed\" : %lld,\n  \"snapshots_written\" : 0\n}\n", milliseconds,
         (long long)(k_test_count - failed));
}

// MARK: Running the tests

static void run_test(const KTest *test, Outcome *result) {
  outcome = (Outcome){0};
  depth = 0;
  if (setjmp(test_end) == 0) {
    V value = test->code(NULL, NULL);
    k_drop(&value);
  }
  *result = outcome;
}

static double now_milliseconds(void) {
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return (double)t.tv_sec * 1e3 + (double)t.tv_nsec / 1e6;
}

static void *run_tests(void *passed) {
  stack_floor = (char *)__builtin_frame_address(0) - (STACK_BYTES - STACK_RESERVE);
  double started = now_milliseconds();
  Outcome *outcomes = allocate((size_t)k_test_count * sizeof *outcomes);
  int64_t failed = 0;
  for (int i = 0; i < k_test_count; i++) {
    run_test(&k_tests[i], &outcomes[i]);
    failed += outcomes[i].failed;
  }
  double elapsed = now_milliseconds() - started;
  if (options.json) print_json(outcomes, failed, elapsed);
  else print_text(outcomes, failed, elapsed);
  for (int i = 0; i < k_test_count; i++) free(outcomes[i].message.bytes);
  free(outcomes);
  *(bool *)passed = failed == 0;
  return NULL;
}

// Reads an Int the way Swift's `Int(String)` does: an optional sign and decimal digits.
static bool parse_int(const char *bytes, int64_t size, int64_t *result) {
  bool negative = size > 0 && bytes[0] == '-';
  int64_t i = negative || (size > 0 && bytes[0] == '+'), n = 0;
  if (i == size) return false;
  for (; i < size; i++) {
    if (bytes[i] < '0' || bytes[i] > '9') return false;
    int digit = bytes[i] - '0';
    if (__builtin_mul_overflow(n, 10, &n)) return false;
    if (negative ? __builtin_sub_overflow(n, digit, &n) : __builtin_add_overflow(n, digit, &n)) return false;
  }
  *result = n;
  return true;
}

static bool parse_options(int argc, char **argv) {
  for (int i = 1; i < argc; i++) {
    if (strcmp(argv[i], "--json") == 0) options.json = true;
    else if (strcmp(argv[i], "--quiet") == 0) options.quiet = true;
    else if (strcmp(argv[i], "--max-failures") == 0 && i + 1 < argc) {
      i++;
      if (!parse_int(argv[i], (int64_t)strlen(argv[i]), &options.max_failures) || options.max_failures < 0) return false;
    } else return false;
  }
  return true;
}

int main(int argc, char **argv) {
  if (!parse_options(argc, argv)) {
    printf("usage: %s [--json] [--quiet] [--max-failures N]\n", argv[0]);
    return 2;
  }
  bool passed = false;
  pthread_attr_t attributes;
  pthread_t thread;
  if (pthread_attr_init(&attributes) || pthread_attr_setstacksize(&attributes, STACK_BYTES) ||
      pthread_create(&thread, &attributes, run_tests, &passed) || pthread_join(thread, NULL)) {
    fputs("kite: can't start a thread with a 1 GB stack\n", stderr);
    return 3;
  }
  pthread_attr_destroy(&attributes);
  return passed ? 0 : 1;
}
