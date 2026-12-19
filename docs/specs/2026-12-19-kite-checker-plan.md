# The checker in Kite: plan

Goal: the compiled `compiler/checker.kite` prints the same bytes and exits with the same status as `kite check` and `kite check --json`, except for the time in the summary line. The design is in [2026-12-19-kite-checker-design.md](2026-12-19-kite-checker-design.md).

## Architecture

`cat compiler/lexer.kite compiler/parser.kite compiler/checker.kite` is one program. `dump_diagnostics` and `dump_diagnostics_json` call `check_source`, which calls `check_load` and `check`. `check` collects the declarations and then loops over a list of statements and expressions still to check. Functions for one item return the items below it and the diagnostics it has.

## Constraints

- No change to the language, the typed modes, `ProgramCompiler.swift`, `Interpreter.swift` or the runtime.
- `Checker.swift` changes only where its output had no defined order.
- `trials/` is read and never written. `examples/apps/`, `apps-check.sh` and its workflow belong to another change.
- The conventions in the lexer's design bind `checker.kite`. The scripts run on macOS's bash 3.2 and on Linux.
- The CI job stays under 10 minutes on both hosts.
- No emitter, no use of the Kite checker by the `kite` command, no new diagnostic. The driver takes only `--json`, and paths that aren't UTF-8 are out of scope.

## Review focus

Output that depends on hash order, the search for missing cases, the order of two diagnostics at one place, what a redeclared prelude type does, caps that could be too small, and checks that can't fail.

## Changes from review

A different model, gpt-6.3-astra, reviewed the spec and plan against the source. This section wins over the tasks below. It found the same five places that depend on hash order, and all 22 messages as listed.

Accepted:

- The sort of the diagnostics stays as it is, because Swift documents `sorted` as stable. Only the five suggestions change.
- The design states the item limit. Task 3 gets a `limits` group: JSON of several megabytes that both print, and a program whose JSON is over the limit.
- The caps have a reason each. The walk's is three times the source's size. A value's path has at most one constructor for each pattern and at most one column for each byte of an enum, so its cap is the square of the size. The search has no useful bound, and the design says so.
- The oracle's claims are narrower, as the design now says. It doesn't reproduce the wording or the cutoff.
- `checkExpr report 6` gets written sources: an empty match, a nested value, and exactly eight of nine.
- The matches also cover a bare name of a case with a payload, `c()` with no values, eight values inside one child and spread over several, and a ninth in both.
- The interpreter's comparison names the function and the flags for each command, removes the time, and leaves out sources that aren't UTF-8. An unreadable file is tested with the driver.

Declined: nothing.

## Tasks

Each ends in a commit. Tests come with the code they test.

### 1. Defined order in the Swift checker

Files: `Sources/kite/Checker.swift`, `tools/diagcheck.py`, `bootstrap-check.sh`.

Sort the candidates of the five suggestions. The `ties` group runs `kite check` 20 times on each input and requires the written answer every time. It has to fail before the change.

### 2. The checker and the driver

Files: `compiler/checker.kite`, `compiler/main.c`, `tools/namecheck.py`, `bootstrap-check.sh`.

The checker with its own tests, the two commands, usage errors, and the three-part joined file.

### 3. The comparison

Files: `tools/diagcheck.py`, `tools/lexcheck.py`, `bootstrap-check.sh`.

The groups of the design. The pinned errors have an entry for each place in `Checker.swift`:

| Place | Diagnostics | Sources |
|---|---|---|
| `check report 1` | 1 | two types, `HttpError` |
| `check report 2` | 2 | two enums, `Option` with other cases and then a match on `some` |
| `check report 3` | 3 | two enums, one enum twice, `ok`, `some` |
| `check report 4` | 4 | two functions, a built-in, a case, a prelude case |
| `check checkBinding 1` | 5 | one parameter, two parameters, with 4 at the same place |
| `checkBlock checkBinding 1` | 5 | `let`, `var` with a bare case name |
| `checkBlock report 1` | 6 | `let` and `var` with `c(x)`, a number, a tuple that holds one, `some(x)` |
| `checkBlock report 2` | 7 | one lambda, two lambdas, an index, a `var` of the outer lambda |
| `checkBlock report 3` | 8 | a `let`, a parameter, a loop's name, a function, a built-in, a case, a `var` that a `let` shadows |
| `checkBlock report 4` | 9 | with and without a suggestion, after its block has ended |
| `checkBlock report 5` | 10 | a case, a number, a bare case name |
| `checkBlock checkBinding 2` | none | listed as a place that can't report |
| `checkBlock report 6` | 11 | `break`, `continue`, inside a lambda in a loop |
| `checkBlock report 7` | 12 | in a test, and none inside a lambda in a test |
| `checkExpr report 1` | 13 | with and without a suggestion, each scope that has ended, a name before its `let`, a name in its own `let` |
| `checkExpr report 2`, `3` | 14, 15 | one and several, both at once, a suggestion, a tie |
| `checkExpr report 4` | 16 | with and without a suggestion, an enum's name |
| `checkExpr report 5` | 17 | a name, `_`, a tuple, a misspelled case, two such arms |
| `checkExpr report 6` | 18 | an empty match, a nested value, eight of nine. The generator has the rest |
| `checkExpr report 7` | 19 | a name, `_`, a tuple |
| `checkExpr checkBinding 1` | 5 | one parameter and several |
| `checkExpr report 8` | 20 | in a test, and none inside a lambda |
| `bindings report 1`, `2` | 21, 22 | too few, too many, none, nested in each kind of pattern, with and without a suggestion |
| `checkBinding report 1` | 5 | raised by the calls above |

An instrumented copy of `Checker.swift` that prints the line of each report confirms by hand that each source reaches its place.

The matches cover these types: an enum without payloads of 1, 2, 7, 8, 9 and 20 cases, an enum with payloads, a recursive enum, Bool, Int, String, tuples of two and three, `Option` and `Result` in each other and in user enums. Exhaustively for small pattern sets, and at random for larger ones. Some sets are badly typed: an unknown case first and later, a wrong number of values, two tuple sizes, a literal next to a case, cases of two enums in one column, a case declared twice with different arities, a redeclared `Option`.

### 4. Break each check once

In a copy of the repository, as the design's "Checked" section will list: a block's names leak out, a lambda can assign an outer `var`, a case name is allowed as a variable, a match that misses one case passes, the wrong missing value is named, two diagnostics swap, one message, one place, one escape, the tie-break and the exit status. Each has to compile and make `bootstrap-check.sh` exit 1.

### 5. Documentation

`README.md`, `REFERENCE.md`, `CONTRIBUTING.md`, and the lexer's design where it lists the entry points. Run every command shown.

### 6. Review and PR

`sol-loop` on the diff from `origin/kite-parser`, then a PR with that base. Read both CI logs for the summary lines.
