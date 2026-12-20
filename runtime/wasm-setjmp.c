// What setjmp and longjmp need on WebAssembly. Build.sh compiles this file only for wasm32-wasi, with
// -mexception-handling -mllvm -wasm-enable-sjlj, and it has to be a file of its own, because the
// compiler can't lower the setjmp calls of a file that defines these functions.
//
// With that flag the compiler turns setjmp and longjmp into calls to the three functions below, and into
// WebAssembly exceptions. Zig's libc doesn't have them. The buffer holds the id of the call that ran setjmp,
// which is an address on that call's stack, and the label of the setjmp in its function. A longjmp throws a
// pointer into the buffer, and a function that has a setjmp catches it and jumps to the label if the id is
// its own.
#include <setjmp.h>

struct wasm_jmp_buf {
  const void *invocation;
  unsigned label;
  struct {
    void *env;
    int value;
  } thrown;
};
_Static_assert(sizeof(struct wasm_jmp_buf) <= sizeof(jmp_buf), "jmp_buf is too small");

void __wasm_setjmp(void *env, unsigned label, const void *invocation) {
  struct wasm_jmp_buf *buffer = env;
  buffer->invocation = invocation;
  buffer->label = label;
}

unsigned __wasm_setjmp_test(void *env, const void *invocation) {
  const struct wasm_jmp_buf *buffer = env;
  return buffer->invocation == invocation ? buffer->label : 0;
}

_Noreturn void __wasm_longjmp(void *env, int value) {
  struct wasm_jmp_buf *buffer = env;
  buffer->thrown.env = env;
  buffer->thrown.value = value ? value : 1;
  __builtin_wasm_throw(1, &buffer->thrown);  // Tag 1 is __c_longjmp.
}
