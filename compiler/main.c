// The `kite` that is written in Kite. `dump-tokens <file>`, `dump-ast <file>`, `check <file> [--json]`,
// `test <file> [flags]`, `watch <file>` and `emit-program <file>` have the output and exit status of the Swift-built
// kite. build.sh compiles this with seed/compiler.c, the C for the parts in this folder, and with runtime/kite.c.
#define _XOPEN_SOURCE 700  // POSIX, with realpath and SIGXFSZ
#define _DARWIN_C_SOURCE  // st_mtimespec
#include <errno.h>
#include <fcntl.h>
#ifndef __wasi__
#include <signal.h>
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "kite.h"

#ifdef __wasi__
// WASI has no file owners or modes, and no mkstemp. A new file is named from a counter, which --record
// needs only to write one file next to the one it replaces.
#define fchown(file, user, group) ((void)(user), (void)(group), 0)
#define fchmod(file, mode) 0
static int mkstemp(char *name) {
  char *x = name + strlen(name) - 6;
  for (unsigned n = 0; n < 1000000; n++) {
    snprintf(x, 7, "%06u", n);
    int file = open(name, O_RDWR | O_CREAT | O_EXCL, 0600);
    if (file >= 0 || errno != EEXIST) return file;
  }
  return -1;
}
#endif

#ifdef __APPLE__
#define MODIFIED(file) (file).st_mtimespec
#else
#define MODIFIED(file) (file).st_mtim
#endif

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
static const char *const swift_only[] = {"emit-c", "emit-header", "emit-swift", "emit-ts"};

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
          "       %s test <file.kite> [--json] [--quiet] [--record] [--max-failures N]\n"
          "       %*s [--max-steps N] [--max-update-steps N] [--max-memory MB] [--max-items N]\n"
          "       %s watch <file.kite>\n",
          program, program, program, (int)strlen(program) + 17, "", program);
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
typedef struct {
  char *path;
  int64_t limits[LIMITS];
  bool json, quiet, record;
} Options;
static const Options defaults = {.limits = {20, 10000000, 256, 1000000, 1000000}};

// Reads `kite test <file> [flags]`. Returns false for wrong usage.
static bool parse_options(int argc, char **argv, Options *options) {
  static const char *const flags[LIMITS] = {"--max-failures", "--max-steps", "--max-memory", "--max-items", "--max-update-steps"};
  if (argc < 3) return false;
  *options = defaults;
  options->path = argv[2];
  for (int i = 3; i < argc; i++) {
    int limit = 0;
    while (limit < LIMITS && strcmp(argv[i], flags[limit]) != 0) limit++;
    if (limit < LIMITS) {
      if (i + 1 == argc || !read_number(argv[++i], &options->limits[limit])) return false;
    } else if (strcmp(argv[i], "--json") == 0) options->json = true;
    else if (strcmp(argv[i], "--quiet") == 0) options->quiet = true;
    else if (strcmp(argv[i], "--record") == 0) options->record = true;
    else return false;
  }
  return true;
}

// Writes and closes a new file that takes the place of the one that `old` describes. Sets errno if it can't.
static bool fill_file(int file, KText text, const struct stat *old) {
  size_t done = 0;
  while (done < text.size) {
    ssize_t count = write(file, text.bytes + done, text.size - done);
    if (count >= 0) done += (size_t)count;
    else if (errno != EINTR) break;
  }
  // Only root can give a file away, so a new owner is no error.
  if (done == text.size && fchown(file, old->st_uid, old->st_gid)) errno = 0;
  bool filled = done == text.size && fchmod(file, old->st_mode & 07777) == 0 && fsync(file) == 0;
  int reason = errno;
  if (close(file) == 0) errno = reason;
  else if (filled) filled = false;
  else errno = reason;
  return filled;
}

// Replaces a file in one step, so that nobody ever sees half of it. Sets errno if it can't, and then the file
// is as it was. A link stays a link.
static bool replace_file(const char *path, KText text) {
  struct stat old;
  char *target = realpath(path, NULL);
  // A rename would also replace a file that nobody may write to.
  if (!target || stat(target, &old) || access(target, W_OK)) {
    free(target);
    return false;
  }
  if (!S_ISREG(old.st_mode)) {
    free(target);
    errno = EINVAL;
    return false;
  }
  static const char name[] = ".kite-XXXXXX";
  size_t folder = (size_t)(strrchr(target, '/') + 1 - target);
  char *temporary = malloc(folder + sizeof name);
  bool replaced = false;
  if (temporary) {
    memcpy(temporary, target, folder);
    memcpy(temporary + folder, name, sizeof name);
    int file = mkstemp(temporary);
    if (file >= 0) {
      replaced = fill_file(file, text, &old) && rename(temporary, target) == 0;
      int reason = errno;
      if (!replaced) unlink(temporary);
      errno = reason;
    }
  }
  int reason = errno;
  free(temporary);
  free(target);
  errno = reason;
  return replaced;
}

// Reads a number and the character after it.
static size_t read_size(const char **at) {
  size_t n = 0;
  while (**at >= '0' && **at <= '9') n = n * 10 + (size_t)(*(*at)++ - '0');
  (*at)++;
  return n;
}

