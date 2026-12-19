// Runs the parts of the compiler that are written in Kite. `<driver> dump-tokens <file>`,
// `<driver> dump-ast <file>` and `<driver> check <file> [--json]` have the output and exit status of
// the `kite` command. Build it with the C that `kite emit-program` prints for the joined parts, and
// with runtime/kite.c, compiled with -DKITE_NO_MAIN.
#define _POSIX_C_SOURCE 200809L  // for clock_gettime
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "kite.h"

extern KFn kv_dump_tokens, kv_dump_ast, kv_dump_diagnostics, kv_dump_diagnostics_json, kv_check_unreadable;
static const struct {
  const char *name, *flag;
  KFn *function;
  KFn *unreadable;  // prints the error for a file that can't be read, if that isn't a line of text
  bool timed;  // the result of a program that parses ends where the time goes
} commands[] = {
  {"dump-tokens", NULL, &kv_dump_tokens, NULL, false},
  {"dump-ast", NULL, &kv_dump_ast, NULL, false},
  {"check", NULL, &kv_dump_diagnostics, NULL, true},
  {"check", "--json", &kv_dump_diagnostics_json, &kv_check_unreadable, false},
};
enum { COMMANDS = sizeof commands / sizeof *commands };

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
  if (read) *text = (KText){bytes, size};
  else free(bytes);
  return read;
}

static double milliseconds(void) {
  struct timespec now = {0};
  clock_gettime(CLOCK_MONOTONIC, &now);
  return (double)now.tv_sec * 1e3 + (double)now.tv_nsec / 1e6;
}

int main(int argc, char **argv) {
  double started = milliseconds();
  const char *flag = argc == 4 ? argv[3] : NULL;
  int i = 0;
  while (i < COMMANDS && (argc < 3 || argc > 4 || strcmp(argv[1], commands[i].name) != 0 ||
                          !flag != !commands[i].flag || (flag && strcmp(flag, commands[i].flag) != 0))) {
    i++;
  }
  if (i == COMMANDS) {
    fprintf(stderr, "usage: %s dump-tokens|dump-ast <file.kite>\n       %s check <file.kite> [--json]\n", argv[0], argv[0]);
    return 2;
  }
  KText arguments[] = {{argv[2], strlen(argv[2])}, {NULL, 0}}, result;
  KFn *function = commands[i].function;
  int count = 2;
  if (!read_file(argv[2], &arguments[1])) {
    function = commands[i].unreadable;
    count = 1;
    if (!function) {
      printf("%s:1:1: error: can't read %s\n", argv[2], argv[2]);
      return 1;
    }
  }
  // A dump or the C for a file is several times as long as the file.
  k_set_max_items(20000000);
  KStatus status = k_call_strings(function, arguments, count, &result);
  FILE *out = status == K_TRAPPED ? stderr : stdout;
  bool written = fwrite(result.bytes, 1, result.size, out) == result.size;
  if (status == K_TRAPPED) {
    fputs("\n", stderr);
  } else if (commands[i].timed && result.bytes[result.size - 1] != '\n') {
    printf("%.2f ms\n", milliseconds() - started);
  }
  free(arguments[1].bytes);
  free(result.bytes);
  if (fflush(out) || !written || status == K_TRAPPED) return 3;
  return status == K_RETURNED ? 0 : 1;
}
