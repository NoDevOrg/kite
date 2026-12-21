# Whole-program C backend

> Since [the deletion of Swift](2026-12-20-delete-swift-design.md), the Swift sources this design names are gone, and the checks compare with pins in `fixtures/pins/` instead.

App cores came in the next change. Its [design](2026-12-19-program-host-design.md) replaces decision 15. It also made the interpreter trap on `abs` of the smallest Int, which crashed it before, so that difference is gone from the list below.

## Why

Kite's toolchain is written in Swift. The aim is a Kite that builds without Swift, and the first step is a compiler that turns any Kite program into C. `kite emit-c` can't grow into that. It compiles typed, pure functions and callers depend on its exact output. This adds a second mode beside it.

The steps after this one port the emitter to Kite and require its output to match the Swift emitter byte for byte. So the emitter stays small and the C runtime does the work.

## What exists

- `Interpreter.swift` runs a checked program. It is the reference for every value, message and location.
- `Runner.swift` runs the tests, and `main.swift` prints the text and JSON reports.
- `Compiler.swift`, `Layout.swift` and `Bindings.swift` are the typed mode. Nothing here changes them.

## Decisions

1. **Command (user).** `kite emit-program <file.kite>` prints one C file for the whole program, tests included. The typed modes stay as they are.
2. **Runtime (user).** `runtime/kite.h` and `runtime/kite.c` are handwritten C11 on libc, with the GNU C extensions that GCC and Clang share. It said Clang until the [seed](2026-12-19-kite-seed-design.md) was built with GCC. Only two versions of GCC needed a change, for a false warning. The runtime's `main` runs the tests and prints the same text and JSON reports as `kite test`. It takes `--json`, `--quiet` and `--max-failures N` and exits with the same status.
3. **Thin emitter (user).** `ProgramCompiler.swift` builds strings over the AST in source order. It never iterates a dictionary. The runtime owns type checks, method dispatch, equality, rendering, sorting, dicts, sets and traps.
4. **Values (user).** Values are boxed, dynamically typed and reference counted. A list, dict or set changes in place when its reference count is 1.
5. **Traps (user).** Messages, lines and columns match the interpreter. A trap ends only its own test, through `longjmp`.
6. **Budgets (user).** Compiled programs have no step budget and no memory budget.
7. **Strings (user).** Strings are UTF-8. `count`, `chars()` and `slice` work by code point. `lower()` and `is_alnum()` know ASCII only.
8. **Lambdas (user).** A lambda reads the current value of an enclosing `var`.
9. **Recursion (user).** Tests run on a thread with a 1 GB stack, and a call 100,000 deep traps. The runtime asks for the stack with `pthread_attr_setstacksize`, which macOS and glibc both have. Every call checks that 16 MB of it is left, which is more than any one generated frame needs.
10. **Language freeze (user).** No language changes.
11. **Code shape (my call).** Each function owns an array of value slots, `V t[N]`, used as a stack. An expression compiles to statements that leave its result in slot `d` and use only the slots above it. Runtime calls take a pointer to the first operand, consume the operands and leave the result there. `return`, `break` and `continue` become `goto`, and the code at the label clears the slots the jump skipped. This keeps reference counts right on early exits without tracking temporaries in the emitter. The failure a trap reports lives in a static, not in a local of the function that called `setjmp`, so `longjmp` can't lose it.
12. **Scopes (my call).** The interpreter looks names up when a lambda runs, in scopes that may have gained names since the lambda was made. `let f = x -> g(x)` followed by `let g = ...` in the same block calls the new `g`. To match, every name that a statement list declares and some lambda in the same function reads gets a cell. The block creates its cells, empty, on entry. A lambda that reads an empty cell falls back to the next scope out. Parameters and names bound by `match` or `if let` never change, so lambdas copy them. A lambda nested in another captures through it, empty cells included. A loop body is a new block each time round, so it gets new cells.
13. **Dict and set identity (my call).** An entry stores its key's rendered text and is found by that text, as in `Value.swift`. Two dicts that are equal but were filled in a different order are different keys. Every lambda renders as `<fn>`, so all lambdas are one key. Setting an existing key replaces the stored key and keeps its position.
14. **Sort (my call).** The runtime ports the comparison order of the sort in Swift 6's standard library, which sorts fewer than 64 items by insertion alone. A list that can't be sorted reports the first pair that doesn't compare, so the order decides the message.
15. **Out of scope constructs (my call).** Only `start` creates an app and only `http` creates an effect. `emit-program` rejects either name where it means the builtin, and any `.then`, with the file, line and column on stderr and exit status 1. `app.send` needs no rule, because without `start` there is no app to send to.
16. **Report path (my call).** The C file records the path given to `emit-program`, so the text report prints the same locations.