// Puts the edits that dump_tests returned into the source and writes it. Nothing is written without an edit.
static bool write_snapshots(const char *path, KText source, const char *edits, const char *end) {
  if (edits == end) return true;
  KText text = {malloc(source.size + (size_t)(end - edits)), 0};
  if (!text.bytes) return false;
  size_t copied = 0;
  while (edits < end) {
    size_t from = read_size(&edits), to = read_size(&edits), size = read_size(&edits);
    memcpy(text.bytes + text.size, source.bytes + copied, from - copied);
    text.size += from - copied;
    memcpy(text.bytes + text.size, edits, size);
    text.size += size;
    edits += size;
    copied = to;
  }
  memcpy(text.bytes + text.size, source.bytes + copied, source.size - copied);
  text.size += source.size - copied;
  bool written = replace_file(path, text);
  int reason = errno;
  free(text.bytes);
  errno = reason;
  return written;
}

// `kite test`. The report has no time: the text ends where it goes, and the JSON has a NUL there.
static int test(const Options *options, double started) {
  char *path = options->path;
  int64_t limits[LIMITS];
  memcpy(limits, options->limits, sizeof limits);
  // Swift keeps the limit in bytes, and bits that don't fit are lost.
  int64_t bytes = (int64_t)((uint64_t)limits[MAX_MEMORY] << 20);
  limits[MAX_MEMORY] = bytes / (1 << 20);

  static char forms[][6] = {"text", "quiet", "json"}, record[] = "record";
  char *form = forms[options->json ? 2 : options->quiet];
  char numbers[LIMITS][24];
  KText arguments[4 + LIMITS] = {{path, strlen(path)}, {NULL, 0}, {form, strlen(form)}}, result;
  for (int i = 0; i < LIMITS; i++) {
    int size = snprintf(numbers[i], sizeof numbers[i], "%lld", (long long)limits[i]);
    arguments[3 + i] = (KText){numbers[i], (size_t)size};
  }
  arguments[3 + LIMITS] = (KText){record, options->record ? strlen(record) : 0};
  KStatus status;
  bool framed = false;
  if (read_file(path, &arguments[1])) {
    // The interpreter has its own limit for the program that it runs, and needs room next to it.
    k_set_max_items(1000000000);
    status = k_call_strings(&kv_dump_tests, arguments, 4 + LIMITS, &result);
    framed = options->record && status != K_TRAPPED;
  } else if (options->json) {
    status = k_call_strings(&kv_check_unreadable, arguments, 1, &result);
  } else {
    printf("%s:1:1: error: can't read %s\n", path, path);
    return 1;
  }
  double elapsed = milliseconds() - started;
  // Under --record the report comes with its size, and the edits follow it.
  KText report = result;
  bool written = true;
  if (framed) {
    const char *at = result.bytes;
    report.size = read_size(&at);
    report.bytes = (char *)at;
    written = write_snapshots(path, arguments[1], at + report.size, result.bytes + result.size);
  }
  if (!written) {
    printf("%s: can't write the snapshots: %s\n", path, strerror(errno));
    status = K_RETURNED_ERR;
  } else if (status == K_TRAPPED) {
    fwrite(report.bytes, 1, report.size, stderr);
    fputs("\n", stderr);
  } else {
    const char *gap = options->json ? memchr(report.bytes, 0, report.size) : NULL;
    size_t head = gap ? (size_t)(gap - report.bytes) : report.size;
    fwrite(report.bytes, 1, head, stdout);
    if (gap) {
      printf("%.6f", elapsed);
      fwrite(gap + 1, 1, report.size - head - 1, stdout);
    } else if (report.bytes[report.size - 1] != '\n') {
      printf("%.2f ms\n", elapsed);
    }
  }
  free(arguments[1].bytes);
  free(result.bytes);
  if (fflush(stdout) || ferror(stdout) || status == K_TRAPPED) return 3;
  return status == K_RETURNED ? 0 : 1;
}

// `kite watch`: a plain run each time the file's modification time changes. It never writes to the file.
static int watch(char *path) {
  Options options = defaults;
  options.path = path;
  bool there = false;
  struct timespec seen = {0};
  for (;;) {
    // The time from before the run, so that a change during the run gets one of its own.
    struct stat file;
    bool found = stat(path, &file) == 0;
    struct timespec now = found ? MODIFIED(file) : (struct timespec){0};
    if (found != there || now.tv_sec != seen.tv_sec || now.tv_nsec != seen.tv_nsec) {
      there = found;
      seen = now;
      printf("--- %s\n", path);
      test(&options, milliseconds());
      if (fflush(stdout) || ferror(stdout)) return 3;
    }
    nanosleep(&(struct timespec){.tv_nsec = 100000000}, NULL);
  }
}

int main(int argc, char **argv) {
  double started = milliseconds();
  bool watches = argc > 1 && strcmp(argv[1], "watch") == 0;
  if (watches || (argc > 1 && strcmp(argv[1], "test") == 0)) {
    Options options;
    if (!parse_options(argc, argv, &options)) return print_usage(argv[0]);
    // As in the Swift build, the flags of a watch do nothing.
    if (watches) return watch(options.path);
    // At a limit on the size of files, a write fails then, and doesn't end the process.
#ifdef SIGXFSZ
    if (options.record) signal(SIGXFSZ, SIG_IGN);
#endif
    return test(&options, started);
  }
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
