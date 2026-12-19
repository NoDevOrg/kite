# The emitter in Kite: plan

Goal: the compiled `compiler/emitter.kite` prints the same C, the same errors and exits with the same status as `kite emit-program`, except for wrong usage and above the driver's limits, and the compiler that it completes reproduces its own C. The design is in [2026-12-19-kite-emitter-design.md](2026-12-19-kite-emitter-design.md).

## Architecture

`cat compiler/lexer.kite compiler/parser.kite compiler/checker.kite compiler/emitter.kite` is one program. `dump_program` parses and checks the source. `emit` writes the static data and calls `emit_functions`, the loop that holds all the state. `emit_expr`, `emit_tests`, `emit_binds`, `emit_lambda_names` and the rest are pure functions.

## Constraints

- No change to the language, the typed modes, the interpreter, the runtime or what `ProgramCompiler.swift` prints.
- `trials/` is read and never written. `examples/apps/`, `apps-check.sh` and its workflow belong to another change.
- The conventions in the lexer's design bind `emitter.kite`: cases start with `em_` and functions with `emit_`. `namecheck.py` gets `dump_program` as an entry point.
- The scripts run on macOS's bash 3.2 and on Linux with clang 17.
- Each CI job stays under 10 minutes. Every check runs on both hosts for every pull request and push to `main`, without path filters or conditions on steps.
- No seed, no CI job without Swift, no use of the Kite emitter by the `kite` command, no budgets in compiled programs. The test runner stays in Swift. Paths that aren't UTF-8 are out of scope.

## Review focus

The order in which names, strings, captures, loops and lambdas are numbered. The highest slot of a loop and of a function. What sits between two ops that share the register for the free slot. Caps that could be too small. Checks that can't fail.

## Changes from review

A different model, gpt-6.3-astra, reviewed the spec and plan against the source. This section wins over the tasks below. It confirmed that nothing in the output depends on hash order or on the host, that the list of errors is complete, and that the fixed point can fail.

Accepted:

- A type with a field declared twice makes the work grow exponentially, so a cap in proportion to the source would stop valid programs. The loop gets a constant cap, and the example is a construct.
- An empty `match`, a `for` with a pattern that can fail and the number -9223372036854775808 never reach the emitter. They move to the errors. The lowest number in a pattern is -9223372036854775807.
- The interpreter gets only sources that are valid UTF-8, and a larger item limit.
- The goal names the two exceptions, usage and limits. The driver's own usage is pinned. A flag without its number is one more source for the usage.
- The design lists the order in which numbers are given out. These get constructs of their own: a name declared twice as a cell and as a variable, a `for` over `_` whose body makes a cell, two parameters with one name, a call with labeled and unlabeled arguments, a lambda that captures through its parent, a loop after a wider expression, a lambda in an ignored field of a record, a call without arguments in the last slot.
- The design has seven collections, not six, and names `loop` and `indented` among the closures.

Kept, though the review calls it more than the goal needs: the interpreter group, the repeated runs, breaking each check and the examples. The task asks for each.

## Tasks

Each ends in a commit. Tests come with the code they test.

### 1. The emitter and the driver

Files: `compiler/emitter.kite`, `compiler/main.c`, `tools/namecheck.py`, `bootstrap-check.sh`.

The emitter with its own tests, the command, its usage errors, errors on stderr, and the four-part joined file.

### 2. The comparison

Files: `tools/emitcheck.py`, `tools/lexcheck.py` (flags for `kite test`), `tools/diagcheck.py` (the random edits as a list), `bootstrap-check.sh`.

The groups of the design. No change to the Swift emitter is planned, because its output doesn't vary. The group for repeated runs pins that.

The errors, with a pinned source each:

| Place | Sources |
|---|---|
| usage, `main.swift` | no file, an extra file, a flag of `kite test`, an unknown flag, a flag without its number. Status 2 from both, in `bootstrap-check.sh` |
| `readSource` | a missing file, a directory, a path with a quote and a backslash |
| the lexer | its three messages |
| the parser | a declaration, an expression, the end of the file, a number that doesn't fit in an expression and in a pattern |
| the checker | an empty `match`, a `for` with a pattern that can fail, two errors found in another order than their places, a clash with the prelude |
| all of the above | the pinned sources of the other three tools |

The constructs:

| Group | Sources |
|---|---|
| Expressions | int at both limits, string, bool, name, list, tuple, record in another order and with a field twice, field, tuple field, call, labeled call, member call, each of the 11 operators and `&&`, `\|\|`, `!`, unary `-`, `match` with one and several arms, `if` with and without `else`, `else if`, `if let` with and without `else`, index, lambda, block, empty block, `?` |
| Statements | `let` and `var` with a name, `_`, a tuple, a nested tuple, a name twice in one pattern, a name declared again, `x = v`, `x[i] = v`, `x[i][j] = v`, `x = x.m(...)` for each of the five methods, for another method, for another receiver and with a label, `for` with a name, `_` and a tuple, `while`, `break` and `continue` in each loop, in a `match`, and in the condition of a `while` inside another loop, `return` at the end, in a loop and in a lambda, an expression that isn't last |
| `expect` | `==`, each comparison, `&&`, `\|\|`, `!`, `(a == b)`, a bare value |
| Patterns | `_`, a name, a case without values, a case with and without its parentheses, nested cases, a number, the lowest number, a string, a bool, a tuple |
| Scopes | a `let`, a `var`, a parameter, a name of a `match` and a loop's name that a lambda reads, a lambda in a lambda, a name that a lambda reads before its block declares it, with and without the same name outside, a cell that a loop makes again, a name that hides another in an inner block |
| Names | each builtin as a call and as a value, `http`, a variable with a builtin's name, a case and a pattern with a builtin's name, C keywords and the runtime's own names as functions, parameters, fields and cases, `foo` beside `foo_value`, names that start with `_`, `update` as a function, a plain case, a case with a value and absent |
| Files | empty, only tests, only types, only enums, only functions |

### 3. Fixed point, examples and the split of CI

Files: `bootstrap-check.sh`, `check.sh`, `.github/workflows/ci.yml`.

The three stages, the examples built from the Kite emitter's C, `check.sh` with its argument, and two jobs for each host.

### 4. Break each check once

In a copy of the repository: one mangled name, the order of functions, the order of constants, one escape, the cleanup label of an early `return`, a captured `var` cell, one message, errors on stdout, the exit status, a difference that only the fixed point and the files can see, a varying Swift emitter, and a failure of each step that runs in the background. Each has to compile and make `bootstrap-check.sh` exit 1.

### 5. Documentation

`README.md`, `REFERENCE.md`, `CONTRIBUTING.md`, and the lexer's design where it lists the entry points. Run every command shown.

### 6. Review and PR

`sol-loop` on the diff from `origin/kite-checker`, then a PR with that base. Read the logs of all four CI jobs for the summary lines.
