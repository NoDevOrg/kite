// Values, operators, methods, traps and the test runner for programs from `kite emit-program`.
// Every message here has to match compiler/interpreter.kite. ./program-check.sh compares them.
#define _POSIX_C_SOURCE 200809L
#include "kite.h"

#ifndef __wasi__
#include <pthread.h>
#endif
#include <setjmp.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#define MAX_DEPTH 100000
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

// Small blocks that were given back, by their size in units of 16 bytes. A program makes and drops such a block for
// almost every value, and taking one from here is faster than malloc: the interpreter runs the compiler's tests in 13%
// less time. The address sanitizer needs to see each block, so there every one comes from malloc. At most
// BLOCKS_KEPT of each size stay here, which is 4 MB in all. Only one thread at a time runs Kite code.
#if defined(__SANITIZE_ADDRESS__)
#define KEEPS_BLOCKS 0
#elif defined(__has_feature)
#if __has_feature(address_sanitizer)
#define KEEPS_BLOCKS 0
#endif
#endif
#ifndef KEEPS_BLOCKS
#define KEEPS_BLOCKS 1
#endif
#define BLOCK_UNIT 16
#define BLOCK_SIZES 12
#define BLOCKS_KEPT 4096
typedef struct Block {
  struct Block *next;
} Block;
static Block *kept[BLOCK_SIZES];
static int kept_count[BLOCK_SIZES];

// Memory for an object. `give_block` has to get the same size.
static inline void *take_block(size_t size) {
  size_t units = (size + BLOCK_UNIT - 1) / BLOCK_UNIT;
  if (!KEEPS_BLOCKS || units >= BLOCK_SIZES) return allocate(size);
  Block *block = kept[units];
  if (!block) return allocate(units * BLOCK_UNIT);
  kept[units] = block->next;
  kept_count[units]--;
  return block;
}

static inline void give_block(void *p, size_t size) {
  size_t units = (size + BLOCK_UNIT - 1) / BLOCK_UNIT;
  if (!KEEPS_BLOCKS || units >= BLOCK_SIZES || kept_count[units] == BLOCKS_KEPT) {
    free(p);
    return;
  }
  Block *block = p;
  block->next = kept[units];
  kept[units] = block;
  kept_count[units]++;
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

static void add_spaces(Buffer *b, int64_t n) {
  while (n-- > 0) add_bytes(b, " ", 1);
}

// A string whose bytes the caller fills in.
static KStr *new_string(size_t size) {
  KStr *s = take_block(sizeof *s + size);
  *s = (KStr){.head = {.refs = 1, .kind = K_STR}, .size = (int64_t)size, .bytes = (char *)(s + 1)};
  return s;
}

static char *string_bytes(KStr *s) { return (char *)(s + 1); }

static V string_of(const char *bytes, size_t size) {
  KStr *s = new_string(size);
  if (size) memcpy(string_bytes(s), bytes, size);
  return k_str(s);
}

struct KMethod {
  KObj head;
  V receiver;
  KName *name;
};

static V data_value(KData *d) { return (V){.kind = d->head.kind, .data = d}; }

// How many items follow a KData in its own block. More than that, and a list that grows, have a block of their own.
#define ITEMS_INSIDE 8
static V *items_inside(KData *d) { return (V *)(d + 1); }

// Items with room for `capacity` of them. The caller fills in `items` and `count`.
static KData *new_data(KKind kind, int64_t capacity) {
  bool inside = capacity > 0 && capacity <= ITEMS_INSIDE;
  KData *d = take_block(sizeof *d + (inside ? (size_t)capacity * sizeof(V) : 0));
  *d = (KData){.head = {.refs = 1, .kind = kind}, .inside = inside ? (int)capacity : 0, .capacity = capacity};
  if (inside) d->items = items_inside(d);
  else if (capacity) d->items = allocate((size_t)capacity * sizeof(V));
  return d;
}

// Adds an item, which must already be owned.
static void push(KData *d, V item) {
  if (d->count == d->capacity) {
    d->capacity = d->capacity * 2 + 4;
    if (d->inside && d->items == items_inside(d)) {
      d->items = allocate((size_t)d->capacity * sizeof(V));
      memcpy(d->items, items_inside(d), (size_t)d->count * sizeof(V));
    } else {
      d->items = resize(d->items, (size_t)d->capacity * sizeof(V));
    }
  }
  d->items[d->count++] = item;
}

static void push_copies(KData *d, V *items, int64_t count) {
  for (int64_t i = 0; i < count; i++) push(d, k_dup(items[i]));
}

// The data in `slot`, copied first if anything else refers to it.
static KData *unique_data(V *slot) {
  KData *d = slot->data;
  if (d->head.refs == 1) return d;
  KData *copy = new_data(d->head.kind, d->count + 1);
  copy->tag = d->tag;
  push_copies(copy, d->items, d->count);
  k_set(slot, data_value(copy));
  return copy;
}

static V tuple_of(V a, V b) {
  KData *t = new_data(K_TUPLE, 2);
  push(t, a);
  push(t, b);
  return data_value(t);
}

V k_new_cell(void) {
  KCell *cell = take_block(sizeof *cell);
  *cell = (KCell){{{1}, K_CELL}, {.kind = K_EMPTY}};
  return (V){.kind = K_CELL, .cell = cell};
}

static void build(V *s, KKind kind, int n) {
  KData *d = new_data(kind, n);
  for (int i = 0; i < n; i++) push(d, k_move(&s[i]));
  s[0] = data_value(d);
}

void k_list(V *s, int n) { build(s, K_LIST, n); }
void k_tuple(V *s, int n) { build(s, K_TUPLE, n); }

void k_record(V *s, const KRecord *type) {
  build(s, K_RECORD, type->count);
  s[0].data->record = type;
}

const KCase kc_ok = {"ok", 1}, kc_err = {"err", 1}, kc_some = {"some", 1}, kc_none = {"none", 0};

static V variant_of(const KCase *c, V payload) {
  KData *d = new_data(K_VARIANT, 1);
  d->tag = c;
  push(d, payload);
  return data_value(d);
}

static V some(V v) { return variant_of(&kc_some, v); }

void k_closure(V *s, KCode code, int params, int captures) {
  KFn *f = take_block(sizeof *f + (size_t)captures * sizeof(V));
  *f = (KFn){.head = {.refs = 1, .kind = K_FN}, .code = code, .params = params, .captures = captures};
  k_take(f->captured, s, captures);
  s[0] = k_fn(f);
}

// Objects whose count reached zero, waiting to be freed. A list keeps long chains of values
// from recursing once per link.
static KObj *dying;
static bool draining;

static void free_dict(KDict *d);
static void clear_app(KApp *app);

static void free_object(KObj *obj) {
  size_t size = 0;
  switch (obj->kind) {
  case K_DICT:
  case K_SET:
    free_dict((KDict *)obj);
    free(obj);
    return;
  case K_LIST:
  case K_TUPLE:
  case K_RECORD:
  case K_VARIANT:
  case K_EFFECT:
  case K_NEXT: {
    KData *d = (KData *)obj;
    for (int64_t i = 0; i < d->count; i++) k_drop(&d->items[i]);
    if (!d->inside || d->items != items_inside(d)) free(d->items);
    size = sizeof *d + (size_t)d->inside * sizeof(V);
    break;
  }
  case K_METHOD:
    k_drop(&((KMethod *)obj)->receiver);
    size = sizeof(KMethod);
    break;
  case K_CELL:
    k_drop(&((KCell *)obj)->value);
    size = sizeof(KCell);
    break;
  case K_APP:
    clear_app((KApp *)obj);
    free(obj);
    return;
  case K_FN: {
    KFn *f = (KFn *)obj;
    k_clear(f->captured, 0, f->captures);
    size = sizeof *f + (size_t)f->captures * sizeof(V);
    break;
  }
  default: size = sizeof(KStr) + (size_t)((KStr *)obj)->size; break;
  }
  give_block(obj, size);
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

// The parts of a call that builtins and methods need.
typedef struct {
  const char *name;
  V *args;
  int argc;
  // Labeled arguments follow the positional ones.
  KName *const *labels;
  int labeled;
  int line, col;
} Call;

struct KBuiltin {
  const char *name;
  V (*run)(const KBuiltin *self, const Call *c);
};

// Whether a newline at `i` ends a line. After a carriage return it doesn't, because Swift reads
// the two as one character, which isn't equal to a newline.
static bool is_newline(const char *bytes, int64_t i) {
  return bytes[i] == '\n' && (i == 0 || bytes[i - 1] != '\r');
}

static void quote(Buffer *out, const KStr *s) {
  add_text(out, "\"");
  for (int64_t i = 0; i < s->size; i++) {
    switch (s->bytes[i]) {
    case '"': add_text(out, "\\\""); break;
    case '\\': add_text(out, "\\\\"); break;
    case '\n': add_text(out, is_newline(s->bytes, i) ? "\\n" : "\n"); break;
    case '\t': add_text(out, "\\t"); break;
    default: add_bytes(out, &s->bytes[i], 1);
    }
  }
  add_text(out, "\"");
}

static void render(Buffer *out, V v);
static void render_dict(Buffer *out, const KDict *d);

static void render_record(Buffer *out, const KData *d) {
  add_text(out, d->record->name);
  add_text(out, d->count ? " { " : " {");
  for (int64_t i = 0; i < d->count; i++) {
    if (i) add_text(out, ", ");
    add_text(out, d->record->fields[i]->text);
    add_text(out, ": ");
    render(out, d->items[i]);
  }
  add_text(out, d->count ? " }" : "}");
}

static void render_items(Buffer *out, const KData *d, const char *open, const char *close) {
  add_text(out, open);
  for (int64_t i = 0; i < d->count; i++) {
    if (i) add_text(out, ", ");
    render(out, d->items[i]);
  }
  add_text(out, close);
}

static const V *callback(const KData *effect);

static void render_effect(Buffer *out, const KData *d) {
  add_text(out, d->effect->name);
  add_text(out, "(");
  for (int64_t i = 0; i < d->count; i++) {
    if (i) add_text(out, ", ");
    if (&d->items[i] == callback(d)) add_text(out, "on: ");
    render(out, d->items[i]);
  }
  add_text(out, ")");
}

static void render_next(Buffer *out, const KData *d) {
  render(out, d->items[0]);
  for (int64_t i = 1; i < d->count; i++) {
    add_text(out, ".then(");
    render(out, d->items[i]);
    add_text(out, ")");
  }
}

// Prints a value as Kite source.
static void render(Buffer *out, V v) {
  switch (v.kind) {
  case K_LIST: render_items(out, v.data, "[", "]"); break;
  case K_TUPLE: render_items(out, v.data, "(", ")"); break;
  case K_RECORD: render_record(out, v.data); break;
  case K_VARIANT:
    add_text(out, v.data->tag->name);
    render_items(out, v.data, "(", ")");
    break;
  case K_CASE:
  case K_CONSTRUCTOR: add_text(out, v.tag->name); break;
  case K_DICT:
  case K_SET: render_dict(out, v.dict); break;
  case K_METHOD:
    add_text(out, "<method ");
    add_text(out, v.method->name->text);
    add_text(out, ">");
    break;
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
  case K_EFFECT: render_effect(out, v.data); break;
  case K_NEXT: render_next(out, v.data); break;
  case K_MODULE: add_text(out, "http"); break;
  case K_APP: add_text(out, "<app>"); break;
  case K_EMPTY:
  case K_MEMBER:
  case K_CELL: break;  // never the value of an expression
  }
}

// MARK: Traps

// Where a trap goes: the end of the test, or the innermost app.send that is running an update.
static jmp_buf *trap_target;
static int depth;
static char *stack_floor;

typedef struct {
  bool failed;
  int line, col;
  Buffer message;
} Outcome;

static Outcome outcome;

// Ends the running update or test. In `format`, %s is a C string, %k a KStr, %b a Buffer, %d an int64_t
// and %v a value printed as source.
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
    case 'b': {
      const Buffer *b = va_arg(args, Buffer *);
      add_bytes(&message, b->bytes, b->size);
      break;
    }
    case 'k': {
      const KStr *s = va_arg(args, KStr *);
      add_bytes(&message, s->bytes, (size_t)s->size);
      break;
    }
    }
  }
  va_end(args);
  outcome = (Outcome){true, line, col, message};
  longjmp(*trap_target, 1);
}

