// The runtime that programs from `kite emit-program` link against.
//
// A compiled function keeps its values in an array of slots, `V t[N]`, used as a stack. A
// runtime call takes a pointer to its first operand. It consumes the operands and leaves its
// result in the first slot. Slots hold owned references, so clearing a slot releases its value.
// `line` and `col` are where the interpreter would report a failure.
#ifndef KITE_H
#define KITE_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef enum {
  K_UNIT,  // zero, so a cleared slot is unit
  K_EMPTY,  // a cell whose variable isn't declared yet
  K_INT,
  K_BOOL,
  K_CASE,  // an enum case without a payload
  K_CONSTRUCTOR,  // a case that still needs its payload
  K_BUILTIN,
  K_MEMBER,  // the method of a call, in the slot after its receiver
  K_MODULE,  // http, the only one
  // Kinds from here on point to a counted object.
  K_STR,
  K_LIST,
  K_TUPLE,
  K_RECORD,
  K_VARIANT,  // an enum case with a payload
  K_DICT,
  K_SET,
  K_FN,
  K_METHOD,
  K_CELL,
  K_EFFECT,  // what http.get and http.post return
  K_NEXT,  // a state and the effects it asks for
  K_APP,
} KKind;

// The head of every counted object. The link is used once the count has reached zero.
typedef struct KObj {
  union {
    int64_t refs;
    struct KObj *next;
  };
  KKind kind;
} KObj;

typedef struct KStr KStr;
typedef struct KData KData;
typedef struct KDict KDict;
typedef struct KFn KFn;
typedef struct KMethod KMethod;
typedef struct KCell KCell;
typedef struct KApp KApp;
typedef struct KName KName;
typedef struct KCase KCase;
typedef struct KRecord KRecord;
typedef struct KBuiltin KBuiltin;

typedef struct V {
  KKind kind;
  union {
    int64_t i;
    KObj *obj;
    KStr *str;
    KData *data;
    KDict *dict;
    KFn *fn;
    KMethod *method;
    KCell *cell;
    KApp *app;
    KName *name;
    const KCase *tag;
    const KBuiltin *builtin;
  };
} V;

struct KStr {
  KObj head;
  int64_t size;
  const char *bytes;
};

// The items of a list or a tuple, the fields of a record, or the payload of a case. An effect
// holds its arguments and then its `on:` value, if it has one. A Next holds the state and then
// the effects.
struct KData {
  KObj head;
  int inside;  // how many items its own block has room for
  union {
    const KRecord *record;
    const KCase *tag;
    const KBuiltin *effect;
  };
  int64_t count, capacity;
  V *items;
};

// A variable that lambdas share with the block that declares it.
struct KCell {
  KObj head;
  V value;
};

// `args` holds the arguments, which the function moves out. `captured` belongs to the closure.
typedef V (*KCode)(V *args, V *captured);

struct KFn {
  KObj head;
  KCode code;
  int params;
  int captures;
  V captured[];
};

// A field, method or label name. Each program has one per spelling, so names compare by address.
struct KName {
  const char *text;
  // Two numbers that the runtime fills in, both zero at first. The low 16 bits are k_name_method and the others
  // k_name_place. It's one field, because the generated code gives one zero.
  uint32_t numbers;
};

// The methods and the field that the functions here know. kite.c has the others.
typedef enum { K_APPEND = 1, K_SET_ITEM = 2, K_DROP_LAST = 3, K_COUNT = 1000 } KMethodNumber;

struct KCase {
  const char *name;
  int arity;
};

struct KRecord {
  const char *name;
  int count;
  KName *const *fields;
};

typedef struct KTest {
  KStr *name;
  KCode code;
  int line, col;
} KTest;

// Defined by the compiled program.
extern const KTest k_tests[];
extern const int k_test_count;
extern KStr k_path;
// The global `update` that app.send calls, or k_empty() if the program has none.
V k_app_update(void);

// Static objects start with one reference that nothing gives back, so they are never freed.
#define K_STRING(text) {{{1}, K_STR}, sizeof(text) - 1, text}
#define K_FUNCTION(code, params) {{{1}, K_FN}, code, params, 0, {}}

// The functions here check a value's kind before they follow its pointer. Where they are inlined for a value
// of a known kind, GCC 14 and 15 can warn about the branch that doesn't run. GCC 11 to 13 and 16 don't.
#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Warray-bounds"
#endif

