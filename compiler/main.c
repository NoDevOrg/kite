// The `kite` that is written in Kite. `dump-tokens <file>`, `dump-ast <file>`, `check <file> [--json]`,
// `test <file> [flags]` and `emit-program <file>` have the output and exit status of the Swift-built kite. build.sh compiles this
// with seed/compiler.c, the C for the parts in this folder, and with runtime/kite.c.
#define _POSIX_C_SOURCE 200809L  // for clock_gettime
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "kite.h"

extern KFn kv_dump_tokens, kv_dump_ast, kv_dump_diagnostics, kv_dump_diagnostics_json, kv_check_unreadable, kv_dump_program, kv_dump_tests;
static const struct {
  const char *name, *flag;
  KFn *function;
  KFn *unreadable;  // prints the error for a file that can't be read, if that isn't a line of text
  bool timed;  // the result of a program that parses ends where the time goes
  bool apart;  // errors go to stderr, because stdout is for the C
} commands[] = {
  {"dump-tokens", NULL, &kv_dump_tokens, NULL, false, false},
  {"dump-ast", NULL, &kv_dump_ast, NULL, false, false},
  {"check", NULL, &kv_dump_diagnostics, NULL, true, false},
  {"check", "--json", &kv_dump_diagnostics_json, &kv_check_unreadable, false, false},
  {"emit-program", NULL, &kv_dump_program, NULL, false, true},
};
enum { COMMANDS = sizeof commands / sizeof *commands };
static const char *const swift_only[] = {"watch", "emit-c", "emit-header", "emit-swift", "emit-ts"};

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

static int print_usage(const char *program) {
  fprintf(stderr,
          "usage: %s dump-tokens|dump-ast|emit-program <file.kite>\n"
          "       %s check <file.kite> [--json]\n"
          "       %s test <file.kite> [--json] [--quiet] [--max-failures N]\n"
          "       %*s [--max-steps N] [--max-memory MB] [--max-items N]\n",
          program, program, program, (int)strlen(program) + 17, "");
  return 2;
}

// Reads a number of 0 or more the way Swift's `Int(String)` does, with an optional sign.
static bool read_number(const char *text, int64_t *number) {
  bool negative = *text == '-';
  if (*text == '-' || *text == '+') text++;
  if (!*text) return false;
  int64_t n = 0;
  for (; *text; text++) {
    if (*text < '0' || *text > '9') return false;
    int digit = *text - '0';
    if (n > (INT64_MAX - digit) / 10) return false;
    n = n * 10 + digit;
  }
  *number = n;
  return !negative || n == 0;
}

enum { MAX_FAILURES, MAX_STEPS, MAX_MEMORY, MAX_ITEMS, MAX_UPDATE_STEPS, LIMITS };

