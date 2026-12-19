// Prints the tokens of a Kite file, with the output and exit status of `kite dump-tokens`. Build
// it with the C that `kite emit-program compiler/lexer.kite` prints and with runtime/kite.c,
// compiled with -DKITE_NO_MAIN.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "kite.h"

extern KFn kv_dump_tokens;

// Reads a whole file into memory that the caller frees. Returns false if it can't.
static bool read_file(const char *path, KText *text) {
  FILE *file = fopen(path, "rb");
  if (!file) return false;
  char *bytes = NULL;
  size_t size = 0, capacity = 0;
  do {
    if (size == capacity) {
      capacity = capacity * 2 + 65536;
      bytes = realloc(bytes, capacity);
      if (!bytes) {
        fputs("kite: out of memory\n", stderr);
        exit(3);
      }
    }
    size += fread(bytes + size, 1, capacity - size, file);
  } while (!feof(file) && !ferror(file));
  bool read = !ferror(file);
  fclose(file);
  *text = (KText){bytes, size};
  return read;
}

int main(int argc, char **argv) {
  if (argc != 2) {
    fprintf(stderr, "usage: %s <file.kite>\n", argv[0]);
    return 2;
  }
  KText arguments[] = {{argv[1], strlen(argv[1])}, {NULL, 0}}, result;
  if (!read_file(argv[1], &arguments[1])) {
    printf("%s:1:1: error: can't read %s\n", argv[1], argv[1]);
    return 1;
  }
  KStatus status = k_call_strings(&kv_dump_tokens, arguments, 2, &result);
  FILE *out = status == K_TRAPPED ? stderr : stdout;
  bool written = fwrite(result.bytes, 1, result.size, out) == result.size;
  if (status == K_TRAPPED) fputs("\n", stderr);
  free(arguments[1].bytes);
  free(result.bytes);
  if (fflush(out) || !written || status == K_TRAPPED) return 3;
  return status == K_RETURNED ? 0 : 1;
}