int64_t k_max_items = 1000000;

void k_set_max_items(int64_t items) {
  if (items >= 0 && items <= 1000000000) k_max_items = items;
}

static void check_size(int64_t count, const char *what, int line, int col) {
  if (count <= k_max_items) return;
  trap(line, col, "%s would hold %d items; a value can hold at most %d (--max-items)", what, count,
       k_max_items);
}

// MARK: Dicts

typedef struct {
  // The key as source, which is what makes two keys the same.
  KStr *text;
  uint64_t hash;
  V key, value;
} Entry;

// Entries in insertion order, and an open-addressed index of their positions. A set is a dict
// whose values are all unit.
struct KDict {
  KObj head;
  int64_t count, capacity;
  Entry *entries;
  int64_t index_size;  // a power of two, or zero
  int32_t *index;  // -1 for a free place
};

static V new_dict(KKind kind) {
  KDict *d = allocate(sizeof *d);
  *d = (KDict){.head = {.refs = 1, .kind = kind}};
  return (V){.kind = kind, .dict = d};
}

static void free_dict(KDict *d) {
  for (int64_t i = 0; i < d->count; i++) {
    V text = k_str(d->entries[i].text);
    k_drop(&text);
    k_drop(&d->entries[i].key);
    k_drop(&d->entries[i].value);
  }
  free(d->entries);
  free(d->index);
}

static void render_dict(Buffer *out, const KDict *d) {
  bool is_set = d->head.kind == K_SET;
  add_text(out, is_set ? "set()" : "dict()");
  for (int64_t i = 0; i < d->count; i++) {
    add_text(out, is_set ? ".add(" : ".set(");
    render(out, d->entries[i].key);
    if (!is_set) {
      add_text(out, ", ");
      render(out, d->entries[i].value);
    }
    add_text(out, ")");
  }
}

// The text of the key being looked up. `hash_key` fills it and `find` and `put` read it.
static Buffer key_text;

static uint64_t hash_key(V key) {
  key_text.size = 0;
  render(&key_text, key);
  uint64_t hash = 14695981039346656037u;
  for (size_t i = 0; i < key_text.size; i++) hash = (hash ^ (unsigned char)key_text.bytes[i]) * 1099511628211u;
  return hash ^ hash >> 32;
}

// The entry whose key has this text, or NULL.
static Entry *find_text(const KDict *d, uint64_t hash, const char *text, size_t size) {
  if (!d->count) return NULL;
  for (uint64_t at = hash;; at++) {
    int32_t i = d->index[at & (uint64_t)(d->index_size - 1)];
    if (i < 0) return NULL;
    Entry *e = &d->entries[i];
    if (e->hash == hash && (size_t)e->text->size == size && memcmp(e->text->bytes, text, size) == 0) return e;
  }
}

static Entry *find(const KDict *d, uint64_t hash) { return find_text(d, hash, key_text.bytes, key_text.size); }

static void index_entry(KDict *d, int64_t i) {
  uint64_t mask = (uint64_t)(d->index_size - 1), at = d->entries[i].hash & mask;
  while (d->index[at] >= 0) at = (at + 1) & mask;
  d->index[at] = (int32_t)i;
}

static void rebuild_index(KDict *d) {
  for (int64_t i = 0; i < d->index_size; i++) d->index[i] = -1;
  for (int64_t i = 0; i < d->count; i++) index_entry(d, i);
}

// Makes room for one more entry, keeping the index at most half full.
static void grow(KDict *d) {
  if (d->count < d->capacity) return;
  d->capacity = d->capacity * 2 + 4;
  d->entries = resize(d->entries, (size_t)d->capacity * sizeof(Entry));
  while (d->index_size < d->capacity * 2) d->index_size = d->index_size ? d->index_size * 2 : 8;
  d->index = resize(d->index, (size_t)d->index_size * sizeof(int32_t));
  rebuild_index(d);
}

// Sets the key last passed to `hash_key`. A key that's already there keeps its place, and the
// new key and value replace the old ones.
static void put(KDict *d, uint64_t hash, V key, V value) {
  Entry *e = find(d, hash);
  if (e) {
    k_set(&e->key, key);
    k_set(&e->value, value);
    return;
  }
  grow(d);
  d->entries[d->count] = (Entry){string_of(key_text.bytes, key_text.size).str, hash, key, value};
  index_entry(d, d->count++);
}

static void remove_entry(KDict *d, Entry *e) {
  V text = k_str(e->text);
  k_drop(&text);
  k_drop(&e->key);
  k_drop(&e->value);
  memmove(e, e + 1, (size_t)(d->entries + d->count - e - 1) * sizeof *e);
  d->count--;
  rebuild_index(d);
}

static KDict *unique_dict(V *slot) {
  KDict *d = slot->dict;
  if (d->head.refs == 1) return d;
  V copy = new_dict(d->head.kind);
  for (int64_t i = 0; i < d->count; i++) {
    const Entry *e = &d->entries[i];
    grow(copy.dict);
    copy.dict->entries[i] = (Entry){k_dup(k_str(e->text)).str, e->hash, k_dup(e->key), k_dup(e->value)};
    index_entry(copy.dict, copy.dict->count++);
  }
  k_set(slot, copy);
  return copy.dict;
}

// MARK: Equality

static bool same_effect(const KData *a, const KData *b);

