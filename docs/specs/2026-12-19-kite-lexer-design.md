# The lexer in Kite

> Since [the deletion of Swift](2026-12-20-delete-swift-design.md), the Swift sources this design names are gone, and the checks compare with pins in `fixtures/pins/` instead.

## Why

Kite's toolchain is written in Swift, and the aim is a Kite that builds with only a C compiler. `kite emit-program` already compiles whole programs to C. The next step is to write the compiler itself in Kite, one part at a time, and to require each part to give the same bytes as its Swift counterpart. This change does the lexer. It also sets the conventions that the parser, the checker and the emitter follow.

The finished compiler is a pure function from source text to C text. A C `main` reads and writes the files, so the language needs no file access.

## What exists

- `Lexer.swift` turns bytes into tokens. It never sees a decoded String, so a file with invalid UTF-8 reaches it as it is.
- `Parser.swift` reads the tokens and also slices the source between their byte offsets.
- `ProgramCompiler.swift` emits `KFn kv_<name>` for every top-level function, with external linkage.
- `runtime/kite.c` has a `main` that runs the tests. Nothing else can call into a compiled program.

## Decisions

1. **File access stays out of the language (user).** The driver is C.
2. **Two new members, and nothing else (user for the limits, my call for the members).** `s.bytes()` gives the UTF-8 bytes of a String as a `List<Int>`. `xs.decode_utf8()` turns a list of bytes into a String. The existing list `slice` cuts by byte offset between them. Both are methods, because a new global function could clash with a name in someone's program.
3. **Invalid UTF-8 (my call).** `decode_utf8` replaces each invalid part with U+FFFD, as Swift's `String(decoding:as:)` does. One replacement stands for the longest run of bytes that starts a valid character and doesn't finish it, or for one byte that can't start a character. So a Kite program can never build an invalid String. The only invalid String is one that C passes in, and `bytes()` returns its bytes unchanged. That lets the compiled lexer see what the Swift lexer sees.
4. **`kite dump-tokens <file.kite>` (coordinator).** It prints the reference dump. A lexing error prints the line `kite check` prints, on stdout, with status 1.
5. **The Kite function takes the path too and returns a Result (my call).** `fn dump_tokens(path: String, source: String) -> Result<String, String>`. An error line starts with the path, and the driver needs to know the exit status without reading the text. `ok` holds the dump and `err` holds the error line.
6. **Calling Kite from C (my call).** `runtime/kite.h` gains `k_call_strings`, described below. The emitter needs no change, because `kv_<name>` is already a symbol a driver can declare.
7. **The runtime's `main` can be left out (my call).** Compiling `kite.c` with `-DKITE_NO_MAIN` drops it, so a driver can define its own. The default build doesn't change.
8. **Budgets, boxed values, the thin emitter and the typed modes stay as they are (coordinator).**
9. **No checks for Kite's own lexer in the Swift build (my call).** `kite check` and `kite test` still use the Swift lexer.

## The token dump

One line per token, the end of the file included:

```
<line>:<col> <start>..<end> <kind> <text>
```

`fn f() -> Int { "a\n" }` starts with these lines:

```
1:1 0..2 ident fn
1:4 3..4 ident f
1:5 4..5 symbol (
```

- `line` and `col` count from 1. `col` counts bytes.
- `start` and `end` are byte offsets. The parser slices the source with them.
- `kind` is `ident`, `type`, `int`, `string`, `symbol` or `eof`. Keywords are `ident`, because the parser tells them apart.
- One space separates the fields, also before an empty text. Every line ends with a newline, the last one too. `text` runs to the end of the line. Bytes 32 to 126 print as they are, except the backslash. A backslash and every other byte print as `\x` and two lowercase hex digits. So the dump is ASCII, and no token text can look like the start of another line.
- The text of a string token is its value, after escapes and after invalid UTF-8 is repaired. The text of `eof` is `end of file`, as in the Swift token.

These are all the fields of the Swift `Token`. The parser also reads the source itself, for the text and the indentation of an `expect`, so a parser needs the source next to the tokens.

## Errors

The lexer stops at the first error, so the output is one error and no tokens.

| Message | Place | When |
|---|---|---|
| `unterminated string` | the opening quote | a newline or the end of the file comes before the closing quote |
| `unknown escape \X` | the backslash | `X` is not `n`, `t`, `"` or `\` |
| `unexpected character 'X'` | the byte | no token starts with the byte |

`X` is one byte read as Latin-1, so byte 0xC3 prints as `Ã`, in UTF-8. At the end of the file the `X` of an escape is a NUL. The message prints raw, also when `X` is a newline.

`can't read <path>` at 1:1 belongs to the driver, as it belongs to `readSource` in Swift.

