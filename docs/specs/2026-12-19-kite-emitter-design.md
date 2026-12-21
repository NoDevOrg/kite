# The emitter in Kite

> Since [the deletion of Swift](2026-12-20-delete-swift-design.md), the Swift sources this design names are gone, and the checks compare with pins in `fixtures/pins/` instead.

## Why

The aim is a Kite that builds with only a C compiler. The [lexer](2026-12-19-kite-lexer-design.md), the [parser](2026-12-19-kite-parser-design.md) and the [checker](2026-12-19-kite-checker-design.md) are written in Kite. This change adds the last part of the compiler, the emitter, and requires it to print what `kite emit-program` prints. The compiler can then compile its own source. The next change commits that C as a seed.

## What exists

- `ProgramCompiler.swift` turns a checked tree into C in one pass. `compileProgram` loads the file, checks it and prints the C, or one error.
- `compiler/checker.kite` has `check_load(source)`, which merges the prelude, and `check(program, size)`.
- `compiler/main.c` runs `dump-tokens`, `dump-ast` and `check`.
- `bootstrap-check.sh` compiles the joined parts with the Swift emitter and compares each part with its Swift counterpart.

## Decisions

1. **No language changes, no type checking, no budgets in compiled programs, the typed modes stay as they are (coordinator).**
2. **`kite emit-program <file>` is the reference (coordinator).** Its stdout, its stderr and its exit status all have to match, except for wrong usage, where the driver prints its own usage, and above the driver's limits. `ProgramCompiler.swift` doesn't change. Its output has no order to fix, see "Order".
3. **`fn dump_program(path: String, source: String) -> Result<String, String>` (my call).** `ok` is the C. `err` is the error line. `emit(program, own, path, size)` returns the C for a program that has no diagnostics. `program` includes the prelude and `own` doesn't.
4. **The driver's command is `emit-program <file>` (coordinator).** It prints an `err` to stderr, where the other commands print to stdout, because the reference does. That includes the line for a file that can't be read.
5. **One loop with a list of work (coordinator for no recursion, my call for the shape).** See "How it works".
6. **No seed and no CI job without Swift (coordinator).** The fixed point is checked on each run and its C is thrown away. The [next change](2026-12-19-kite-seed-design.md) commits it.
7. **`check.sh` takes the part to run (my call).** `./check.sh` runs everything. `./check.sh front` and `./check.sh emitter` build `kite` and run one half of `bootstrap-check.sh` each, and `./check.sh programs` builds `kite` and runs all the others. CI has a job for each on each host. The first run had one job for all of `bootstrap-check.sh`, and it took 17 minutes on Linux, where the limit is 10. The [interpreter's change](2026-12-19-kite-interpreter-design.md) split `front` into parts by name, because it had passed 10 minutes once.

## Order

Swift's sets and dictionaries have another order in every process. The emitter has seven, and none of them reaches the output:

| Collection | Use |
|---|---|
| `lambdaNames`, `caseNames`, `plainCases` | `contains` |
| `knownNames` | `insert` says whether a name is new. The order is in the array `names` |
| `stringIndex` | a lookup by bytes. The order is in the array `strings` |
| `builtins`, `ops` | a lookup by key |

Closures that change state run in a fixed order too. `name($0)` and `frame.capture($0.slot)` run inside `map` on an array, which is eager and goes in order. `loop` and `indented` call their closure once, between two lines. The output has no floating point, no date and no locale. The path and every literal print as escaped UTF-8 bytes. The path is the one given on the command line, so one file under two paths gives two outputs.

Fifty runs on each of the 29 tracked files and the joined parts gave one output for each. The script repeats a smaller form of this, and pins the C of a sample, which has to be the same on both hosts.

## What can go wrong

Every way that `kite emit-program` can end without C:

| Place | What it prints | Exit |
|---|---|---|
| `main.swift`, no file, or something after the file that `parseOptions` refuses: an unknown flag, a second file, or a flag without its number | the usage, on stdout | 2 |
| `main.swift`, a flag after the file that `kite test` has | the usage, on stderr | 2 |
| `readSource` | `P:1:1: error: can't read P`, on stderr | 1 |
| the lexer or the parser on the user's file | its error, on stderr | 1 |
| the checker | the first diagnostic in the order `kite check` prints them, and no other, on stderr | 1 |

The driver prints its own usage for the first two, on stderr with status 2, as it does for its other commands. `kite emit-program --json` takes `--json` for a file, and so does the driver.

`compileProgram` also catches errors that aren't a `KiteError`. Nothing it calls throws one. It parses the prelude too, which can't fail. `ProgramCompiler` has no refusals of its own. It relies on the checker in six places that would crash otherwise: the operator's name in `ops` (twice), the type of a record, its given fields, the innermost loop of a `break` or `continue`, and the variable of an assignment.

## How it works

The output is the header, the path, the names, the string constants, the prototypes, the static data, the functions, the test table and `k_app_update`. Names and strings are numbered or listed in the order in which the emitter first meets them, so the order of the walk shows in the output and the Kite emitter has to walk in the same order.

The Swift emitter calls itself for each level of the tree and keeps its state in a class. Kite has neither shared mutable state nor calls deep enough for the chains that the parser accepts. Passing the state through functions would copy it, because a list changes in place only while one variable holds it. So `emit_functions` is one loop that owns all the state in `var`s. It takes the next `EmitOp` from a list of work, the next one last. An op either writes a line or opens an expression, which puts the ops for its parts back on the list. Functions outside the loop are pure. They turn an expression into ops, a pattern into conditions, or look a name up.

| Swift | Kite | Why the bytes are the same |
|---|---|---|
| `frame.code`, one string for each function | one list of lines. A lambda's lines sit on top of its parent's and leave the list when the lambda ends | a function is written when it ends, so inner lambdas come first, as `functions +=` does |
| `prototypes +=` | a list that grows when a function starts | an outer function comes before its lambdas |
| `stringIndex`, keyed by bytes | a Dict from the C literal to its index, in insertion order | the escape is ASCII and gives each sequence of bytes its own text. A Dict keyed by the String itself would join composed and decomposed letters in the interpreter |
| `knownNames` and `names` | a Set, in insertion order | names are ASCII |
| `string(x)` and `name(x)` inside an interpolation | a line is a list of parts, and the loop registers the names and strings in it from left to right when it writes the line | interpolation runs from left to right. The one string that is registered before its line, the source of an `expect`, has its own op |
| `frame.scopes`, `frame.parent` | one list of variables, with the first index of each scope and each frame | a scope never has a name twice, so a walk from the end finds what Swift finds |
| `frame.captures` | a list for each open frame, outermost first | a capture enters the parent's list before the child's |
| `frame.high`, `loops`, `loopCount`, `lambdaCount` | `var`s. A frame's are saved on a list while its lambdas run | |
| the closures of `loop` and `indented` | ops that start and end a loop or an indentation | |
| values returned from `bind`, `bindParts`, `openScope` and `statements` | a `var` with the first free slot, that the next op reads | |
| `\(n)` for an Int | `to_string()` | both print decimal digits and a `-` |
| `String(UnicodeScalar(byte))` and octal digits | bytes and `decode_utf8()` | |
| `Set<String>` of the names that lambdas read | a Set filled by a walk with its own list | only membership matters |

The order in which the numbers are given out is the part that is easy to get wrong:

- The fields of all types come first, the prelude's `HttpError` included. Then all functions, then all tests. A test's name is registered after its body.
- A prototype comes when a function starts, and its definition when it ends. Lambdas are numbered when they start, and the numbers of lambdas and loops never start again.
- An `expect` registers its source before its operands. A method's name comes after the receiver and before the arguments, the labels after all arguments, and the name of an update in place after its arguments. The strings in the pattern of an arm come before its body, and after the body of the arm before it.
- A loop gets its number after its list or its cap. Its condition belongs to the loop around it.
- Each expression reserves its slot before its parts. A call also reserves the slot after the callee, even without arguments, and an update in place such as `xs = xs.drop_last()` reserves the slot of a first argument that it doesn't have. A loop starts counting from its own first slot, both its cleanup lines use what its body needed, and afterwards the larger of the two counts holds.
- A name that a scope already has keeps its slot, whether that is a cell or not, and the new value moves there. A `let` with a plain name or `_` then gives its own slot back, but only if no cells sit between them.

A record type can declare a field twice, and a literal then writes that field's value twice. Literals inside one another double it each time: 13 levels in 140 bytes of source give 440 KB of C. So no cap for the loop follows from the size of the source. Its cap is 1,000,000,000,000, like the checker's search, and the item limit stops the lines of one function long before it. The cap of each other loop is the number of items it walks.

## Limits

The driver's limit of 20,000,000 items for one value holds for the source and its tokens, as in the earlier parts, and for the C. Nested blocks indent and nested patterns repeat the path to each value, so for those the C grows with the square of the depth. The Kite emitter traps where the C goes over the limit, and the driver exits with 3. Swift prints it.

## The fixed point

`bootstrap-check.sh` joins the four parts into `compiler.kite` and goes through these stages in one directory, with the same relative path each time, because the C holds the path.

1. `kite emit-program compiler.kite` gives C1. Clang builds driver 1 from it.
2. Driver 1 runs `emit-program compiler.kite`, which gives C2. It has to be C1.
3. Clang builds driver 2 from the file C2. Driver 2 gives C3 on the same source. It has to be C2.

Equal C1 and C2 show that the Kite emitter agrees with the Swift one on this source. Equal C2 and C3 show that a compiler built without the Swift emitter reproduces itself. If C1 and C2 are equal, so are C2 and C3 unless the build or the program depends on something else, such as memory it never set. The stage still runs, because it is the one that the next change depends on. All of this says something about one input, the compiler. The other checks are for the rest.

## Checks

`tools/emitcheck.py` compares the driver with `kite emit-program` on stdout, stderr and exit status.

- **The sample.** A source with functions, a lambda that captures a cell, a loop, a match, a test and a core, and its C written out in `fixtures/emitted.c`. So two emitters that are wrong in the same way don't pass, and both hosts have to print the same.
- **Repeated runs.** `kite emit-program`, 20 times on each of several inputs.
- **Files.** Every tracked `.kite` file and the joined compiler, with how many give C and how many give an error.
- **Errors.** A source for each row of "What can go wrong" that the driver shares, with the message written out. The pinned sources of `lexcheck.py`, `parsecheck.py` and `diagcheck.py` too, where the line on stderr has to be the first of the errors written there.
- **Usage.** The driver's usage, its stream and its status, next to the status of `kite`.
- **Constructs.** Small sources with the piece of C that each has to contain. The tool requires that they use, between them, every kind of node in the tree dump and every runtime name that `ProgramCompiler.swift` writes.
- **Text.** Every byte in a string, characters of each length in UTF-8, composed and decomposed accents, invalid UTF-8, paths with quotes and backslashes.
- **Nesting.** Deep and long constructs.
- **Limits.** C just under the limit, and over it.
- **Random programs.** The programs of `randomcheck.py`, and the edits of `diagcheck.py` and `parsecheck.py`, those that check clean and those that don't.
- **The interpreter.** `dump_program` on every tracked file, the joined compiler and the pinned sources that are valid UTF-8, with larger budgets. A source with other bytes can't be written as a String in a test.
- **Sanitizers.** Files, errors, constructs, text and random programs, with leak detection on Linux.

`bootstrap-check.sh` also checks the fixed point, checks the names of four parts, and builds the five examples from the Kite emitter's C and compares their reports with `kite test`. `examples/language.kite` runs without its runaway test, as in `program-check.sh`.

## Checked

All of this ran on Linux on arm64 with 20 cores, at the commit that adds this section or the one before it. CI repeats `check.sh` on macOS and on Linux.

**The script.** `./check.sh` exits with 0, and so does each part. The three parts together print the same 68 lines as the whole. The comparison covers 30 files and the joined compiler, 790 sources with errors, 143 small sources, 572 sources with text, 35 deep or long ones, and 4,060 random inputs. The interpreter group covers 30 files, the joined compiler and 996 pinned sources with `--max-steps 100000000 --max-memory 2000 --max-items 20000000`. Under the sanitizers, with leak detection, the groups cover the files, the errors, the constructs, the text, the nesting and 810 random inputs.

**The fixed point.** The joined compiler has 134,497 bytes and its C 598,983. That is 3.0% of the driver's limit, so there is room for C 33 times as large. C1, C2 and C3 are the same.

| Stage | Time |
|---|---|
| `kite emit-program`, the Swift emitter | 43 ms |
| Clang builds driver 1 with `-O2` | 3.3 s |
| driver 1 emits the compiler | 87 ms |
| Clang builds driver 2 | 3.3 s |
| driver 2 emits the compiler | 87 ms |

**Large random runs, by hand.** No output differed.

| Inputs | Seed | Plain, total | Gave C | Had an error | Sanitized, total | Gave C | Had an error |
|---|---|---|---|---|---|---|---|
| random programs with every construct | 1001, 2001 | 40,000 | 40,000 | 0 | 5,000 | 5,000 | 0 |
| programs of `randomcheck.py` | from 1001, from 5001 | 1,500 | 1,500 | 0 | 100 | 100 | 0 |
| edits of programs | 1001, 2001 | 30,000 | 5,864 | 24,136 | 4,000 | 814 | 3,186 |
| edits of tokens | 1001, 2001 | 60,000 | 3,071 | 56,929 | 5,000 | 254 | 4,746 |

**Each check broken once.** Each break was made in a fresh clone, where `bootstrap-check.sh` exited with 1. The C that the broken emitter printed for the compiler still compiled, so none of these is a failed build. Where the emitter's own tests stop the script first, the groups of `emitcheck.py` also ran directly on the broken driver.

| Break | What stopped the script | Groups that differ |
|---|---|---|
| lambdas named `kL_` instead of `kl_` | the emitter's own tests | sample, files, errors, constructs, random |
| the names in reverse order | the emitter's own tests | all |
| the functions in reverse order | the fixed point, the sample, the files, the interpreter | all but text |
| `?` without its escape | the emitter's own tests | sample, files, text, random programs with every construct |
| `return r;` in place of `goto ret;`, which skips the cleanup | the emitter's own tests | all but text |
| a captured `var` without its cell | the emitter's own tests | sample, files, constructs, random |
| a colon more in "unknown name" | the checker's own tests | files, errors |
| the error on stdout | files | files, errors |
| exit status 0 after an error | files | files, errors |
| a space more in `k_not(`, which no test of the emitter pins | the fixed point (C1 and C2 differ), the sample, the files, the interpreter | all but errors and text |
| the driver's usage on stdout, or without `emit-program` in it | the usage checks | none, they don't run wrong usage |
| the files for the four odd paths missing | not run | text |

Each new step that runs in the background also failed once, with a wrong count or an extra byte: the fixed point, the examples, the plain groups, the sanitized groups and the interpreter group. The script exited with 1 each time. Swift's output needed no fix for its order, so there is no such fix to break.

**What this doesn't cover.** The comparison shows that the two emitters agree, not that the C is right. `program-check.sh` and the five examples are for that. The random programs with every construct pass the checker but mostly make no sense to run, so nothing runs them. Nothing compares paths that aren't UTF-8, or C over the driver's limit.

## Found on the way

- The first random programs found a mistake that the 30 files and the compiler itself don't show. `xs = xs.drop_last()` in a loop reserves a slot for an argument that isn't there, and the Kite emitter didn't, so a cleanup line had another number. The fixed point held all the while. A small source now pins it.
- Neither the Swift emitter nor the runtime needed a change.

## Code review

gpt-6.2-sol reviewed the diff from `kite-checker`. It found no input where the emitters differ.

- The usage checks mixed stdout and stderr and only looked for the word `usage:`. Accepted. They now compare the driver's whole usage, on stderr, and require an empty stdout.
- The four odd paths could all have been unreadable and still passed. Accepted. Each has to give C now.
- The line about 51 calls from C says "also with the sanitizers", where 42 calls run, 35 of them traps. Declined here, because the line came with an earlier change and the calls themselves are counted correctly.

## Not in this change

- A committed seed, and a CI job without Swift.
- Any use of the Kite emitter by the `kite` command.
- The typed modes, the interpreter and the test runner in Kite.
- A step or memory budget in compiled programs.
- A change to the runtime or to what the Swift emitter prints.
- Paths that aren't UTF-8. Swift repairs them before it prints them.