static bool equal(V a, V b) {
  if (a.kind != b.kind) return false;
  switch (a.kind) {
  case K_UNIT:
  case K_MODULE: return true;
  case K_APP: return a.app == b.app;
  case K_EFFECT: return same_effect(a.data, b.data);
  case K_INT:
  case K_BOOL: return a.i == b.i;
  case K_STR: return same_string(a.str, b.str);
  case K_CASE:
  case K_CONSTRUCTOR: return a.tag == b.tag;
  case K_DICT:
  case K_SET:
    if (a.dict->count != b.dict->count) return false;
    for (int64_t i = 0; i < a.dict->count; i++) {
      const Entry *e = &a.dict->entries[i];
      const Entry *other = find_text(b.dict, e->hash, e->text->bytes, (size_t)e->text->size);
      if (!other || !equal(e->value, other->value)) return false;
    }
    return true;
  case K_RECORD:
  case K_VARIANT:
    if (a.data->tag != b.data->tag) return false;
    // fall through
  case K_LIST:
  case K_TUPLE:
  case K_NEXT:
    if (a.data->count != b.data->count) return false;
    for (int64_t i = 0; i < a.data->count; i++) {
      if (!equal(a.data->items[i], b.data->items[i])) return false;
    }
    return true;
  default: return false;  // functions are never equal, not even to themselves
  }
}