// The common case of an operation is in the header, so that the C compiler puts it into the generated code. A
// function whose name ends in `_slow` has every case, also the common one, and all the traps. The C compiler may keep
// them as calls: forcing them all inline makes the compiler's own C take GCC three times as long, for 3% more speed.
#define K_LIKELY(condition) __builtin_expect(!!(condition), 1)

// The number of the method or the built-in field with this name, or 0 until a call needs it. See KMethodNumber.
static inline int k_name_method(const KName *name) { return name->numbers & 0xffff; }
// Where a record had this field when it was last read. Another type may have it elsewhere.
static inline int k_name_place(const KName *name) { return name->numbers >> 16; }

static inline V k_unit(void) { return (V){.kind = K_UNIT}; }
static inline V k_empty(void) { return (V){.kind = K_EMPTY}; }
static inline V k_http(void) { return (V){.kind = K_MODULE}; }
static inline V k_int(int64_t i) { return (V){.kind = K_INT, .i = i}; }
static inline V k_bool(bool b) { return (V){.kind = K_BOOL, .i = b}; }
static inline V k_str(KStr *s) { return (V){.kind = K_STR, .str = s}; }
static inline V k_fn(KFn *f) { return (V){.kind = K_FN, .fn = f}; }
static inline V k_builtin(const KBuiltin *b) { return (V){.kind = K_BUILTIN, .builtin = b}; }

static inline V k_case(const KCase *c) { return (V){.kind = K_CASE, .tag = c}; }
static inline V k_constructor(const KCase *c) { return (V){.kind = K_CONSTRUCTOR, .tag = c}; }

static inline V k_dup(V v) {
  if (v.kind >= K_STR) v.obj->refs++;
  return v;
}

static inline V k_move(V *slot) {
  V v = *slot;
  *slot = k_unit();
  return v;
}

void k_release(KObj *obj);

static inline void k_drop(V *slot) {
  V v = k_move(slot);
  if (v.kind >= K_STR && --v.obj->refs == 0) k_release(v.obj);
}

static inline void k_set(V *slot, V v) {
  k_drop(slot);
  *slot = v;
}

// Clears slots from `from` up to, not including, `to`.
static inline void k_clear(V *t, int from, int to) {
  for (int i = from; i < to; i++) {
    if (t[i].kind >= K_STR) k_drop(&t[i]);
  }
}

// Ends a block whose `n` locals start at `t` and whose result sits just above them.
static inline void k_leave(V *t, int n) {
  k_clear(t, 0, n);
  t[0] = k_move(&t[n]);
}

static inline void k_take(V *t, V *args, int n) {
  for (int i = 0; i < n; i++) t[i] = k_move(&args[i]);
}

extern const KBuiltin k_min, k_max, k_abs, k_range, k_dict, k_empty_set, k_start;
extern const KCase kc_ok, kc_err, kc_some, kc_none;

// Cells. The compiled program only passes slots that hold one.
V k_new_cell(void);
static inline V *k_cell(V v) { return &v.cell->value; }
// The variable in `cell`, or `otherwise` while its block hasn't declared it.
static inline V k_first(V cell, V otherwise) {
  return cell.cell->value.kind == K_EMPTY ? otherwise : cell.cell->value;
}

// Builds a value from `n` operands.
void k_list(V *s, int n);
void k_tuple(V *s, int n);
void k_record(V *s, const KRecord *type);
void k_closure(V *s, KCode code, int params, int captures);

// Pattern tests. They borrow their operand, and `k_at` borrows the item it returns.
static inline bool k_is_tuple(V v, int n) { return v.kind == K_TUPLE && v.data->count == n; }
static inline bool k_is_int(V v, int64_t i) { return v.kind == K_INT && v.i == i; }
static inline bool k_is_bool(V v, bool b) { return v.kind == K_BOOL && v.i == b; }
bool k_is_string(V v, const KStr *s);
static inline bool k_is_case(V v, const KCase *c) { return v.kind == K_CASE && v.tag == c; }
static inline bool k_is_variant(V v, const KCase *c) { return v.kind == K_VARIANT && v.data->tag == c; }
static inline V k_at(V v, int i) { return v.data->items[i]; }
_Noreturn void k_no_match(V v, const char *what, int line, int col);
_Noreturn void k_no_arm(V v, int line, int col);

