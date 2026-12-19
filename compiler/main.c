// Runs the parts of the compiler that are written in Kite. `<driver> dump-tokens <file>` and
// `<driver> dump-ast <file>` have the output and exit status of the `kite` command. Build it with the
// C that `kite emit-program` prints for the joined parts, and with runtime/kite.c, compiled with
// -DKITE_NO_MAIN.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "kite.h"

extern KFn kv_dump_tokens, kv_dump_ast;
static const struct { const char *name; KFn *function; } commands[] = {
  {"dump-tokens", &kv_dump_tokens}, {"dump-ast", &kv_dump_ast}, {NULL, NULL},
};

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
  int i = 0;
  while (commands[i].name && (argc != 3 || strcmp(argv[1], commands[i].name) != 0)) i++;
  if (!commands[i].name) {
    fprintf(stderr, "usage: %s dump-tokens|dump-ast <file.kite>\n", argv[0]);
    return 2;
  }
  KText arguments[] = {{argv[2], strlen(argv[2])}, {NULL, 0}}, result;
  if (!read_file(argv[2], &arguments[1])) {
    printf("%s:1:1: error: can't read %s\n", argv[2], argv[2]);
    return 1;
  }
  // A dump or the C for a file is several times as long as the file.
  k_set_max_items(20000000);
  KStatus status = k_call_strings(commands[i].function, arguments, 2, &result);
  FILE *out = status == K_TRAPPED ? stderr : stdout;
  bool written = fwrite(result.bytes, 1, result.size, out) == result.size;
  if (status == K_TRAPPED) fputs("\n", stderr);
  free(arguments[1].bytes);
  free(result.bytes);
  if (fflush(out) || !written || status == K_TRAPPED) return 3;
  return status == K_RETURNED ? 0 : 1;
}