## Calling a compiled function from C

```c
typedef struct { char *bytes; size_t size; } KText;
typedef enum { K_RETURNED, K_RETURNED_ERR, K_TRAPPED } KStatus;
KStatus k_call_strings(KFn *function, const KText *arguments, int count, KText *result);
```

- It copies the arguments into Strings and calls the function on a thread with the 1 GB stack that tests get.
- A String or an `ok` of a String is `K_RETURNED`. An `err` of a String is `K_RETURNED_ERR`.
- A trap is `K_TRAPPED`. The result is then the message, with the place in the Kite source in front. Any other return value is reported the same way.
- A message about the call itself, such as a wrong number of arguments or a wrong return type, has no place in the source and prints without one.
- If the function starts an app, nothing checks its effects or failed updates. Those checks belong to tests. The app is freed when the call ends.
- The caller frees `result->bytes`. One call runs at a time, and a later call works after a trap. What a trapped call held stays in memory, as it does after a failed test.

The driver `compiler/main.c` prints both kinds of result to stdout and exits with 0 or 1. It prints a trap to stderr and exits with 3.

## Conventions for the rest of the compiler

`tools/namecheck.py` checks items 2 to 4, and `bootstrap-check.sh` runs `kite check` on each prefix of the parts for item 1.

1. **Files.** Sources are in `compiler/`, one file per part: `lexer.kite`, `parser.kite`, `checker.kite`, `emitter.kite`. A build concatenates them in that order. A part uses only names from itself and the parts before it, so every prefix of the list is a program too.
2. **Enum cases.** Case names are global and no variable, parameter or function may use one. A bare name in a pattern turns into a case as soon as some part declares a case with that name. Every case in `compiler/` has a prefix, and the prefixes belong to one part each: `tok_` for the lexer, `ex_`, `st_`, `pat_` and `ast_` for the parser, `ck_` for the checker and `em_` for the emitter.
3. **Functions.** Each part prefixes its functions: `lex_`, `parse_`, `check_` and `emit_`. The exceptions are the entry points `lex`, `parse`, `check` and `emit`, the dumps `dump_tokens`, `dump_ast`, `dump_diagnostics`, `dump_diagnostics_json` and `dump_program`, and the shared `source_error_line`.
4. **Other names.** Variables, parameters, fields, lambda parameters, loop variables and names bound in patterns never start with a case prefix. Types have no prefix. A part may not declare a type that an earlier part or the prelude has (`Result`, `Option`, `HttpError`). `kite check` on the concatenated files reports every clash.
5. **Shared types.** `lexer.kite` declares `Token`, `TokenKind` and `SourceError { message, line, col }`. Later parts return `err(SourceError { ... })` for their errors.
6. **Dumps.** Each part has `fn dump_...(path: String, source: String) -> Result<String, String>`, and the Swift CLI has a command that prints the same bytes. The token and tree dumps have one line per item, ASCII only, with the text escape above. The checker prints what `kite check` prints, and the emitter what `kite emit-program` prints.
7. **Caps.** Every `while` moves a byte offset or an index forward by at least one each time round, so its cap is the number of bytes or items it walks over. A loop whose progress isn't obvious states its measure in a comment.
8. **Text.** Compare bytes or ASCII Strings. `count`, `chars()` and String `slice` differ between the interpreter and compiled code on some text, so the compiler doesn't use them on text from the source.

## Where the two lexers differ