// `value?`. Unwraps ok and some. Returns true when s[0] is what the function should return.
bool k_try(V *s, int line, int col);

// Operators.
typedef enum { K_EQ, K_NE, K_LT, K_GT, K_LE, K_GE, K_ADD, K_SUB, K_MUL, K_DIV, K_REM } KOp;
void k_binary_slow(V *s, KOp op, int line, int col);
// Two Ints leave nothing to release, so the second slot keeps its Int. `op` is a constant in the generated code.
static inline void k_binary(V *s, KOp op, int line, int col) {
  if (K_LIKELY(s[0].kind == K_INT && s[1].kind == K_INT)) {
    const int64_t x = s[0].i, y = s[1].i;
    int64_t result;
    switch (op) {
    case K_EQ: s[0] = k_bool(x == y); return;
    case K_NE: s[0] = k_bool(x != y); return;
    case K_LT: s[0] = k_bool(x < y); return;
    case K_GT: s[0] = k_bool(x > y); return;
    case K_LE: s[0] = k_bool(x <= y); return;
    case K_GE: s[0] = k_bool(x >= y); return;
    case K_ADD:
      if (__builtin_add_overflow(x, y, &result)) break;
      s[0].i = result;
      return;
    case K_SUB:
      if (__builtin_sub_overflow(x, y, &result)) break;
      s[0].i = result;
      return;
    case K_MUL:
      if (__builtin_mul_overflow(x, y, &result)) break;
      s[0].i = result;
      return;
    // -1 is the divisor that can overflow.
    case K_DIV:
      if (y == 0 || y == -1) break;
      s[0].i = x / y;
      return;
    case K_REM:
      if (y == 0 || y == -1) break;
      s[0].i = x % y;
      return;
    }
  }
  k_binary_slow(s, op, line, col);
}

_Noreturn void k_bad_not(int line, int col);
_Noreturn void k_bad_operand(V v, const char *op, int line, int col);
_Noreturn void k_bad_if(int line, int col);
static inline void k_not(V *s, int line, int col) {
  if (s[0].kind != K_BOOL) k_bad_not(line, col);
  s[0].i = !s[0].i;
}
// Checks an operand of `&&` or `||` and returns it.
static inline bool k_operand(V v, const char *op, int line, int col) {
  if (v.kind != K_BOOL) k_bad_operand(v, op, line, col);
  return v.i;
}
static inline bool k_if(V v, int line, int col) {
  if (v.kind != K_BOOL) k_bad_if(line, col);
  return v.i;
}

// Loops. `k_cap` consumes the cap. `k_while` says whether to run the body again.
_Noreturn void k_bad_cap(int line, int col);
_Noreturn void k_bad_while(V condition, int64_t cap, int line, int col);
static inline int64_t k_cap(V *s, int line, int col) {
  if (s[0].kind != K_INT || s[0].i < 0) k_bad_cap(line, col);
  return s[0].i;
}
static inline bool k_while(V condition, int64_t done, int64_t cap, int line, int col) {
  if (condition.kind != K_BOOL || (condition.i && done >= cap)) k_bad_while(condition, cap, line, col);
  return condition.i;
}

// `for` loops over a list that stays in its slot. `k_next` copies item `i` if there is one.
_Noreturn void k_bad_for(V list, int line, int col);
static inline void k_for(V list, int line, int col) {
  if (list.kind != K_LIST) k_bad_for(list, line, col);
}
static inline bool k_next(V list, int64_t i, V *item) {
  if (i >= list.data->count) return false;
  *item = k_dup(list.data->items[i]);
  return true;
}

// Indexing. `k_set_index` takes `n` indexes and then the value. `k_update` runs `x = x.name(...)`. What changes in
// place needs the only reference to the list.
void k_index_slow(V *s, int line, int col);
static inline void k_index(V *s, int line, int col) {
  if (K_LIKELY(s[0].kind == K_LIST && s[1].kind == K_INT && (uint64_t)s[1].i < (uint64_t)s[0].data->count)) {
    const V item = k_dup(s[0].data->items[s[1].i]);
    k_drop(&s[0]);
    s[0] = item;
    return;
  }
  k_index_slow(s, line, col);
}

