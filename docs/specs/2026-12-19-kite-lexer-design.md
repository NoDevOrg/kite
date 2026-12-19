# The lexer in Kite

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

1. **Files.** Sources are in `compiler/`, one file per part: `lexer.kite`, `parser.kite`, `checker.kite`, `emitter.kite`. A build concatenates them in that order. A part uses only names from itself and the parts before it, so every prefix of the list is a program too.
2. **Enum cases.** Case names are global and no variable, parameter or function may use one. A bare name in a pattern turns into a case as soon as some part declares a case with that name. Every case in `compiler/` has a prefix, and the prefixes belong to one part each: `tok_` for the lexer, `ex_`, `st_` and `pat_` for the parser, `ck_` for the checker and `em_` for the emitter.
3. **Functions.** Each part prefixes its functions: `lex_`, `parse_`, `check_` and `emit_`. The exceptions are the entry points `lex`, `parse`, `check` and `emit`, the dumps `dump_tokens`, `dump_tree` and `dump_diagnostics`, and the shared `source_error_line`.
4. **Other names.** Variables, parameters, fields, lambda parameters, loop variables and names bound in patterns never start with a case prefix. Types have no prefix. A part may not declare a type that an earlier part or the prelude has (`Result`, `Option`, `HttpError`). `kite check` on the concatenated files reports every clash.
5. **Shared types.** `lexer.kite` declares `Token`, `TokenKind` and `SourceError { message, line, col }`. Later parts return `err(SourceError { ... })` for their errors.
6. **Dumps.** Each part has `fn dump_...(path: String, source: String) -> Result<String, String>`, and the Swift CLI has a command that prints the same bytes. One line per item, ASCII only, with the text escape above.
7. **Caps.** Every `while` moves a byte offset or an index forward by at least one each time round, so its cap is the number of bytes or items it walks over. A loop whose progress isn't obvious states its measure in a comment.
8. **Text.** Compare bytes or ASCII Strings. `count`, `chars()` and String `slice` differ between the interpreter and compiled code on some text, so the compiler doesn't use them on text from the source.

## Where the two lexers differ

A List or String holds at most 1,000,000 items, and every value the Kite lexer makes has to fit. It traps on a source over 1,000,000 bytes, on a dump longer than that, and on a string token that grows past it when invalid bytes become U+FFFD. The Swift lexer has no such limit. The driver reports the trap and exits with 3.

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

## Not in this change

- The parser, the checker and the emitter in Kite.
- Any use of the Kite lexer by the `kite` command.
- A way to raise the 1,000,000 item limit.
