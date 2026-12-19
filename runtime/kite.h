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
  K_BUILTIN,
  // Kinds from here on point to a counted object.
  K_STR,
  K_FN,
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
typedef struct KFn KFn;
typedef struct KBuiltin KBuiltin;

typedef struct V {
  KKind kind;
  union {
    int64_t i;
    KObj *obj;
    KStr *str;
    KFn *fn;
    const KBuiltin *builtin;
  };
} V;

struct KStr {
  KObj head;
  int64_t size;
  const char *bytes;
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
typedef struct KName {
  const char *text;
} KName;

typedef struct KTest {
  KStr *name;
  KCode code;
} KTest;

// Defined by the compiled program.
extern const KTest k_tests[];
extern const int k_test_count;
extern KStr k_path;

// Static objects start with one reference that nothing gives back, so they are never freed.
#define K_STRING(text) {{{1}, K_STR}, sizeof(text) - 1, text}
#define K_FUNCTION(code, params) {{{1}, K_FN}, code, params, 0, {}}

static inline V k_unit(void) { return (V){.kind = K_UNIT}; }
static inline V k_int(int64_t i) { return (V){.kind = K_INT, .i = i}; }
static inline V k_bool(bool b) { return (V){.kind = K_BOOL, .i = b}; }
static inline V k_str(KStr *s) { return (V){.kind = K_STR, .str = s}; }
static inline V k_fn(KFn *f) { return (V){.kind = K_FN, .fn = f}; }
static inline V k_builtin(const KBuiltin *b) { return (V){.kind = K_BUILTIN, .builtin = b}; }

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
  for (int i = from; i < to; i++) k_drop(&t[i]);
}

// Ends a block whose `n` locals start at `t` and whose result sits just above them.
static inline void k_leave(V *t, int n) {
  k_clear(t, 0, n);
  t[0] = k_move(&t[n]);
}

static inline void k_take(V *t, V *args, int n) {
  for (int i = 0; i < n; i++) t[i] = k_move(&args[i]);
}

extern const KBuiltin k_min, k_max, k_abs;

// Operators.
typedef enum { K_EQ, K_NE, K_LT, K_GT, K_LE, K_GE, K_ADD, K_SUB, K_MUL, K_DIV, K_REM } KOp;
void k_binary(V *s, KOp op, int line, int col);
void k_not(V *s, int line, int col);
// Checks an operand of `&&` or `||` and returns it.
bool k_operand(V v, const char *op, int line, int col);
bool k_if(V v, int line, int col);

// Loops. `k_cap` consumes the cap. `k_while` says whether to run the body again.
int64_t k_cap(V *s, int line, int col);
bool k_while(V condition, int64_t done, int64_t cap, int line, int col);

// Calls. The callee is in s[0], s[1] is for the runtime, and the arguments start at s[2].
void k_call(V *s, int argc, int line, int col);
// `labels` has one entry per argument, NULL for a positional one.
void k_call_labeled(V *s, int argc, KName *const *labels, int line, int col);
// Reads a field, as in `value.name`.
void k_field(V *s, KName *name, int line, int col);

// Tests.
void k_expect_equal(V *s, KStr *source, int line, int col);
void k_expect_op(V *s, KOp op, int op_line, int op_col, KStr *source, int line, int col);
void k_expect_true(V *s, KStr *source, int line, int col);
_Noreturn void k_expect_value(V *s, KStr *source, int line, int col);

#endif