// `kite test`. The report has no time: the text ends where it goes, and the JSON has a NUL there.
static int test(int argc, char **argv, double started) {
  static const char *const flags[LIMITS] = {"--max-failures", "--max-steps", "--max-memory", "--max-items", "--max-update-steps"};
  int64_t limits[LIMITS] = {20, 10000000, 256, 1000000, 0};
  bool json = false, quiet = false;
  const char *refused = NULL;
  if (argc < 3) return print_usage(argv[0]);
  for (int i = 3; i < argc; i++) {
    int limit = 0;
    while (limit < LIMITS && strcmp(argv[i], flags[limit]) != 0) limit++;
    if (limit < LIMITS) {
      if (i + 1 == argc || !read_number(argv[++i], &limits[limit])) return print_usage(argv[0]);
      if (limit == MAX_UPDATE_STEPS) refused = flags[limit];
    } else if (strcmp(argv[i], "--json") == 0) json = true;
    else if (strcmp(argv[i], "--quiet") == 0) quiet = true;
    else if (strcmp(argv[i], "--record") == 0) refused = argv[i];
    else return print_usage(argv[0]);
  }
  char *path = argv[2];
  if (refused) {
    fprintf(stderr, "kite: test %s needs the kite that is built with Swift for now, see README.md\n", refused);
    return 2;
  }
  // Swift keeps the limit in bytes, and bits that don't fit are lost.
  int64_t bytes = (int64_t)((uint64_t)limits[MAX_MEMORY] << 20);
  limits[MAX_MEMORY] = bytes / (1 << 20);

  static char forms[][6] = {"text", "quiet", "json"};
  char *form = forms[json ? 2 : quiet];
  char numbers[MAX_UPDATE_STEPS][24];
  KText arguments[3 + MAX_UPDATE_STEPS] = {{path, strlen(path)}, {NULL, 0}, {form, strlen(form)}}, result;
  for (int i = 0; i < MAX_UPDATE_STEPS; i++) {
    int size = snprintf(numbers[i], sizeof numbers[i], "%lld", (long long)limits[i]);
    arguments[3 + i] = (KText){numbers[i], (size_t)size};
  }
  KStatus status;
  if (read_file(path, &arguments[1])) {
    // The interpreter has its own limit for the program that it runs, and needs room next to it.
    k_set_max_items(1000000000);
    status = k_call_strings(&kv_dump_tests, arguments, 3 + MAX_UPDATE_STEPS, &result);
  } else if (json) {
    status = k_call_strings(&kv_check_unreadable, arguments, 1, &result);
  } else {
    printf("%s:1:1: error: can't read %s\n", path, path);
    return 1;
  }
  free(arguments[1].bytes);
  if (status == K_TRAPPED) {
    fwrite(result.bytes, 1, result.size, stderr);
    fputs("\n", stderr);
  } else if (result.size == 0) {
    fprintf(stderr, "kite: %s uses an app core, and testing that needs the kite that is built with Swift for now, see README.md\n", path);
  } else {
    double elapsed = milliseconds() - started;
    size_t head = json ? strlen(result.bytes) : result.size;
    fwrite(result.bytes, 1, head, stdout);
    if (head < result.size) {
      printf("%.6f", elapsed);
      fwrite(result.bytes + head + 1, 1, result.size - head - 1, stdout);
    } else if (result.bytes[result.size - 1] != '\n') {
      printf("%.2f ms\n", elapsed);
    }
  }
  bool refuses = status != K_TRAPPED && result.size == 0;
  free(result.bytes);
  if (fflush(stdout) || ferror(stdout) || status == K_TRAPPED) return 3;
  return refuses ? 2 : status == K_RETURNED ? 0 : 1;
}

int main(int argc, char **argv) {
  double started = milliseconds();
  if (argc > 1 && strcmp(argv[1], "test") == 0) return test(argc, argv, started);
  for (size_t j = 0; argc > 1 && j < sizeof swift_only / sizeof *swift_only; j++) {
    if (strcmp(argv[1], swift_only[j]) == 0) {
      fprintf(stderr, "kite: %s needs the kite that is built with Swift for now, see README.md\n", argv[1]);
      return 2;
    }
  }
  const char *flag = argc == 4 ? argv[3] : NULL;
  int i = 0;
  while (i < COMMANDS && (argc < 3 || argc > 4 || strcmp(argv[1], commands[i].name) != 0 ||
                          !flag != !commands[i].flag || (flag && strcmp(flag, commands[i].flag) != 0))) {
    i++;
  }
  if (i == COMMANDS) {
    return print_usage(argv[0]);
  }
  KText arguments[] = {{argv[2], strlen(argv[2])}, {NULL, 0}}, result;
  KFn *function = commands[i].function;
  int count = 2;
  if (!read_file(argv[2], &arguments[1])) {
    function = commands[i].unreadable;
    count = 1;
    if (!function) {
      fprintf(commands[i].apart ? stderr : stdout, "%s:1:1: error: can't read %s\n", argv[2], argv[2]);
      return 1;
    }
  }
  // A dump or the C for a file is several times as long as the file.
  k_set_max_items(20000000);
  KStatus status = k_call_strings(function, arguments, count, &result);
  FILE *out = status == K_TRAPPED || (status == K_RETURNED_ERR && commands[i].apart) ? stderr : stdout;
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