## Evaluation order

The interpreter's order shows up in which trap fires first, so the emitter keeps it.

- A record literal evaluates its fields in the order the type declares them. If a field is written twice, the first one counts and the second is never evaluated.
- A call evaluates the callee, including the field lookup in `value.name`, before the arguments.
- `x = x.append(v)`, and the same form with `set`, `drop_last`, `remove` and `add`, evaluates the arguments and then changes `x` directly. It never reads a record field that has the method's name.
- `xs[i][j] = v` evaluates `i`, `j` and `v`, and then looks at `xs`.
- `&&` and `||` check the left operand before they decide to evaluate the right one.
- `while` evaluates its cap once, before the condition. A `break` inside the condition leaves the loop around it, because the loop's own `break` covers only the body.
- A block that ends in anything but an expression is unit.

## Traps the runtime has to raise

The strings below are shortened. The failing fixture compares the full text of each one.

| Group | Messages |
|---|---|
| Arithmetic | `integer overflow in X op Y`, `integer overflow in sum`, `division by zero`, `can't apply 'op' to X and Y` |
| Booleans | `'op' needs Bool operands, got X`, `'!' needs a Bool`, `if needs a Bool condition`, `while needs a Bool condition` |
| Loops | `while loop at L:C hit its cap of N iterations`, `a while loop's cap must be an Int of 0 or more`, `for needs a List, got X; ...` |
| Patterns | `let`, `var` or `for` followed by `pattern doesn't match X`, `no arm matched X` |
| Indexing | `index I is out of range for a list of N item(s)`, `a list index must be an Int, got X`, one message each for String, Dict and tuple, `X can't be indexed` |
| Index assignment | `only list items can be assigned with [i], not items of X`, `an index must be an Int` |
| Fields | `T has no field 'f'; its fields are ...`, `a N-tuple has no field .I`, `X has no field 'f'` |
| Calls | `functions take positional arguments; drop the labels`, `expected N argument(s), got M`, `C takes N value(s)`, `X is not a function`, `recursion is deeper than 100000 calls` |
| Builtins | the argument messages of `range`, `min`, `max`, `abs`, `dict` and `set` |
| Methods | `X has no method 'm'`, `m takes no arguments`, `one argument` or `two arguments`, the in-place wording (`append takes one item`, `set takes (index, value)`, `set takes (key, value)`, `remove takes one key` on a Dict, `remove takes one item` on a Set, `add takes one item`, `drop_last takes no arguments`), `set needs an Int index`, `at needs an Int index`, `slice takes (from, to) Ints`, `m's function must return a Bool`, `sum needs a list of Ints`, `join takes a String separator`, `join needs a list of Strings, found X`, `can't sort: X and Y don't compare`, the two `with` messages, the `or` and `or_err` messages |
| Limits | `W would hold N items; a value can hold at most 1000000 (--max-items)` for `range`, list and String `+`, `append`, dict `set`, set `add` and `join` |
| `?` | `? needs a Result or an Option, got X` |
| `expect` | a diff, `it is false` with both sides or alone, `needs a Bool, got X`, `has nothing to compare with` |

The checker already refuses unknown names, bad assignments, misplaced `break`, `return` and `?`, and record literals with missing or unknown fields. `emit-program` runs the checker first, so the runtime has no messages for those.

## Where a compiled program differs from the interpreter

- There are no step or memory budgets, so a program the interpreter stops for either one keeps running.
- Swift counts grapheme clusters, treats canonically equal strings as equal and knows all of Unicode. The runtime counts code points, compares bytes and changes case only in ASCII. Results differ on combining sequences, on a carriage return followed by a newline, and on non-ASCII letters and digits.
- A call that would overrun the 1 GB stack before 100,000 calls traps with `this call ran out of stack`. The interpreter crashes when that happens to it.
- `r.with(x: 1, y: 2)` with two unknown labels reports the first. The interpreter reports either one, and the choice changes between runs.
- Memory held when a trap fires is not freed until the program exits.
- Lambdas that reach themselves through the variables they read, alone or through each other, stay alive until the program exits.
- `--record` and the limit flags don't exist. A compiled program never writes to a source file.