// Natural order: Ints, Strings, Bools, and lists and tuples of those. Returns false for values
// that don't compare.
static bool compare(V a, V b, int *order) {
  *order = 0;
  if (a.kind != b.kind) return false;
  switch (a.kind) {
  case K_INT:
  case K_BOOL: *order = (a.i > b.i) - (a.i < b.i); return true;
  case K_STR: *order = compare_strings(a.str, b.str); return true;
  case K_LIST:
  case K_TUPLE: {
    int64_t n = a.data->count, m = b.data->count;
    for (int64_t i = 0; i < n && i < m; i++) {
      if (!compare(a.data->items[i], b.data->items[i], order)) return false;
      if (*order) return true;
    }
    *order = (n > m) - (n < m);
    return true;
  }
  default: return false;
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

static V add_lists(V *a, V *b, int line, int col) {
  check_size(a->data->count + b->data->count, "this list", line, col);
  push_copies(unique_data(a), b->data->items, b->data->count);
  return k_move(a);
}

void k_binary_slow(V *s, KOp op, int line, int col) {
  V a = s[0], b = s[1], result;
  if (op == K_EQ || op == K_NE) {
    result = k_bool(equal(a, b) == (op == K_EQ));
  } else if (a.kind == K_INT && b.kind == K_INT) {
    result = int_op(a.i, op, b.i, line, col);
  } else if (a.kind == K_STR && b.kind == K_STR && op == K_ADD) {
    result = add_strings(a.str, b.str, line, col);
  } else if (a.kind == K_LIST && b.kind == K_LIST && op == K_ADD) {
    result = add_lists(&s[0], &s[1], line, col);
  } else if (a.kind == K_STR && b.kind == K_STR && op < K_ADD) {
    result = k_bool(in_order(compare_strings(a.str, b.str), op));
  } else {
    trap(line, col, "can't apply '%s' to %v and %v", op_text[op], a, b);
  }
  k_clear(s, 0, 2);
  s[0] = result;
}

_Noreturn void k_bad_not(int line, int col) { trap(line, col, "'!' needs a Bool"); }

_Noreturn void k_bad_operand(V v, const char *op, int line, int col) {
  trap(line, col, "'%s' needs Bool operands, got %v", op, v);
}

_Noreturn void k_bad_if(int line, int col) { trap(line, col, "if needs a Bool condition"); }

_Noreturn void k_bad_cap(int line, int col) { trap(line, col, "a while loop's cap must be an Int of 0 or more"); }

// The condition isn't a Bool, or the loop has had all its rounds.
_Noreturn void k_bad_while(V condition, int64_t cap, int line, int col) {
  if (condition.kind != K_BOOL) trap(line, col, "while needs a Bool condition");
  trap(line, col, "while loop at %d:%d hit its cap of %d iterations", (int64_t)line, (int64_t)col, cap);
}

_Noreturn void k_bad_for(V list, int line, int col) {
  trap(line, col, "for needs a List, got %v; use s.chars() for a String, d.entries() for a Dict and s.items() for a Set", list);
}

_Noreturn void k_no_match(V v, const char *what, int line, int col) {
  trap(line, col, "%s pattern doesn't match %v", what, v);
}

_Noreturn void k_no_arm(V v, int line, int col) { trap(line, col, "no arm matched %v", v); }

bool k_is_string(V v, const KStr *s) { return v.kind == K_STR && same_string(v.str, s); }

bool k_try(V *s, int line, int col) {
  if (k_is_variant(s[0], &kc_ok) || k_is_variant(s[0], &kc_some)) {
    k_set(&s[0], k_dup(s[0].data->items[0]));
    return false;
  }
  if (k_is_variant(s[0], &kc_err) || k_is_case(s[0], &kc_none)) return true;
  trap(line, col, "? needs a Result or an Option, got %v", s[0]);
}

// MARK: Indexing

static V *item_at(KData *list, int64_t i, int line, int col) {
  if (i < 0 || i >= list->count) {
    trap(line, col, "index %d is out of range for a list of %d item(s)", i, list->count);
  }
  return &list->items[i];
}

void k_index_slow(V *s, int line, int col) {
  switch (s[0].kind) {
  case K_LIST: break;
  case K_STR: trap(line, col, "Strings can't be indexed; index their characters with s.chars()[i]");
  case K_DICT: trap(line, col, "Dicts can't be indexed; d.get(key) returns an Option");
  case K_TUPLE: trap(line, col, "tuples can't be indexed; read fields with t.0, t.1");
  default: trap(line, col, "%v can't be indexed", s[0]);
  }
  if (s[1].kind != K_INT) trap(line, col, "a list index must be an Int, got %v", s[1]);
  k_set(&s[0], k_dup(*item_at(s[0].data, s[1].i, line, col)));
}

void k_set_index_slow(V *variable, V *s, int n, int line, int col) {
  V *target = variable;
  for (int k = 0; k < n; k++) {
    if (target->kind != K_LIST) {
      trap(line, col, "only list items can be assigned with [i], not items of %v", *target);
    }
    if (s[k].kind != K_INT) trap(line, col, "an index must be an Int");
    item_at(target->data, s[k].i, line, col);
    target = &unique_data(target)->items[s[k].i];
  }
  k_set(target, k_move(&s[n]));
  k_clear(s, 0, n);
}

// MARK: Builtins

static void need_ints(const KBuiltin *self, int arity, const Call *c) {
  bool ok = c->argc == arity && !c->labeled;
  for (int i = 0; i < c->argc; i++) ok = ok && c->args[i].kind == K_INT;
  if (!ok) trap(c->line, c->col, "%s takes %d Int(s)", self->name, (int64_t)arity);
}

static V run_min(const KBuiltin *self, const Call *c) {
  need_ints(self, 2, c);
  return c->args[1].i < c->args[0].i ? c->args[1] : c->args[0];
}

static V run_max(const KBuiltin *self, const Call *c) {
  need_ints(self, 2, c);
  return c->args[1].i > c->args[0].i ? c->args[1] : c->args[0];
}

static V run_abs(const KBuiltin *self, const Call *c) {
  need_ints(self, 1, c);
  if (c->args[0].i == INT64_MIN) trap(c->line, c->col, "integer overflow in abs");
  return k_int(c->args[0].i < 0 ? -c->args[0].i : c->args[0].i);
}

static V run_range(const KBuiltin *self, const Call *c) {
  (void)self;
  if (c->argc != 2 || c->labeled || c->args[0].kind != K_INT || c->args[1].kind != K_INT) {
    trap(c->line, c->col, "range takes (from, to) and counts from up to, not including, to");
  }
  int64_t from = c->args[0].i, to = c->args[1].i, count;
  if (from >= to) return data_value(new_data(K_LIST, 0));
  if (__builtin_sub_overflow(to, from, &count)) count = INT64_MAX;
  if (count > k_max_items) {
    char what[64];
    snprintf(what, sizeof what, "range(%lld, %lld)", (long long)from, (long long)to);
    check_size(count, what, c->line, c->col);
  }
  KData *list = new_data(K_LIST, count);
  for (int64_t i = from; i < to; i++) push(list, k_int(i));
  return data_value(list);
}

const KBuiltin k_min = {"min", run_min}, k_max = {"max", run_max}, k_abs = {"abs", run_abs};
const KBuiltin k_range = {"range", run_range};

static V run_dict(const KBuiltin *self, const Call *c) {
  (void)self;
  if (c->argc || c->labeled) trap(c->line, c->col, "dict() takes no arguments; add entries with .set(key, value)");
  return new_dict(K_DICT);
}

static V run_set(const KBuiltin *self, const Call *c) {
  (void)self;
  if (c->argc || c->labeled) trap(c->line, c->col, "set() takes no arguments; add items with .add(item)");
  return new_dict(K_SET);
}

const KBuiltin k_dict = {"dict", run_dict}, k_empty_set = {"set", run_set};

// MARK: Fields

#define METHODS(X) \
  X(append) X(set) X(drop_last) X(remove) X(add) \
  X(with) X(then) X(map) X(filter) X(send) X(expect_effect) X(respond) X(expect_failure) \
  X(at) X(slice) X(reverse) X(fold) X(sort) X(sort_by) X(contains) X(join) \
  X(chars) X(lower) X(is_alnum) X(to_int) X(to_string) X(get) X(has) X(keys) X(values) \
  X(enumerated) X(entries) X(or) X(or_err) X(first) X(last) X(any) X(all) X(sum) X(items) \
  X(bytes) X(decode_utf8)

#define ID(name) M_##name,
// M_count is the field `count`, which isn't a method.
typedef enum { M_unresolved, METHODS(ID) M_unknown, M_count = K_COUNT } Method;
#define TEXT(name) #name,
static const char *const method_names[] = {"", METHODS(TEXT)};
_Static_assert((int)M_append == K_APPEND && (int)M_set == K_SET_ITEM && (int)M_drop_last == K_DROP_LAST && M_unknown < M_count,
               "kite.h has other numbers for these methods");

// The number for a name. It's a method only if it's below M_unknown.
static Method method_of(KName *name) {
  int m = k_name_method(name);
  if (m == M_unresolved) {
    m = 1;
    while (m < M_unknown && strcmp(method_names[m], name->text) != 0) m++;
    if (strcmp(name->text, "count") == 0) m = M_count;
    name->numbers |= (uint32_t)m;
  }
  return (Method)m;
}

static bool parse_int(const char *bytes, int64_t size, int64_t *result);

static const KBuiltin k_http_get, k_http_post;
static V app_state(const KApp *app);

// Reads a field into `out`. Returns false when `name` is a method, and traps when it's neither.
static bool read_field(V v, KName *name, V *out, int line, int col) {
  int64_t i;
  if (v.kind == K_RECORD) {
    const KRecord *type = v.data->record;
    for (i = 0; i < type->count; i++) {
      if (type->fields[i] != name) continue;
      *out = k_dup(v.data->items[i]);
      if (i <= UINT16_MAX) name->numbers = (uint32_t)i << 16 | (uint32_t)k_name_method(name);
      return true;
    }
    if (method_of(name) < M_unknown) return false;
    Buffer fields = {0};
    for (i = 0; i < type->count; i++) {
      if (i) add_text(&fields, ", ");
      add_text(&fields, type->fields[i]->text);
    }
    trap(line, col, "%s has no field '%s'; its fields are %b", type->name, name->text, &fields);
  }
  if (v.kind == K_MODULE) {
    bool get = strcmp(name->text, "get") == 0;
    if (!get && strcmp(name->text, "post") != 0) {
      trap(line, col, "http has no '%s'; it has get and post", name->text);
    }
    *out = k_builtin(get ? &k_http_get : &k_http_post);
    return true;
  }
  if (v.kind == K_APP && strcmp(name->text, "state") == 0) {
    *out = k_dup(app_state(v.app));
    return true;
  }
  bool count = method_of(name) == M_count;
  if ((v.kind == K_DICT || v.kind == K_SET) && count) {
    *out = k_int(v.dict->count);
    return true;
  }
  if (v.kind == K_LIST && count) {
    *out = k_int(v.data->count);
    return true;
  }
  if (v.kind == K_STR && count) {
    *out = k_int(character_count(v.str->bytes, v.str->size));
    return true;
  }
  if (v.kind == K_TUPLE && parse_int(name->text, (int64_t)strlen(name->text), &i)) {
    if (i >= v.data->count) trap(line, col, "a %d-tuple has no field .%s", v.data->count, name->text);
    *out = k_dup(v.data->items[i]);
    return true;
  }
  if (method_of(name) >= M_unknown) trap(line, col, "%v has no field '%s'", v, name->text);
  return false;
}

void k_field_slow(V *s, KName *name, int line, int col) {
  V value;
  if (read_field(s[0], name, &value, line, col)) {
    k_set(&s[0], value);
    return;
  }
  KMethod *bound = take_block(sizeof *bound);
  *bound = (KMethod){{{1}, K_METHOD}, s[0], name};
  s[0] = (V){.kind = K_METHOD, .method = bound};
}

void k_member(V *s, KName *name, int line, int col) {
  V value;
  if (read_field(s[0], name, &value, line, col)) {
    k_set(&s[0], value);
  } else {
    s[1] = (V){.kind = K_MEMBER, .name = name};
  }
}

// MARK: Sorting

static void call(V *s, int argc, KName *const *labels, int labeled, int line, int col);

// Calls `f` with `n` arguments, which it takes over.
static V apply(V f, int n, V a, V b, int line, int col) {
  V s[4] = {k_dup(f), k_unit(), a, b};
  call(s, n, NULL, 0, line, col);
  return s[0];
}

typedef struct {
  V *keys;
  int line, col;
} Sort;

typedef struct {
  int64_t start, end;
} Run;

// Whether item `i` goes before item `j`. Equal keys keep their order, so no two items tie.
static bool before(const Sort *s, int64_t i, int64_t j) {
  int order;
  if (!compare(s->keys[i], s->keys[j], &order)) {
    trap(s->line, s->col, "can't sort: %v and %v don't compare", s->keys[i], s->keys[j]);
  }
  return order ? order < 0 : i < j;
}

static void reverse_run(int64_t *order, Run run) {
  for (int64_t i = run.start, j = run.end - 1; i < j; i++, j--) {
    int64_t swapped = order[i];
    order[i] = order[j];
    order[j] = swapped;
  }
}

// The ascending run at `start`, reversing it first if it descends.
static Run next_run(const Sort *s, int64_t *order, int64_t start, int64_t end) {
  int64_t i = start + 1;
  if (i >= end) return (Run){start, end};
  bool descending = before(s, order[i], order[i - 1]);
  do i++;
  while (i < end && before(s, order[i], order[i - 1]) == descending);
  Run run = {start, i};
  if (descending) reverse_run(order, run);
  return run;
}

static void insertion_sort(const Sort *s, int64_t *order, int64_t start, int64_t sorted, int64_t end) {
  for (; sorted < end; sorted++) {
    for (int64_t i = sorted; i > start && before(s, order[i], order[i - 1]); i--) {
      int64_t swapped = order[i];
      order[i] = order[i - 1];
      order[i - 1] = swapped;
    }
  }
}

// Merges the runs at `at - 1` and `at`.
static void merge_runs(const Sort *s, int64_t *order, int64_t *space, Run *runs, int *count, int at) {
  int64_t low = runs[at - 1].start, middle = runs[at].start, high = runs[at].end;
  int64_t lows = middle - low, highs = high - middle;
  if (lows < highs) {
    memcpy(space, order + low, (size_t)lows * sizeof *space);
    int64_t i = 0, j = middle, to = low;
    while (i < lows && j < high) order[to++] = before(s, order[j], space[i]) ? order[j++] : space[i++];
    while (i < lows) order[to++] = space[i++];
  } else {
    memcpy(space, order + middle, (size_t)highs * sizeof *space);
    int64_t i = highs, j = middle, to = high;
    while (i > 0 && j > low) order[--to] = before(s, space[i - 1], order[j - 1]) ? order[--j] : space[--i];
    while (i > 0) order[--to] = space[--i];
  }
  runs[at - 1].end = high;
  memmove(&runs[at], &runs[at + 1], (size_t)(*count - at - 1) * sizeof *runs);
  (*count)--;
}

static int64_t run_size(const Run *runs, int i) { return runs[i].end - runs[i].start; }

// Sorts `items` by `keys`, which has as many. The steps follow the sort in Swift 6's standard
// library (stdlib/public/core/Sort.swift), because the first pair it finds that doesn't compare
// is the pair the error names.
static V sorted(KData *items, V *keys, int line, int col) {
  Sort s = {keys, line, col};
  int64_t n = items->count;
  int64_t *order = allocate((size_t)n * 2 * sizeof *order), *space = order + n;
  for (int64_t i = 0; i < n; i++) order[i] = i;
  int64_t shortest = n;
  if (n >= 64) {
    int shift = 58 - __builtin_clzll((unsigned long long)n);
    shortest = (n >> shift) + ((n & ((1LL << shift) - 1)) != 0);
  }
  Run runs[64];
  int count = 0;
  // Swift sorts a list this short by insertion alone, without looking for a run first.
  if (n <= shortest) insertion_sort(&s, order, 0, 1, n);
  for (int64_t start = n <= shortest ? n : 0; start < n; start = runs[count - 1].end) {
    Run run = next_run(&s, order, start, n);
    if (run.end < n && run.end - start < shortest) {
      int64_t end = start + shortest < n ? start + shortest : n;
      insertion_sort(&s, order, start, run.end, end);
      run.end = end;
    }
    runs[count++] = run;
    if (run.end == n) break;
    while (count > 1) {
      int last = count - 1;
      if ((last >= 3 && run_size(runs, last - 3) <= run_size(runs, last - 2) + run_size(runs, last - 1)) ||
          (last >= 2 && run_size(runs, last - 2) <= run_size(runs, last - 1) + run_size(runs, last))) {
        if (run_size(runs, last - 2) < run_size(runs, last)) last--;
      } else if (run_size(runs, last - 1) > run_size(runs, last)) {
        break;
      }
      merge_runs(&s, order, space, runs, &count, last);
    }
  }
  while (count > 1) merge_runs(&s, order, space, runs, &count, count - 1);
  KData *result = new_data(K_LIST, n);
  for (int64_t i = 0; i < n; i++) push(result, k_dup(items->items[order[i]]));
  free(order);
  return data_value(result);
}

// MARK: Methods

static void need_args(const Call *c, int n) {
  static const char *const shapes[] = {"no arguments", "one argument", "two arguments"};
  if (c->argc != n || c->labeled) trap(c->line, c->col, "%s takes %s", c->name, shapes[n]);
}

// The methods that also run in place count their arguments themselves and ignore labels.
static void need_shape(const Call *c, int n, const char *shape) {
  if (c->argc != n) trap(c->line, c->col, "%s takes %s", c->name, shape);
}

_Noreturn static void no_method(V receiver, const Call *c) {
  trap(c->line, c->col, "%v has no method '%s'", receiver, c->name);
}

// Runs a method that returns a changed copy of its receiver, changing `target` itself when
// nothing else refers to it. Checks everything that can fail before it changes anything.
static void change(V *target, Method m, const Call *c) {
  V *args = c->args;
  if (target->kind == K_LIST && m == M_append) {
    need_shape(c, 1, "one item");
    check_size(target->data->count + 1, "this list", c->line, c->col);
    push(unique_data(target), k_move(&args[0]));
  } else if (target->kind == K_LIST && m == M_set) {
    need_shape(c, 2, "(index, value)");
    if (args[0].kind != K_INT) trap(c->line, c->col, "set needs an Int index");
    item_at(target->data, args[0].i, c->line, c->col);
    k_set(&unique_data(target)->items[args[0].i], k_move(&args[1]));
  } else if (target->kind == K_LIST && m == M_drop_last) {
    need_shape(c, 0, "no arguments");
    KData *list = unique_data(target);
    if (list->count) k_drop(&list->items[--list->count]);
  } else if ((target->kind == K_DICT && m == M_set) || (target->kind == K_SET && m == M_add)) {
    bool is_set = target->kind == K_SET;
    need_shape(c, is_set ? 1 : 2, is_set ? "one item" : "(key, value)");
    uint64_t hash = hash_key(args[0]);
    if (!find(target->dict, hash)) {
      check_size(target->dict->count + 1, is_set ? "this set" : "this dict", c->line, c->col);
    }
    KDict *d = unique_dict(target);
    put(d, hash, k_move(&args[0]), is_set ? k_unit() : k_move(&args[1]));
  } else if ((target->kind == K_DICT || target->kind == K_SET) && m == M_remove) {
    need_shape(c, 1, target->kind == K_SET ? "one item" : "one key");
    uint64_t hash = hash_key(args[0]);
    if (find(target->dict, hash)) {
      KDict *d = unique_dict(target);
      remove_entry(d, find(d, hash));
    }
  } else {
    no_method(*target, c);
  }
}

void k_update(V *variable, KName *name, V *args, int argc, int line, int col) {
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
  Call c = {.name = name->text, .args = args, .argc = argc, .line = line, .col = col};
  change(variable, method_of(name), &c);
  k_clear(args, 0, argc);
}

static bool test_item(const Call *c, V item) {
  V result = apply(c->args[0], 1, k_dup(item), k_unit(), c->line, c->col);
  if (result.kind != K_BOOL) trap(c->line, c->col, "%s's function must return a Bool", c->name);
  return result.i;
}

// The bounds of a slice, clamped to 0...count.
static void slice_bounds(const Call *c, int64_t count, int64_t *from, int64_t *to) {
  need_args(c, 2);
  if (c->args[0].kind != K_INT || c->args[1].kind != K_INT) {
    trap(c->line, c->col, "slice takes (from, to) Ints");
  }
  int64_t a = c->args[0].i, b = c->args[1].i;
  *from = a < 0 ? 0 : a > count ? count : a;
  *to = b < *from ? *from : b > count ? count : b;
}

static V join(KData *list, const Call *c) {
  need_args(c, 1);
  if (c->args[0].kind != K_STR) trap(c->line, c->col, "join takes a String separator");
  const KStr *separator = c->args[0].str;
  int64_t size = 0;
  for (int64_t i = 0; i < list->count; i++) {
    if (list->items[i].kind != K_STR) {
      trap(c->line, c->col, "join needs a list of Strings, found %v", list->items[i]);
    }
    size += list->items[i].str->size;
  }
  // The interpreter counts a separator per item, not per gap.
  check_size(size + separator->size * list->count, "this String", c->line, c->col);
  Buffer out = {0};
  for (int64_t i = 0; i < list->count; i++) {
    if (i) add_bytes(&out, separator->bytes, (size_t)separator->size);
    add_bytes(&out, list->items[i].str->bytes, (size_t)list->items[i].str->size);
  }
  V joined = string_of(out.bytes, out.size);
  free(out.bytes);
  return joined;
}

// How many bytes of `bytes` form one valid character at its start. If none do, returns 0 and sets
// `bad` to the size of the part that one U+FFFD stands for: the longest start of a character that
// isn't finished, or a single byte.
static int character_size(const unsigned char *bytes, size_t size, int *bad) {
  unsigned char first = bytes[0], low = 0x80, high = 0xBF;
  int length = first < 0x80 ? 1 : first < 0xC2 ? 0 : first < 0xE0 ? 2 : first < 0xF0 ? 3 : first < 0xF5 ? 4 : 0;
  // The second byte has a smaller range after these, which rules out overlong forms, surrogates
  // and anything past U+10FFFF.
  if (first == 0xE0) low = 0xA0;
  if (first == 0xED) high = 0x9F;
  if (first == 0xF0) low = 0x90;
  if (first == 0xF4) high = 0x8F;
  int i = 1;
  for (; i < length; i++) {
    if ((size_t)i >= size || bytes[i] < low || bytes[i] > high) break;
    low = 0x80, high = 0xBF;
  }
  *bad = i;
  return i == length ? length : 0;
}

static V decode_utf8(const KData *list, const Call *c) {
  need_args(c, 0);
  size_t size = (size_t)list->count;
  unsigned char *bytes = allocate(size);
  for (size_t i = 0; i < size; i++) {
    V item = list->items[i];
    if (item.kind != K_INT || item.i < 0 || item.i > 255) {
      trap(c->line, c->col, "decode_utf8 needs a list of bytes, Ints from 0 to 255, found %v", item);
    }
    bytes[i] = (unsigned char)item.i;
  }
  Buffer out = {0};
  for (size_t i = 0; i < size;) {
    int bad, length = character_size(bytes + i, size - i, &bad);
    if (length) add_bytes(&out, (const char *)bytes + i, (size_t)length);
    else add_text(&out, "\xEF\xBF\xBD");
    i += (size_t)(length ? length : bad);
  }
  free(bytes);
  check_size((int64_t)out.size, "this String", c->line, c->col);
  V text = string_of(out.bytes, out.size);
  free(out.bytes);
  return text;
}

static V sum(const KData *list, const Call *c) {
  need_args(c, 0);
  int64_t total = 0;
  for (int64_t i = 0; i < list->count; i++) {
    if (list->items[i].kind != K_INT) trap(c->line, c->col, "sum needs a list of Ints");
    if (__builtin_add_overflow(total, list->items[i].i, &total)) {
      trap(c->line, c->col, "integer overflow in sum");
    }
  }
  return k_int(total);
}

static V list_method(V receiver, Method m, const Call *c) {
  KData *list = receiver.data;
  V *args = c->args;
  int64_t n = list->count;
  switch (m) {
  case M_map: {
    need_args(c, 1);
    KData *out = new_data(K_LIST, n);
    for (int64_t i = 0; i < n; i++) push(out, apply(args[0], 1, k_dup(list->items[i]), k_unit(), c->line, c->col));
    return data_value(out);
  }
  case M_filter: {
    need_args(c, 1);
    KData *out = new_data(K_LIST, 0);
    for (int64_t i = 0; i < n; i++) {
      if (test_item(c, list->items[i])) push(out, k_dup(list->items[i]));
    }
    return data_value(out);
  }
  case M_any:
  case M_all: {
    need_args(c, 1);
    bool stop = m == M_any;
    for (int64_t i = 0; i < n; i++) {
      if (test_item(c, list->items[i]) == stop) return k_bool(stop);
    }
    return k_bool(!stop);
  }
  case M_fold: {
    need_args(c, 2);
    V total = k_move(&args[0]);
    for (int64_t i = 0; i < n; i++) total = apply(args[1], 2, total, k_dup(list->items[i]), c->line, c->col);
    return total;
  }
  case M_sum: return sum(list, c);
  case M_enumerated: {
    need_args(c, 0);
    KData *out = new_data(K_LIST, n);
    for (int64_t i = 0; i < n; i++) push(out, tuple_of(k_int(i), k_dup(list->items[i])));
    return data_value(out);
  }
  case M_slice: {
    int64_t from, to;
    slice_bounds(c, n, &from, &to);
    KData *out = new_data(K_LIST, to - from);
    // An empty list has no items to point into, and C doesn't allow NULL + 0.
    if (to > from) push_copies(out, list->items + from, to - from);
    return data_value(out);
  }
  case M_reverse: {
    need_args(c, 0);
    KData *out = new_data(K_LIST, n);
    for (int64_t i = n - 1; i >= 0; i--) push(out, k_dup(list->items[i]));
    return data_value(out);
  }
  case M_sort:
    need_args(c, 0);
    return sorted(list, list->items, c->line, c->col);
  case M_sort_by: {
    need_args(c, 1);
    KData *keys = new_data(K_LIST, n);
    for (int64_t i = 0; i < n; i++) push(keys, apply(args[0], 1, k_dup(list->items[i]), k_unit(), c->line, c->col));
    V result = sorted(list, keys->items, c->line, c->col), used = data_value(keys);
    k_drop(&used);
    return result;
  }
  case M_at: {
    need_args(c, 1);
    if (args[0].kind != K_INT) trap(c->line, c->col, "at needs an Int index");
    int64_t i = args[0].i;
    return i >= 0 && i < n ? some(k_dup(list->items[i])) : k_case(&kc_none);
  }
  case M_first:
  case M_last:
    need_args(c, 0);
    return n ? some(k_dup(list->items[m == M_first ? 0 : n - 1])) : k_case(&kc_none);
  case M_contains:
    need_args(c, 1);
    for (int64_t i = 0; i < n; i++) {
      if (equal(list->items[i], args[0])) return k_bool(true);
    }
    return k_bool(false);
  case M_join: return join(list, c);
  case M_decode_utf8: return decode_utf8(list, c);
  default: no_method(receiver, c);
  }
}

// The byte offset `count` characters after the one at `start`.
static int64_t skip_characters(const KStr *s, int64_t start, int64_t count) {
  int64_t i = start;
  while (count-- > 0) {
    for (i++; i < s->size && !starts_character(s->bytes[i]);) i++;
  }
  return i;
}

static V string_method(V receiver, Method m, const Call *c) {
  const KStr *s = receiver.str;
  switch (m) {
  case M_chars: {
    need_args(c, 0);
    KData *out = new_data(K_LIST, 0);
    for (int64_t i = 0, end; i < s->size; i = end) {
      for (end = i + 1; end < s->size && !starts_character(s->bytes[end]);) end++;
      push(out, string_of(s->bytes + i, (size_t)(end - i)));
    }
    return data_value(out);
  }
  case M_bytes: {
    need_args(c, 0);
    check_size(s->size, "this list", c->line, c->col);
    KData *out = new_data(K_LIST, s->size);
    for (int64_t i = 0; i < s->size; i++) push(out, k_int((unsigned char)s->bytes[i]));
    return data_value(out);
  }
  case M_slice: {
    int64_t from, to;
    slice_bounds(c, character_count(s->bytes, s->size), &from, &to);
    int64_t start = skip_characters(s, 0, from), end = skip_characters(s, start, to - from);
    return string_of(s->bytes + start, (size_t)(end - start));
  }
  case M_lower: {
    need_args(c, 0);
    V lowered = string_of(s->bytes, (size_t)s->size);
    char *bytes = string_bytes(lowered.str);
    for (int64_t i = 0; i < s->size; i++) {
      if (bytes[i] >= 'A' && bytes[i] <= 'Z') bytes[i] += 'a' - 'A';
    }
    return lowered;
  }
  case M_is_alnum: {
    need_args(c, 0);
    bool all = s->size > 0;
    for (int64_t i = 0; i < s->size; i++) {
      char b = s->bytes[i];
      all = all && ((b >= 'a' && b <= 'z') || (b >= 'A' && b <= 'Z') || (b >= '0' && b <= '9'));
    }
    return k_bool(all);
  }
  case M_to_int: {
    need_args(c, 0);
    int64_t n;
    return parse_int(s->bytes, s->size, &n) ? some(k_int(n)) : k_case(&kc_none);
  }
  default: no_method(receiver, c);
  }
}

static V int_method(V receiver, Method m, const Call *c) {
  if (m != M_to_string) no_method(receiver, c);
  need_args(c, 0);
  Buffer digits = {0};
  add_int(&digits, receiver.i);
  V text = string_of(digits.bytes, digits.size);
  free(digits.bytes);
  return text;
}

static V dict_method(V receiver, Method m, const Call *c) {
  KDict *d = receiver.dict;
  bool is_set = receiver.kind == K_SET;
  if (m == M_has || (m == M_get && !is_set)) {
    need_args(c, 1);
    const Entry *e = find(d, hash_key(c->args[0]));
    if (m == M_has) return k_bool(e != NULL);
    return e ? some(k_dup(e->value)) : k_case(&kc_none);
  }
  if (is_set ? m != M_items : m != M_keys && m != M_values && m != M_entries) no_method(receiver, c);
  need_args(c, 0);
  KData *out = new_data(K_LIST, d->count);
  for (int64_t i = 0; i < d->count; i++) {
    const Entry *e = &d->entries[i];
    push(out, m == M_values ? k_dup(e->value)
         : m == M_entries ? tuple_of(k_dup(e->key), k_dup(e->value)) : k_dup(e->key));
  }
  return data_value(out);
}

// `or` and `or_err`, which any enum case can be asked for and only Option and Result have.
static V case_method(V receiver, Method m, const Call *c) {
  if (m != M_or && m != M_or_err) no_method(receiver, c);
  need_args(c, 1);
  bool is_some = k_is_variant(receiver, &kc_some), is_none = k_is_case(receiver, &kc_none);
  if (m == M_or) {
    if (is_some || k_is_variant(receiver, &kc_ok)) return k_dup(receiver.data->items[0]);
    if (is_none || k_is_variant(receiver, &kc_err)) return k_move(&c->args[0]);
    trap(c->line, c->col, "or works on an Option or a Result, not %v", receiver);
  }
  if (is_some) return variant_of(&kc_ok, k_dup(receiver.data->items[0]));
  if (is_none) return variant_of(&kc_err, k_move(&c->args[0]));
  trap(c->line, c->col, "or_err turns an Option into a Result, not %v", receiver);
}

static void with(V *record, const Call *c) {
  const KRecord *type = record->data->record;
  if (c->argc) trap(c->line, c->col, "with takes labeled values: %s.with(field: value)", type->name);
  for (int k = 0; k < c->labeled; k++) {
    int i = 0;
    while (i < type->count && type->fields[i] != c->labels[k]) i++;
    if (i == type->count) trap(c->line, c->col, "%s has no field '%s'", type->name, c->labels[k]->text);
    k_set(&unique_data(record)->items[i], k_move(&c->args[k]));
  }
}

// MARK: Effects and apps

static V run_http(const KBuiltin *self, const Call *c) {
  int arity = self == &k_http_get ? 1 : 2;
  bool ok = c->argc == arity && c->args[0].kind == K_STR;
  for (int i = 0; i < c->labeled; i++) ok = ok && strcmp(c->labels[i]->text, "on") == 0;
  if (!ok) {
    trap(c->line, c->col, "%s takes %s; on: is optional", self->name,
         arity == 1 ? "(url, on: action)" : "(url, body, on: action)");
  }
  KData *effect = new_data(K_EFFECT, arity + 1);
  effect->effect = self;
  for (int i = 0; i < arity; i++) push(effect, k_move(&c->args[i]));
  // The last of two labels with one name counts.
  if (c->labeled) push(effect, k_move(&c->args[arity + c->labeled - 1]));
  return data_value(effect);
}

static const KBuiltin k_http_get = {"http.get", run_http}, k_http_post = {"http.post", run_http};

// The `on:` value of an effect, or NULL.
static const V *callback(const KData *effect) {
  int arity = effect->effect == &k_http_get ? 1 : 2;
  return effect->count > arity ? &effect->items[arity] : NULL;
}

// An effect without `on:` matches one with any `on:`, so a test can leave it out.
static bool same_effect(const KData *a, const KData *b) {
  if (a->effect != b->effect) return false;
  const V *x = callback(a), *y = callback(b);
  int64_t arguments = a->count - (x != NULL);
  for (int64_t i = 0; i < arguments; i++) {
    if (!equal(a->items[i], b->items[i])) return false;
  }
  return !x || !y || equal(*x, *y);
}

// `value.then(effect, ...)`, which every value but http has. Labeled arguments are ignored.
static void then(V *s, const Call *c) {
  for (int i = 0; i < c->argc; i++) {
    if (c->args[i].kind != K_EFFECT) {
      trap(c->line, c->col, "then takes effects like http.get(url, on: action), not %v", c->args[i]);
    }
  }
  if (s[0].kind != K_NEXT) build(s, K_NEXT, 1);
  KData *next = unique_data(&s[0]);
  for (int i = 0; i < c->argc; i++) push(next, k_move(&c->args[i]));
}

// A running core inside a test.
struct KApp {
  KObj head;
  V state;
  V pending;  // a list of the effects the test hasn't finished with, oldest first
  int64_t asserted;  // how many of them, from the front, expect_effect has checked
  // Updates that were rolled back, oldest first, until the test checks them.
  Outcome *failures;
  int64_t failure_count;
};

// The apps of the running test, in the order they started. Each holds a reference.
static KData apps = {.head = {{1}, K_LIST}};

static V app_state(const KApp *app) { return app->state; }

static V run_start(const KBuiltin *self, const Call *c) {
  (void)self;
  if (c->argc != 1 || c->labeled) trap(c->line, c->col, "start takes one argument, the initial state");
  KApp *app = allocate(sizeof *app);
  *app = (KApp){.head = {{1}, K_APP}, .state = k_move(&c->args[0]), .pending = data_value(new_data(K_LIST, 0))};
  V value = {.kind = K_APP, .app = app};
  push(&apps, k_dup(value));
  return value;
}

const KBuiltin k_start = {"start", run_start};

// Lets go of everything an app holds.
static void clear_app(KApp *app) {
  k_drop(&app->state);
  k_drop(&app->pending);
  for (int64_t i = 0; i < app->failure_count; i++) free(app->failures[i].message.bytes);
  free(app->failures);
  app->failures = NULL;
  app->failure_count = 0;
}

// Ends the test's apps. Clearing them first lets go of apps that hold each other.
static void end_apps(void) {
  for (int64_t i = 0; i < apps.count; i++) clear_app(apps.items[i].app);
  while (apps.count) k_drop(&apps.items[--apps.count]);
}

// Calls `update` with a trap target of its own. Returns false if it trapped, and leaves the
// trap in `outcome`. What the update held then stays in memory until the program exits.
// Nothing here may change a local between setjmp and a trap.
static bool run_update(V update, V state, V action, V *result, int line, int col) {
  jmp_buf here, *outer = trap_target;
  const int outer_depth = depth;
  if (setjmp(here) == 0) {
    trap_target = &here;
    *result = apply(update, 2, k_dup(state), k_dup(action), line, col);
    trap_target = outer;
    return true;
  }
  trap_target = outer;
  depth = outer_depth;
  return false;
}

// Runs one action. A failed update adds nothing to the app but its failure. It doesn't undo
// what the update itself sent to this app or to another, as in the interpreter.
static void send(KApp *app, V action, int line, int col) {
  V update = k_app_update(), result;
  if (update.kind == K_EMPTY) trap(line, col, "app.send needs a top-level fn update(state, action)");
  if (run_update(update, app->state, action, &result, line, col)) {
    if (result.kind == K_NEXT) {
      push_copies(app->pending.data, result.data->items + 1, result.data->count - 1);
      k_set(&app->state, k_dup(result.data->items[0]));
      k_drop(&result);
    } else {
      k_set(&app->state, result);
    }
    return;
  }
  Outcome failure = outcome;
  outcome = (Outcome){0};
  Buffer message = {0};
  add_text(&message, "update(");
  render(&message, action);
  add_text(&message, ") failed and was rolled back: ");
  add_bytes(&message, failure.message.bytes, failure.message.size);
  free(failure.message.bytes);
  failure.message = message;
  app->failures = resize(app->failures, (size_t)(app->failure_count + 1) * sizeof failure);
  app->failures[app->failure_count++] = failure;
}

static void remove_pending(KApp *app, int64_t i) {
  KData *pending = app->pending.data;
  k_drop(&pending->items[i]);
  memmove(&pending->items[i], &pending->items[i + 1], (size_t)(pending->count - i - 1) * sizeof(V));
  pending->count--;
}

static void expect_effect(KApp *app, V wanted, int line, int col) {
  if (wanted.kind != K_EFFECT) trap(line, col, "expect_effect takes an effect, like http.get(\"/todos\")");
  const KData *pending = app->pending.data;
  if (app->asserted >= pending->count) {
    trap(line, col, "expected %v but no unchecked effects are pending", wanted);
  }
  V actual = pending->items[app->asserted];
  if (!same_effect(wanted.data, actual.data)) {
    trap(line, col, "the next effect doesn't match\n- expected %v\n+ actual   %v", wanted, actual);
  }
  // Nothing will answer an effect without `on:`, so the test is done with it.
  if (callback(actual.data)) app->asserted++;
  else remove_pending(app, app->asserted);
}

// Answers the oldest checked effect. It's gone before its `on:` runs, whose traps aren't an
// update's and aren't rolled back.
static void respond(KApp *app, V *response, int line, int col) {
  if (app->asserted == 0) {
    trap(line, col, "nothing to respond to; check an effect with app.expect_effect first");
  }
  V on = k_dup(*callback(app->pending.data->items[0].data));
  remove_pending(app, 0);
  app->asserted--;
  V action = apply(on, 1, k_move(response), k_unit(), line, col);
  k_drop(&on);
  send(app, action, line, col);
  k_drop(&action);
}

// Whether `text` holds `part`. Nothing holds the empty string, as in Swift's Foundation.
static bool holds(const Buffer *text, const KStr *part) {
  size_t size = (size_t)part->size;
  if (!size) return false;
  for (size_t i = 0; i + size <= text->size; i++) {
    if (memcmp(text->bytes + i, part->bytes, size) == 0) return true;
  }
  return false;
}

static void expect_failure(KApp *app, V wanted, int line, int col) {
  if (wanted.kind != K_STR) trap(line, col, "expect_failure takes part of the failure's message, as a String");
  if (!app->failure_count) {
    trap(line, col, "expected a failed update mentioning %v, but every update succeeded", wanted);
  }
  Outcome *first = &app->failures[0];
  if (!holds(&first->message, wanted.str)) {
    trap(line, col, "the next failed update doesn't mention %v\n+ actual   %b", wanted, &first->message);
  }
  free(first->message.bytes);
  memmove(first, first + 1, (size_t)--app->failure_count * sizeof *first);
}

static V app_method(V receiver, Method m, const Call *c) {
  if (m != M_send && m != M_expect_effect && m != M_respond && m != M_expect_failure) no_method(receiver, c);
  need_args(c, 1);
  if (m == M_send) send(receiver.app, c->args[0], c->line, c->col);
  if (m == M_expect_effect) expect_effect(receiver.app, c->args[0], c->line, c->col);
  if (m == M_respond) respond(receiver.app, &c->args[0], c->line, c->col);
  if (m == M_expect_failure) expect_failure(receiver.app, c->args[0], c->line, c->col);
  return k_unit();
}

// Fails a test that left an effect unanswered or a failed update unchecked.
static void check_apps(const KTest *test) {
  for (int64_t i = 0; i < apps.count; i++) {
    const KApp *app = apps.items[i].app;
    const KData *pending = app->pending.data;
    Buffer list = {0};
    for (int64_t k = 0; k < pending->count; k++) {
      add_text(&list, k ? "\n  " : "  ");
      render(&list, pending->items[k]);
    }
    if (pending->count) {
      trap(test->line, test->col,
           "the test ended with effects nobody handled:\n%b\ncheck each with app.expect_effect and answer it with "
           "app.respond",
           &list);
    }
    for (int64_t k = 0; k < app->failure_count; k++) {
      const Outcome *failure = &app->failures[k];
      add_text(&list, k ? "\n  " : "  ");
      add_bytes(&list, failure->message.bytes, failure->message.size);
      add_text(&list, " (at ");
      add_int(&list, failure->line);
      add_text(&list, ":");
      add_int(&list, failure->col);
      add_text(&list, ")");
    }
    if (app->failure_count) {
      trap(test->line, test->col,
           "the test ended with failed updates nobody checked:\n%b\ncheck each with app.expect_failure(\"part of the "
           "message\")",
           &list);
    }
  }
}

static void call_method(V *s, KName *name, const Call *c) {
  Method m = method_of(name);
  if (m >= M_append && m <= M_add) {
    change(&s[0], m, c);
    return;
  }
  if (m == M_then) {
    then(s, c);
    return;
  }
  switch (s[0].kind) {
  case K_LIST: k_set(&s[0], list_method(s[0], m, c)); break;
  case K_STR: k_set(&s[0], string_method(s[0], m, c)); break;
  case K_INT: k_set(&s[0], int_method(s[0], m, c)); break;
  case K_DICT:
  case K_SET: k_set(&s[0], dict_method(s[0], m, c)); break;
  case K_CASE:
  case K_VARIANT: k_set(&s[0], case_method(s[0], m, c)); break;
  case K_RECORD:
    if (m != M_with) no_method(s[0], c);
    with(&s[0], c);
    break;
  case K_APP: k_set(&s[0], app_method(s[0], m, c)); break;
  default: no_method(s[0], c);
  }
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

static void construct(V *s, int argc) {
  KData *d = new_data(K_VARIANT, argc);
  d->tag = s[0].tag;
  for (int i = 0; i < argc; i++) d->items[i] = k_move(&s[2 + i]);
  d->count = argc;
  s[0] = data_value(d);
}

// Calls s[0] with `argc` positional arguments and then `labeled` labeled ones.
static void call(V *s, int argc, KName *const *labels, int labeled, int line, int col) {
  V *args = s + 2;
  if (s[0].kind == K_METHOD && s[1].kind != K_MEMBER) {
    s[1] = (V){.kind = K_MEMBER, .name = s[0].method->name};
    k_set(&s[0], k_dup(s[0].method->receiver));
  }
  if (s[1].kind == K_MEMBER) {
    KName *name = k_move(&s[1]).name;
    Call c = {name->text, args, argc, labels, labeled, line, col};
    call_method(s, name, &c);
  } else if (s[0].kind == K_FN) {
    call_function(s, argc, labeled, line, col);
  } else if (s[0].kind == K_CONSTRUCTOR) {
    const KCase *tag = s[0].tag;
    if (labeled || argc != tag->arity) {
      trap(line, col, "%s takes %d value(s)", tag->name, (int64_t)tag->arity);
    }
    construct(s, argc);
  } else if (s[0].kind == K_BUILTIN) {
    Call c = {s[0].builtin->name, args, argc, labels, labeled, line, col};
    s[0] = s[0].builtin->run(s[0].builtin, &c);
  } else {
    trap(line, col, "%v is not a function", s[0]);
  }
  k_clear(args, 0, argc + labeled);
}

void k_call(V *s, int argc, int line, int col) {
  // `some.then(x)` is a call of a method, which k_member has left in the second slot.
  if (s[0].kind == K_CONSTRUCTOR && s[1].kind != K_MEMBER && s[0].tag->arity == argc) construct(s, argc);
  else call(s, argc, NULL, 0, line, col);
}

void k_call_labeled(V *s, int argc, KName *const *labels, int line, int col) {
  V values[argc];
  KName *names[argc];
  int positional = 0, labeled = 0;
  for (int i = 0; i < argc; i++) values[i] = k_move(&s[2 + i]);
  for (int i = 0; i < argc; i++) {
    if (!labels[i]) s[2 + positional++] = values[i];
  }
  for (int i = 0; i < argc; i++) {
    if (!labels[i]) continue;
    s[2 + positional + labeled] = values[i];
    names[labeled++] = labels[i];
  }
  call(s, positional, names, labeled, line, col);
}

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
    if (i < size && !is_newline(bytes, (int64_t)i)) continue;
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
  size_t start = out->size;
  render(out, v);
  if (column + character_count(out->bytes + start, (int64_t)(out->size - start)) <= width) return;
  int64_t inner = indent + 2;
  if (v.kind == K_LIST && v.data->count) {
    out->size = start;
    add_text(out, "[\n");
    for (int64_t i = 0; i < v.data->count; i++) {
      add_spaces(out, inner);
      pretty(out, v.data->items[i], inner, inner, width);
      add_text(out, ",\n");
    }
    add_spaces(out, indent);
    add_text(out, "]");
  } else if (v.kind == K_RECORD && v.data->count) {
    out->size = start;
    add_text(out, v.data->record->name);
    add_text(out, " {\n");
    for (int64_t i = 0; i < v.data->count; i++) {
      const char *field = v.data->record->fields[i]->text;
      add_spaces(out, inner);
      add_text(out, field);
      add_text(out, ": ");
      pretty(out, v.data->items[i], inner, inner + (int64_t)strlen(field) + 2, width);
      add_text(out, ",\n");
    }
    add_spaces(out, indent);
    add_text(out, "}");
  } else if (v.kind == K_VARIANT && v.data->count == 1) {
    const char *name = v.data->tag->name;
    out->size = start;
    add_text(out, name);
    add_text(out, "(");
    pretty(out, v.data->items[0], indent, column + (int64_t)strlen(name) + 1, width);
    add_text(out, ")");
  }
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
    trap(line, col, "expect %k failed\n%b", source, &diff);
  }
  k_clear(s, 0, 2);
}

void k_expect_op(V *s, KOp op, int op_line, int op_col, KStr *source, int line, int col) {
  V pair[2] = {k_dup(s[0]), k_dup(s[1])};
  k_binary_slow(pair, op, op_line, op_col);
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
  trap(line, col,
       "expect %k has nothing to compare with. Its value is\n  %b"
       "\nadd == and the value you expect, or run kite test --record to write this one into the file",
       source, &value);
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
  jmp_buf end;
  trap_target = &end;
  if (setjmp(end) == 0) {
    V value = test->code(NULL, NULL);
    k_drop(&value);
    check_apps(test);
  }
  *result = outcome;
  end_apps();
}

static double now_milliseconds(void) {
  struct timespec t;
  clock_gettime(CLOCK_MONOTONIC, &t);
  return (double)t.tv_sec * 1e3 + (double)t.tv_nsec / 1e6;
}

#ifdef __wasi__
// WebAssembly has no threads here, so the work runs on the one stack, whose size the linker sets. The
// engine's own call stack may run out first, and that ends the process.
extern char __stack_low, __stack_high;

static void on_large_stack(void (*run)(void *context), void *context) {
  size_t size = (size_t)(&__stack_high - &__stack_low);
  stack_floor = &__stack_low + (STACK_RESERVE < size / 4 ? STACK_RESERVE : size / 4);
  run(context);
}
#else
// Work for the thread with the large stack.
typedef struct {
  void (*run)(void *context);
  void *context;
} Work;

static void *run_work(void *argument) {
  const Work *work = argument;
  stack_floor = (char *)__builtin_frame_address(0) - (STACK_BYTES - STACK_RESERVE);
  work->run(work->context);
  return NULL;
}

// Runs `run(context)` on a thread with a 1 GB stack and waits for it.
static void on_large_stack(void (*run)(void *context), void *context) {
  Work work = {run, context};
  pthread_attr_t attributes;
  pthread_t thread;
  if (pthread_attr_init(&attributes) || pthread_attr_setstacksize(&attributes, STACK_BYTES) ||
      pthread_create(&thread, &attributes, run_work, &work) || pthread_join(thread, NULL)) {
    fputs("kite: can't start a thread with a 1 GB stack\n", stderr);
    exit(3);
  }
  pthread_attr_destroy(&attributes);
}
#endif

static void run_tests(void *passed) {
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

// MARK: Calls from C

typedef struct {
  KFn *function;
  const KText *arguments;
  int count;
  KText *result;
  KStatus status;
} CallFromC;

// Hands `text` to the caller, which frees its bytes. They end in a NUL that `size` leaves out.
static void give(KText *result, Buffer *text) {
  result->size = text->size;
  add_bytes(text, "", 1);
  result->bytes = text->bytes;
}

// Runs the call and takes the String out of what it returns. Nothing here may change a local
// between setjmp and a trap.
static void run_call(void *context) {
  CallFromC *c = context;
  outcome = (Outcome){0};
  depth = 0;
  jmp_buf end;
  trap_target = &end;
  if (setjmp(end) == 0) {
    V *s = allocate((size_t)(c->count + 2) * sizeof *s);
    s[0] = k_dup(k_fn(c->function));
    s[1] = k_unit();
    for (int i = 0; i < c->count; i++) s[2 + i] = string_of(c->arguments[i].bytes, c->arguments[i].size);
    call(s, c->count, NULL, 0, 0, 0);
    bool failed = k_is_variant(s[0], &kc_err), wrapped = failed || k_is_variant(s[0], &kc_ok);
    V text = wrapped ? s[0].data->items[0] : s[0];
    if (text.kind != K_STR) trap(0, 0, "a function called from C returned %v, not a String or a Result of Strings", s[0]);
    Buffer bytes = {0};
    add_bytes(&bytes, text.str->bytes, (size_t)text.str->size);
    give(c->result, &bytes);
    c->status = failed ? K_RETURNED_ERR : K_RETURNED;
    k_drop(&s[0]);
    free(s);
  } else {
    Buffer message = {0};
    if (outcome.line) {
      add_bytes(&message, k_path.bytes, (size_t)k_path.size);
      add_text(&message, ":");
      add_int(&message, outcome.line);
      add_text(&message, ":");
      add_int(&message, outcome.col);
      add_text(&message, ": ");
    }
    add_bytes(&message, outcome.message.bytes, outcome.message.size);
    free(outcome.message.bytes);
    give(c->result, &message);
    c->status = K_TRAPPED;
  }
  trap_target = NULL;
  end_apps();
}

KStatus k_call_strings(KFn *function, const KText *arguments, int count, KText *result) {
  CallFromC c = {function, arguments, count, result, K_TRAPPED};
  on_large_stack(run_call, &c);
  return c.status;
}

// MARK: The program's main

int k_test_main(int argc, char **argv) {
  if (!parse_options(argc, argv)) {
    printf("usage: %s [--json] [--quiet] [--max-failures N]\n", argv[0]);
    return 2;
  }
  bool passed = false;
  on_large_stack(run_tests, &passed);
  return passed ? 0 : 1;
}

#ifndef KITE_NO_MAIN
int main(int argc, char **argv) { return k_test_main(argc, argv); }
#endif