void k_set_index_slow(V *variable, V *s, int n, int line, int col);
static inline void k_set_index(V *variable, V *s, int n, int line, int col) {
  if (K_LIKELY(n == 1 && variable->kind == K_LIST && s[0].kind == K_INT &&
               (uint64_t)s[0].i < (uint64_t)variable->data->count && variable->data->head.refs == 1)) {
    k_set(&variable->data->items[s[0].i], k_move(&s[1]));
    return;
  }
  k_set_index_slow(variable, s, n, line, col);
}

// How many items one List, String, Dict or Set can hold. k_set_max_items sets it.
extern int64_t k_max_items;
void k_update_slow(V *variable, KName *name, V *args, int argc, int line, int col);
static inline void k_update(V *variable, KName *name, V *args, int argc, int line, int col) {
  if (K_LIKELY(variable->kind == K_LIST && variable->data->head.refs == 1)) {
    KData *list = variable->data;
    if (argc == 1 && k_name_method(name) == K_APPEND && list->count < list->capacity && list->count < k_max_items) {
      list->items[list->count++] = k_move(&args[0]);
      return;
    }
    if (argc == 0 && k_name_method(name) == K_DROP_LAST) {
      if (list->count) k_drop(&list->items[--list->count]);
      return;
    }
  }
  k_update_slow(variable, name, args, argc, line, col);
}

// Calls. The callee is in s[0], s[1] is for the runtime, and the arguments start at s[2].
void k_call_slow(V *s, int argc, int line, int col);
// Builds what a constructor makes of `argc` values, which has to be as many as it takes.
void k_construct(V *s, int argc);
static inline void k_call(V *s, int argc, int line, int col) {
  // `some.then(x)` is a call of a method, which k_member has left in the second slot.
  if (s[0].kind == K_CONSTRUCTOR && s[1].kind != K_MEMBER && s[0].tag->arity == argc) k_construct(s, argc);
  else k_call_slow(s, argc, line, col);
}
// `labels` has one entry per argument, NULL for a positional one.
void k_call_labeled(V *s, int argc, KName *const *labels, int line, int col);
// Looks up a callee written as `value.name`.
void k_member(V *s, KName *name, int line, int col);
// Reads a field, as in `value.name`. A program has one KName for each spelling, so a field is at its last place if its
// name is there.
void k_field_slow(V *s, KName *name, int line, int col);
static inline void k_field(V *s, KName *name, int line, int col) {
  if (s[0].kind == K_RECORD) {
    const KData *d = s[0].data;
    const int place = k_name_place(name);
    if (K_LIKELY(place < d->count && d->record->fields[place] == name)) {
      const V value = k_dup(d->items[place]);
      k_drop(&s[0]);
      s[0] = value;
      return;
    }
  } else if (s[0].kind == K_LIST && k_name_method(name) == K_COUNT) {
    const V count = k_int(s[0].data->count);
    k_drop(&s[0]);
    s[0] = count;
    return;
  }
  k_field_slow(s, name, line, col);
}

// Tests.
void k_expect_equal(V *s, KStr *source, int line, int col);
void k_expect_op(V *s, KOp op, int op_line, int op_col, KStr *source, int line, int col);
void k_expect_true(V *s, KStr *source, int line, int col);
_Noreturn void k_expect_value(V *s, KStr *source, int line, int col);

// Calling a compiled program from C. A program has a `KFn kv_<name>` for each of its top-level
// functions, which the caller declares with `extern`. Build kite.c with -DKITE_NO_MAIN to leave
// out the `main` that runs the program's tests. `k_test_main` is what that one calls.
typedef struct {
  char *bytes;
  size_t size;
} KText;

typedef enum {
  K_RETURNED,  // a String, or ok of one
  K_RETURNED_ERR,  // err of a String
  K_TRAPPED,  // `result` is the message, after the place in the Kite source
} KStatus;

// Calls `function` with copies of `count` Strings. Their bytes go in as they are, so the function
// has to read text that may not be valid UTF-8 with `bytes()`. Free `result->bytes` when done with
// it. Only one call can run at a time. What a trapped call held stays in memory.
KStatus k_call_strings(KFn *function, const KText *arguments, int count, KText *result);
// Sets how many items one List, String, Dict or Set can hold, for the calls that follow. It starts
// at 1,000,000. A limit below 0 or over 1,000,000,000 changes nothing. Don't call it during a call.
void k_set_max_items(int64_t items);
int k_test_main(int argc, char **argv);

#if defined(__GNUC__) && !defined(__clang__)
#pragma GCC diagnostic pop
#endif

#endif
