# Kite

Kite is a small language for application logic. You write one `update` function that takes the current state and an action, and returns the next state plus any effects it wants run. The host app renders the state and runs the effects. The language is meant to be written by coding agents and read by people.

```
type State { name: String, saving: Bool, error: Option<String> }

enum Action {
  rename(String)
  saved(Result<String, HttpError>)
}

fn update(state: State, action: Action) -> Next<State, Action> {
  match action {
    rename(name) -> state.with(name: name, saving: true).then(http.post("/name", name, on: saved))
    saved(ok(_)) -> state.with(saving: false)
    saved(err(e)) -> state.with(saving: false, error: some(e.message))
  }
}

test "a failed save shows the error" {
  let app = start(State { name: "", saving: false, error: none })
  app.send(rename("ada"))
  app.expect_effect(http.post("/name", "ada"))
  app.respond(err(HttpError { status: 500, message: "down" }))
  expect app.state == State { name: "ada", saving: false, error: some("down") }
}
```

Tests live in the same file as the logic. The test host answers HTTP effects itself, so tests need no network. Every loop has a cap, every index is checked, and each test and each update runs under a step and memory budget. A bug stops that one test or rolls that one update back.

## Status

Kite is an early spike. Expect the language to change without notice.

- **The interpreter runs the whole language.** `kite check` and `kite test` cover everything in [REFERENCE.md](REFERENCE.md), including app cores with effects and rollback.
- **Whole programs compile to C.** `kite emit-program` turns a file and its tests into C that prints the same report as `kite test`, app cores included. Compiled programs have no step or memory budget.
- **The compiler to C is also written in Kite, and compiles itself.** [compiler/](compiler/) gives the same tokens, syntax tree, diagnostics and C as the Swift code. The C it prints for itself is committed, so a C compiler is enough to build a `kite` with every command.
- **`kite test` is also written in Kite.** It gives the same reports as the Swift one, with app cores, under the same budgets, and `--record` writes the same bytes.
- **The typed compiler covers a small part of it.** `kite emit-c` turns pure functions over Int, Bool, enums, flat records and one borrowed list into C, with typed Swift and TypeScript callers. The same C builds as a native object and as WebAssembly. It has no strings, multiplication, division or effects yet. It is written in Swift and in Kite too, and both print the same bytes.
- **No app can host a core yet.** Effects and rollback exist only in the test host, and budgets only in the interpreter.
- **Type annotations are parsed and not checked.** A misspelled field fails when the test runs it.
- **There is no release yet.** [dist.sh](dist.sh) builds archives for macOS and Linux on both processors and for WebAssembly, and a tag that starts with `v` makes a draft release of them. `install.sh` still builds from this repository, and nothing builds for Windows.

## Build

There are two builds of `kite`.

| | From the seed | With Swift |
|---|---|---|
| Needs | GCC or Clang | Swift 6.2 or later |
| `check`, `emit-program`, `dump-tokens`, `dump-ast` | yes | yes |
| `test` with all its flags, `watch` | yes | yes |
| `emit-c`, `emit-header`, `emit-swift`, `emit-ts` | yes | yes |

### From the seed, with a C compiler

[seed/compiler.c](seed/compiler.c) is the compiler from [compiler/](compiler/), compiled to C by itself. `build.sh` compiles it with the [runtime](runtime/). It needs GCC or Clang, a shell, and a libc with pthreads, on 64-bit Linux or macOS.

```sh
./build.sh
build/kite check examples/todos.kite
build/kite test examples/todos.kite
build/kite emit-program examples/todos.kite > /tmp/todos.c
cc -std=gnu11 -O2 -pthread -I runtime /tmp/todos.c runtime/kite.c -o /tmp/todos
/tmp/todos
```

The last command runs the tests of `todos.kite` as a compiled program and prints the same report as `build/kite test`. `build.sh` writes `build/kite` unless you name another file, so `./build.sh ~/.local/bin/kite` installs it. `CC` and `CFLAGS` choose the compiler and its flags. `CC` can have arguments, so the pinned Zig cross-compiles:

```sh
mise install
CC="mise exec -- zig cc -target x86_64-linux-musl" ./build.sh /tmp/kite-linux
```

The code is C11 with GNU extensions, so it builds with `-std=gnu11` or `-std=c11`, but not with `-Wpedantic -Werror`. CI builds it with GCC 14 and Clang 19 on Debian, with the system compiler on macOS, and with `zig cc` for Linux and macOS on x86_64 and aarch64. [seed-check.sh](seed-check.sh) checks the result, also without Swift on the machine. The [design](docs/specs/2026-12-19-kite-seed-design.md) lists the extensions.