## Checks

`program-check.sh` runs from `check.sh` on macOS and Linux.

- It compiles each covered file with `-std=c11 -Wall -Wextra -Werror`, runs it, and compares the JSON and text reports with the interpreter's, dropping only the timing. Covered files are `examples/algorithms.kite`, `examples/rules.kite` and the four files in `fixtures/`. In `programs.kite` and `cycles.kite` every test passes, and in `failures.kite` and `limits.kite` every test fails.
- It repeats the failing fixture with `--quiet` and with a small `--max-failures` to compare the grouping, and compares the exit status each time.
- It runs `tools/algocheck.py` against the interpreter and against the compiled binary.
- It builds with address and undefined behavior sanitizers and compares the reports again, for every covered file except `limits.kite`. The address sanitizer can't follow a `longjmp` out of 100,000 calls. On Linux it also checks that the algorithms, `programs.kite` and `rules.kite` leak nothing. Apple's clang has no leak detection, so macOS prints a line that says it was skipped.
- It checks that each out of scope construct fails with a location, an empty stdout and status 1.

## Checked

Run on 2026-12-19 on Linux (aarch64) with Swift 6.4.1 and its clang 21.

| Check | Result | What it doesn't cover |
|---|---|---|
| `./check.sh` | exit 0, typed compiler checks included | macOS and other compilers, which CI runs |
| Reports on `failures.kite` and `limits.kite` | 250 failing tests give the same JSON. The text report of `failures.kite` matches plain, with `--quiet` and with `--max-failures` 0, 3 and 1000 | Anything the spec lists as a difference |
| Reports on passing files | 33 fixture tests, 9 in `algorithms.kite`, 3 in `rules.kite` | Programs that use an app |
| `algocheck.py`, 50 cases, seeds 42 and 7 | 1,959 passed and 0 failed for each seed, through both runners | Traps, since every case passes |
| Sanitizers | no reports on five files, no leaks in three | `limits.kite` |
| A function with 1,505 slots that never stops calling itself, built with `-O0`, by hand | traps with `this call ran out of stack`, and the next test passes | It is not part of `check.sh` |
| Random programs, by hand | 3,600 generated functions with nested loops, lambdas, shadowing, early exits and in-place updates gave the same JSON under the sanitizers | The generator was a throwaway script and is not in the repository |
| Earlier trial solutions, by hand | four files, 49 tests, same JSON | They are not part of `check.sh` |

Each of these was changed once in a copy of the repository. `program-check.sh` exited 1 every time, and 0 on an unchanged copy.

| Change | What failed |
|---|---|
| The runtime says `divide by zero` | the JSON and text diffs of `failures.kite` |
| `/` returns one too many in the runtime | the diffs of every file that divides, `algorithms.kite` included |
| `max_profit` adds instead of subtracting | the count of passing tests in `algorithms.kite`. Through the compiled `algocheck.py`, 47 of 1,959 tests failed |
| The JSON report adds one to every line | the JSON diff |
| The text report drops a space after `FAIL` | the text diff |
| The runtime always exits 0 | the exit status comparison |
| A call doesn't clear its arguments | the leak check |
| A shared list changes in place | the diff of `programs.kite` |
| `for` doesn't count its reference to an item | the compiled programs crash |
| The script expects a refusal one column off | the refusal check |

One check found a bug while this was written. Swift counts a composed `é` and an `e` with a combining accent as one dictionary key, so the emitter gave both literals the same C constant. `failures.kite` has a test for each spelling, and the emitter now looks literals up by their bytes.

The code review found three more, and each has a test now:

- Functions named `low` and `low_value` got the same C name.
- An enum case named like a builtin hid the builtin. The interpreter does the opposite.
- A NUL in a String cut off the failure message.

## Not in this change

- `start`, `app.*`, `http.*` and effects.
- The parts of `examples/language.kite` that need them.
- Budgets in compiled programs.
- Changes to the Swift interpreter, the typed compiler or the language.