A List or String holds a limited number of items, and every value the Kite lexer makes has to fit. The [parser's change](2026-12-19-kite-parser-design.md) raised the driver's limit from 1,000,000 to 20,000,000. The lexer traps on a source over that many bytes, on a dump longer than that, and on a string token that grows past it when invalid bytes become U+FFFD. The Swift lexer has no such limit. The driver reports the trap and exits with 3.

The driver reads anything that `fopen` can read. Swift reads regular files only, so it refuses a device like `/dev/null`.

## Code review

`gpt-6.2-sol` reviewed the diff from `program-host` in one round and approved it with three small findings. The limits group ignored the Swift result, so a Swift lexer that refuses a large file would have passed. It now has to lex. The usage check split a path with spaces, and no longer does. The difference on devices is written down above and not fixed, because the driver is for source files.

## Checks

`bootstrap-check.sh` runs from `check.sh`. It builds the compiled lexer with `-Wall -Wextra -Werror`, and again with the address and undefined behavior sanitizers. `tools/lexcheck.py` compares it with `kite dump-tokens` on stdout, stderr and exit status.

- **Files.** Every `.kite` file that git tracks. The script pins their number, and each has to lex to one `eof` token on the last line.
- **Errors.** Each of the three errors, in every way the lexer can reach it. The tool checks the message too, so two lexers that are wrong in the same way don't pass.
- **Edges.** All 256 bytes alone, after a token, in a string, after a backslash and in a comment. An empty file, no newline at the end, carriage returns, tabs, NUL bytes, non-ASCII text, invalid UTF-8 in strings, long tokens and deep brackets. A file that can't be read. Sources at the limit and one byte over it, a dump over it and a repaired string over it. The last three have to trap.
- **Random edits.** Byte edits to the repository's files from a fixed seed, with the sanitized build.
- **The interpreter.** It runs `dump_tokens` on the text of every tracked file under its default budgets, and the result has to be the Swift dump.
- **The lexer's own tests** pass in the interpreter and as a compiled program, with the same report.
- **Calls from C.** `fixtures/calls.c` calls functions in `fixtures/calls.kite` that return, fail, trap, return the wrong type and take another number of arguments. Each failure is followed by a call that works. It also recurses too deep, in the plain build only. The address sanitizer can't follow a `longjmp` out of 100,000 calls.

`program-check.sh` covers the two members in `fixtures/programs.kite` and `fixtures/failures.kite`.

## Checked

Run on 2026-12-19 on Linux (aarch64) with Swift 6.4.1 and its clang 21. CI runs the same scripts on macOS and on Linux x86-64.

| Check | Result | What it doesn't cover |
|---|---|---|
| `./check.sh` | exit 0 | |
| Files | 27 files with 51,308 tokens give the same dump, also with the sanitizers | Files with errors |
| Errors | 433 sources print the same error, which is also the one written in `lexcheck.py` | Sources with more than one error. Both lexers stop at the first |
| Edges | 24 inputs, 1,024 short ones and 2 unreadable paths give the same result | Paths that aren't UTF-8 |
| Limits | 3 inputs over 1,000,000 trap with a message and exit with 3 | |
| Interpreter | 27 files and 177 errors give the Swift dump under the default budgets. The largest file takes between 1,000,000 and 2,500,000 of the 10,000,000 steps | Sources that aren't valid UTF-8, since the interpreter can't hold them |
| The lexer's own tests | 11 pass in both | |
| Random edits, seed 1 in the script, with the sanitizers | 400 agree. 142 lexed | |
| Random edits, seeds 2 to 6, by hand | 200,000 agree. 71,776 lexed, 11,232 of them with a repaired character. 27,544 ended in an unterminated string, 18,105 in an unknown escape and 82,575 in an unexpected character | Not part of `check.sh`. Everything after the first error of an edit |
| Random edits, seed 7, with the sanitizers, by hand | 20,000 agree | The same |
| Calls from C | 43 calls behave as written in `calls.c`, 27 of them also with the sanitizers | Calls from two threads at once, which aren't allowed |
| `decode_utf8` | 6,859 lists of three bytes and 1,372 of four give the checksum of Python's decoder, in both | |
| `randomcheck.py`, seeds 1 to 100, by hand | 40,000 tests agree | Text that isn't ASCII |

The compiled lexer takes 77 ms for the 27 files, one process for each, and `kite dump-tokens` takes 139 ms. The largest file, 24 KB, takes 11 ms in both. Starting the process takes 0.4 ms of that for the compiled lexer and 5 ms for Swift. These are the best of 15 runs.

Each of these was changed once in a copy of the repository. `bootstrap-check.sh` exited 1 every time, and 0 on an unchanged copy. The script stops at the first group that fails, so the other groups ran alone too.

| Change | What failed |
|---|---|
| The Kite lexer has no `<=` | its own tests, files, random edits and the interpreter. The edges missed it, so they now have every pair of symbols |
| The column of a token is one too small | its own tests and every group but limits |
| The column of an unknown escape is one too small | its own tests, errors, random edits and the interpreter |
| `unterminated text` instead of `unterminated string` | its own tests, errors, edges, random edits and the interpreter |
| `decode_utf8` in the C runtime repairs an unfinished character byte by byte | edges, on 3 inputs. The 400 random edits didn't find it |
| `bytes()` in the C runtime reads bytes as signed | the compiled tests and every group but the interpreter's |
| The script expects 28 files | the file count |
| The driver exits with 0 after an error | errors, edges and random edits |
| The driver doesn't exit with 3 after a trap | limits |
| A call from C doesn't take its own reference to the function | the calls and every group but limits and the interpreter's |
| A call from C doesn't free what the function returned | the leak check |

## Not in this change

- The parser, the checker and the emitter in Kite.
- Any use of the Kite lexer by the `kite` command.
- A way to raise the 1,000,000 item limit.