### Archives and WebAssembly

`./dist.sh` builds `kite` from the seed with the pinned Zig and writes one archive for each of macOS arm64, macOS x86_64, Linux arm64, Linux x86_64 and WebAssembly into `dist/`, with `SHA256SUMS`. A binary is about 1.1 MB and an archive about 350 KB. The Linux builds are static with musl, so they run on any distribution. `VERSION` names the archives, and the default is `git describe`. The same sources, version and time give the same bytes, also from another folder. It needs GNU tar, which is `gtar` on macOS (`brew install gnu-tar`).

[release.yml](.github/workflows/release.yml) builds the archives when you start it by hand and on a tag that starts with `v`. It runs each archive on a machine of its kind, uploads them as workflow artifacts, and on a tag attaches them to a draft release, which a person publishes. `./dist-check.sh` is the check that it runs. CI runs it on Linux and macOS, in the jobs called Archives.

The WebAssembly archive holds `kite.wasm` and `kite.mjs`, which runs it with Node's WASI. It has `check`, `emit-program`, `test` with `--record`, and `watch`, with the output and exit status of the other builds. It needs Node 24 or later: the module uses WebAssembly exceptions for the traps that C does with `longjmp`, and Node 22 crashes on it.

```sh
node kite.mjs test examples/todos.kite
```

`kite.mjs` gives the module the whole file system, so absolute paths work. A relative path starts at the working folder and can't go up out of it. The program runs on the one stack of 64 MB that `dist.sh` sets, not on a thread with 1 GB, and calls still stop at 100000 deep.

### With Swift

This build has the same commands. It needs macOS 13 or later or Linux.

```sh
swift build -c release
.build/release/kite check examples/todos.kite
.build/release/kite test examples/effects.kite
```

To put `kite` on your PATH, run the install script. It builds the release CLI and copies it to `~/.local/bin`. Set `PREFIX` to install under another directory.

```sh
./install.sh
PREFIX=/usr/local ./install.sh
```

`./check.sh` runs everything CI runs. It also needs Python 3, Clang, which comes with the Swift toolchain, and [mise](https://mise.jdx.dev). `mise install` fetches the versions of jq, Node and Zig pinned in [mise.toml](mise.toml), and the check scripts put them on their own PATH. Zig links the WebAssembly modules. The binding checks fetch TypeScript 6.0.3 with `npm exec` on the first run.

```sh
mise install
./check.sh
```

`./check.sh lexer parser checker` checks only those parts of the compiler in Kite, `./check.sh emitter` only the emitter, `./check.sh interpreter interpreter-files-{1,2,3,4}` only `kite test`, and `./check.sh host` its app cores, `--record` and `watch`. Add `-sanitized` to the name of a part to run it with the sanitizers. `./seed-check.sh` checks the build from the seed, and `./check.sh programs` everything else. CI runs them as separate jobs.

`check.sh` tests each example on a temporary copy and fails if a run changed the copy. Only `kite test --record` writes to a source file. Update the counts in [check.sh](check.sh) when you add tests to an example.

## Write Kite

[REFERENCE.md](REFERENCE.md) is the whole language on one page. These files run as tests:

- [examples/todos.kite](examples/todos.kite) is a small app core.
- [examples/effects.kite](examples/effects.kite) covers effects, responses and rollback.
- [examples/language.kite](examples/language.kite) uses every feature once.
- [examples/algorithms.kite](examples/algorithms.kite) solves 39 interview problems.
- [examples/rules.kite](examples/rules.kite) is a checkout rule written for the compiler.

To compare the algorithms with brute-force Python references on random inputs, build the CLI and run

```sh
python3 tools/algocheck.py "$(mktemp -d)/cases.kite" 50 42
```

## Agent trials

The [trials](trials/) directory keeps two exercises in which an agent that had never seen Kite was given the reference page and a problem list. It holds the pages as given, the agents' solutions and a log of every `kite` command they ran. In the December trial the agent's 39 algorithms and two app cores passed hidden tests. Each trial also turned up gaps in the language and in the reference page.

`ALGO_RUNNER=compiled` runs the same cases through `kite emit-program` instead of the interpreter.

## Compile a whole program

`kite emit-program` prints one C file for a program and its tests. Compile it with the runtime in [runtime/](runtime/), which needs only GCC or Clang, libc and pthreads. Either build of the CLI can print it. With the Swift build, run

```sh
.build/release/kite emit-program examples/algorithms.kite > /tmp/algorithms.c
clang -std=c11 -O2 -pthread -I runtime /tmp/algorithms.c runtime/kite.c -o /tmp/algorithms
/tmp/algorithms
```

The program runs the tests and prints the report `kite test` would. It takes `--json`, `--quiet` and `--max-failures N`, and exits with status 1 if a test fails. A trap has the same message, line and column, and ends only its own test. A trap in `update` rolls that action back, and the test goes on.

A compiled program differs from the interpreter in these ways:

- It has no step budget and no memory budget. The caps on `while`, on recursion and on the size of a value still apply, and roll back an update that reaches one. An update that only the step budget would stop keeps running. In `examples/language.kite`, one test expects `ran out of steps`. Compiled, its loop runs to its cap of 1,000,000,000 and the test fails.
- `count`, `chars()` and `slice` work on Unicode code points, and the interpreter works on grapheme clusters. They differ on combining sequences, such as an `e` followed by a combining accent, and on a carriage return followed by a newline. In a printed string, the interpreter also leaves out the backslash before a quote, a backslash, a newline or a tab that has a combining accent after it.
- `lower()` and `is_alnum()` know only ASCII letters and digits.
- Strings are equal when their bytes are equal. The interpreter also treats composed and decomposed forms of a character as equal. `app.expect_failure` looks for its text the same way.
- A call that would overrun the 1 GB stack before it is 100,000 calls deep traps with `this call ran out of stack`. The interpreter crashes.
- `r.with(x: 1, y: 2)` with two unknown fields reports the first. The interpreter reports either one.
- What a test or an update holds when it traps, and lambdas that reach themselves through a variable, stay in memory until the program exits.

[program-check.sh](program-check.sh) compares the two on the files in [fixtures/](fixtures/), on all five examples and on random programs. The designs explain how [the generated code](docs/specs/2026-12-19-program-backend-design.md) and [the test host](docs/specs/2026-12-19-program-host-design.md) work.

To compare them on 80 other random functions and another random app core, build the CLI and run

```sh
python3 tools/randomcheck.py "$(mktemp -d)/random.kite" 80 2
```

### Call a compiled function from C

A C program can call any top-level function that takes Strings and returns a String, or a `Result` of two Strings. Build the runtime with `-DKITE_NO_MAIN` to leave out the `main` that runs the tests. Save this as `/tmp/shout.kite`:

```
fn shout(text: String) -> String { text + "!" }
```

And this as `/tmp/main.c`:

```c
#include <stdio.h>
#include <stdlib.h>
#include "kite.h"

extern KFn kv_shout;

int main(void) {
  KText argument = {"hello", 5}, result;
  KStatus status = k_call_strings(&kv_shout, &argument, 1, &result);
  fprintf(status == K_TRAPPED ? stderr : stdout, "%s\n", result.bytes);
  free(result.bytes);
  return status == K_RETURNED ? 0 : 1;
}
```

```sh
.build/release/kite emit-program /tmp/shout.kite > /tmp/shout.c
clang -std=c11 -O2 -pthread -DKITE_NO_MAIN -I runtime /tmp/shout.c /tmp/main.c runtime/kite.c -o /tmp/shout
/tmp/shout
```

It prints `hello!`. The status is `K_RETURNED` for a String or an `ok`, and `K_RETURNED_ERR` for an `err`. After a trap it is `K_TRAPPED`, and the result is the message with its place in the Kite source. Only one call can run at a time. `k_set_max_items(n)`, between calls, sets how many items one List, String, Dict or Set can hold. It starts at 1,000,000. [runtime/kite.h](runtime/kite.h) has the rest.

## The compiler in Kite

The compiler behind `kite emit-program`, the interpreter behind `kite test` and the typed compiler behind `kite emit-c` are also written in Kite, so that Kite builds with only a C compiler. There are six parts: the lexer, the parser, the checker, the emitter, the interpreter and the typed compiler. Each part has to print the same bytes as its Swift counterpart. They are pure functions from the source to tokens, to a syntax tree, to diagnostics, to C, to a test report and to bindings, and [compiler/main.c](compiler/main.c) reads the file and prints the result. Kite has no imports, so the parts are joined into one file.

```sh
cat compiler/lexer.kite compiler/parser.kite compiler/checker.kite compiler/emitter.kite compiler/interpreter.kite compiler/typed.kite > /tmp/compiler.kite
.build/release/kite emit-program /tmp/compiler.kite > /tmp/compiler.c
clang -std=c11 -O2 -pthread -DKITE_NO_MAIN -I runtime /tmp/compiler.c compiler/main.c runtime/kite.c -o /tmp/compiler
/tmp/compiler dump-tokens examples/todos.kite
/tmp/compiler dump-ast examples/todos.kite
/tmp/compiler check examples/todos.kite
/tmp/compiler check examples/todos.kite --json
/tmp/compiler test examples/algorithms.kite
/tmp/compiler emit-program examples/todos.kite > /tmp/todos.c
/tmp/compiler emit-ts examples/rules.kite > /tmp/rules.ts
```

The compiler can also compile itself. This builds a second one from the C that the first one prints, and the second prints the same C again:

```sh
/tmp/compiler emit-program /tmp/compiler.kite > /tmp/second.c
clang -std=c11 -O2 -pthread -DKITE_NO_MAIN -I runtime /tmp/second.c compiler/main.c runtime/kite.c -o /tmp/second
/tmp/second emit-program /tmp/compiler.kite | cmp - /tmp/compiler.c
```

The C holds the path that the command was given, so use the same path each time. `seed/compiler.c` is this C for the path `compiler.kite`. After a change to `compiler/`, `./seed/update.sh` writes it again, starting from the old seed.

Every command prints the same from the Swift code, except for the time that `check` and `test` took and what [REFERENCE.md](REFERENCE.md) says about Strings. [bootstrap-check.sh](bootstrap-check.sh) compares the two on every `.kite` file in the repository, on files with errors, on random programs and edits, and on thousands of sets of patterns for `match`. It also checks that the compiler compiles itself to the same C. Each output also has to match its pin in [fixtures/pins/](fixtures/pins/), a digest recorded from the Swift build, and `KITE_REFERENCE= ./bootstrap-check.sh` compares with the pins alone, without Swift. The driver exits with 0, with 1 for an error in the source, with 2 for wrong usage and with 3 when the Kite code traps. It traps when its source or its output is over 20,000,000 bytes, and on code nested deeper than 100,000 calls can follow, which is between 11,000 and 100,000 levels. The Swift code has neither limit. The designs of the [lexer](docs/specs/2026-12-19-kite-lexer-design.md), the [parser](docs/specs/2026-12-19-kite-parser-design.md), the [checker](docs/specs/2026-12-19-kite-checker-design.md), the [emitter](docs/specs/2026-12-19-kite-emitter-design.md), the [interpreter](docs/specs/2026-12-19-kite-interpreter-design.md) and the [typed compiler](docs/specs/2026-12-20-kite-typed-design.md) have the formats, the syntax tree, every diagnostic and runtime error, the order of the C, the rules of the budgets and the conventions of the code.

To compare them on 10,000 other random inputs, build both and run these. Other seeds have no pins, so `KITE_PINS=off` compares with the Swift build alone.

```sh
KITE_PINS=off python3 tools/lexcheck.py /tmp/compiler random 10000 2
KITE_PINS=off python3 tools/parsecheck.py /tmp/compiler random 10000 3
KITE_PINS=off python3 tools/diagcheck.py /tmp/compiler random 10000 4
KITE_PINS=off python3 tools/diagcheck.py /tmp/compiler matches 10000 5
KITE_PINS=off python3 tools/emitcheck.py /tmp/compiler trees 10000 6
KITE_PINS=off python3 tools/emitcheck.py /tmp/compiler edits 10000 7
KITE_PINS=off python3 tools/typedcheck.py /tmp/compiler programs 10000 8
KITE_PINS=off python3 tools/typedcheck.py /tmp/compiler mutations 10000 9
```

## Compile a rule and generate bindings

`emit-c`, `emit-header`, `emit-swift` and `emit-ts` are a separate, typed compiler for small pure functions that an app calls directly.

[examples/rules.kite](examples/rules.kite) decides a shop's checkout button. `summary` folds the cart lines into a count, a backorder count and a blocked flag. `checkout_button` takes the buyer, with a card that may be absent, and returns a label and a disabled flag. A Swift caller passes `KiteBuyer(signedIn: true, card: nil)`, and a TypeScript caller passes `{ signedIn: true, card: null }`. [rules-check.sh](rules-check.sh) compiles the file and calls it both ways. Both builds of `kite` have these commands. The ones below use the Swift build, and `build/kite` from the seed prints the same.

After building the CLI, run

```sh
.build/release/kite emit-c examples/rules.kite > /tmp/rules.c
.build/release/kite emit-header examples/rules.kite > /tmp/rules.h
.build/release/kite emit-swift examples/rules.kite > /tmp/rules.swift
.build/release/kite emit-ts examples/rules.kite > /tmp/rules.ts
clang -O2 -c /tmp/rules.c -o /tmp/rules.o
mise exec -- zig cc -target wasm32-freestanding -O2 -nostdlib \
  -Wl,--no-entry -Wl,--export=kiter_0_checkout_button -Wl,--export=kiter_1_checkout_button \
  /tmp/rules.c -o /tmp/rules.wasm
```

Compile the Swift source alongside the caller with `-import-objc-header /tmp/rules.h` and link the object. The command above exports both fields of `call_checkout_button`. TypeScript takes the Wasm instance's exports first. Swift uses Int64 and Bool, TypeScript uses bigint and boolean. The TypeScript wrapper rejects invalid enum names, booleans and out-of-range integers before calling Wasm.

Generate the bindings and binary together. Reordering enum cases changes their zero-based tags. Reordering fields changes the order of arguments or the meaning of each result slot. Mismatched versions can silently return a different valid result.

Scalar results use `kite_<name>`. A record result uses one export per field, `kiter_<index>_<name>`, numbered from zero in declaration order. The wrapper reads inputs once, then calls each export to construct a typed record. This can repeat the pure function's work for each field. Calls within the compiled module pass records by value.

Pass Int as a signed 64-bit `long long` or JavaScript BigInt, and Bool as a C int or JavaScript number equal to 0 or 1. The compiler checks signatures and bodies before printing source. Errors go to stderr.

### What the compiler accepts

Host functions can take and return Int, Bool, enums without payloads and flat records of those values. Construct records with named fields and read fields from parameters, literals or call results. Case names are global. An enum can compare for equality only with its own type.

Input records can also contain one level of child records. Either level can hold `Option<T>` fields where `T` is an integer, boolean or payload-free enum. Swift uses optionals and TypeScript requires an explicit `null` for absence. In declaration order each optional occupies a tag and value, with `(1, 0)` for absence and `(0, value)` for presence. The compiler can read these records. Record literals, results, list items and fold accumulators must still be flat with no optional fields.

A function can borrow one list of integers or flat records alongside scalar parameters and return a scalar or flat record. Pass the list by name to another function or fold it from left to right, for example `xs.fold(0, (best, x) -> if x > best { x } else { best })`. The seed and body must both be Int or both be the same flat record type. The two lambda names must differ, even for underscores. Empty lists return the seed. List literals in compiled functions, indexing, mutation and list results are unsupported.

Swift borrows an `[Int64]` or packs records into one temporary buffer. The C caller supplies a nonnegative `int` row count and a pointer to signed 64-bit slots. Each integer takes one slot. Each record takes one slot per field in declaration order, including zero-based enum tags and booleans encoded as 0 or 1. A null pointer is valid only with zero length. The TypeScript adapter validates and snapshots every element before copying the list into Wasm memory once per wrapper call. Link with `-Wl,--export=__heap_base` and export memory. These freestanding modules reserve the heap for temporary inputs. Do not share it with an allocator or retain a view across calls. The adapter grows memory in pages and writes each value in little-endian order.

Each block holds one expression. Use parameters, integer literals, addition, subtraction, negation, booleans, comparisons, logical operators and `if` with an `else`. Call declared functions with positional arguments in any declaration order. Recursive calls are rejected.

Match a Bool or enum with one arm per case or a final `_`. Every arm must return the same type. Clang statement expressions keep the match subject inside its branch and evaluate it once per match. Multiplication, division, remainder and effects still need the interpreter.

Compiled Int operations check signed 64-bit overflow. Overflow terminates the native process or raises a WebAssembly runtime error. If a host catches a Wasm trap, discard that instance before making another call. A trap can interrupt stack cleanup. The interpreter reports a diagnostic. Short-circuit operators and unselected branches skip their expressions. C can evaluate function arguments in either order, so traps carry no operand-specific message. Each result export evaluates the entire record, including fields the caller discards.

Inside a compiled module, an enum case can carry one Int, Bool or payload-free enum. A function with a payload enum in its signature stays private to the module. The C header and both host bindings omit it. Match a payload with a name or `_`. A name shadows any outer binding in that arm. Nested patterns and equality on payload enums are unsupported.

Use concrete `Option<T>` or `Result<T, E>` annotations with the same scalar payloads. A function's return type or the parameter at a call supplies the type for `some`, `none`, `ok` and `err`, including inside branches. A match subject like `some(1)` has no such context. Pass it through a typed function first.

## Example apps

[examples/apps](examples/apps/README.md) has iOS, macOS, Android, Linux and web apps whose checkout button the compiled rule decides.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Apache License 2.0. See [LICENSE](LICENSE).
