# The interpreter in Kite: plan

Goal: `kite test` from the seed prints the same reports and exits with the same status as the Swift one, with the differences that the design lists and no others, for every file without an app core. The design is in [2026-12-19-kite-interpreter-design.md](2026-12-19-kite-interpreter-design.md).

## Architecture

`compiler/interpreter.kite` continues `emitter.kite`. `dump_tests` parses and checks the source, refuses app cores, and calls `run`, the loop that owns all the state. Printing, comparing, sorting, the methods that call no guest code, the search for shared variables and the reports are pure functions around it. `compiler/main.c` parses the flags, passes them as Strings and adds the time.

## Constraints

- No change to the language, to what the emitters print, to the typed modes or to `Sources/kite`.
- The runtime stays as it is, unless a host limit needs an API. None is planned.
- `trials/` is read and never written. `examples/apps/`, `apps-check.sh` and its workflow belong to another change.
- The conventions in the lexer's design bind the new part.
- Each CI job stays under 7 minutes. Every check runs on both hosts for every pull request and push to `main`, without path filters or conditions on steps.
- Scripts that run without Swift stay POSIX `sh`. The others run on bash 3.2.

## Accounting

Each call of `tick`, `allocated`, `checkSize`, `checkGrowth` and `checkMemory` in `Interpreter.swift`, and what the loop does there. `last` is Swift's `lastLoc`.

| Swift | Here |
|---|---|
| `eval` calls `tick` first, for each expression | the same, before the expression is looked at. Handling a callee or an operand directly counts it first, after `last` has moved for a call |
| `assert` evaluates `.binary(op, " left", " right")` | three steps, then the operator |
| `assign` with an in-place method | no steps for the call, the field and the name. Each argument counts |
| `tick` calls `checkMemory` every 4,096 steps | a comparison of `built` with the mark before or after each operation that builds something |
| `ex_list` calls `allocated(count, lastLoc)` when it has more than 64 items | the same |
| `range`: `checkSize`, then `allocated` | the same |
| `+` on Strings: `checkSize` of the bytes, then `allocated` of an eighth | the same |
| `+` on Lists: `checkSize`, then `allocated` | the same |
| `checkGrowth` for `append`, and for `set` and `add` with a new key: the limit, then `allocated(1)` | the same, in place and not |
| `append`, `set`, `drop_last` on a List, not in place: `allocated(count)` before the arguments are checked | the same |
| `map`, `filter`, `sort_by`: `allocated(count)` after the argument check, before any call | the same |
| `enumerated`, `reverse`, `sort`, `decode_utf8`, `chars` (its bytes): `allocated` after the argument check | the same |
| `bytes`: `checkSize`, then `allocated` | the same |
| `join`: `checkSize` after the items are checked. `decode_utf8`: `checkSize` of the text at the end | the same |
| `allocated` sets `lastLoc` when the sum reaches 65,536, and starts again from 0 | the same |
| `checkSize` sets `lastLoc` from 16,384 items up to the limit | the same |

## Review focus

Steps and places when a budget ends in the middle of something. Which lambdas see which variables. Second references that turn an update into a copy. Anything in a guest program that could trap the interpreter itself.

## Changes from review

`gpt-6.3-astra` reviewed the design and this plan before any code. These win over the text below. The design has them already.

1. **Accepted: the memory walk was exponential on shared values.** `x = [x, x]` fifty times passes in Swift with 16 MB. Every value has a number now, and the walk visits each once.
2. **Accepted: dead cells copy lists and hold memory.** A captured `var` that nothing assigns is copied and needs no cell. The rest is a known weakness in the design, and a cell's value counts again when its scope ends.
3. **Accepted: Dicts can't use the host's `==`.** `1.then()` prints like `1`. The interpreter compares printed keys and values by itself.
4. **Declined: usage on stdout.** The driver already prints its own usage on stderr for its other commands, and its text can't be Swift's, because it has other commands.
5. **Accepted: `expect S needs a Bool` can't be reached.** It is on that list now. Sources map to lines in `Interpreter.swift`, not to messages.
6. **Accepted: the order of evaluation** for `x = x.append(v)`, `x[i] = v`, record literals and labels. Tasks 2 to 4 pin it.
7. **Accepted: check memory before a large build.** Each operation knows its cost first. The diff keeps one bit for each pair of lines, where Swift keeps an Int.
8. **Accepted: CI and the seed had no owner.** Task 5 has the jobs, and each commit that changes `compiler/` has the seed.
9. **Accepted in part: less to check.** The three-way comparison leaves out budgets. The emitter's groups aren't repeated.

Who owns what, where a task below says "the remaining rows": `min`, `max` and `abs` are in task 2, `range` in 3, `dict` and `set` in 4, the app core refusal in 4, and the refused flags in 2.

Found while checking: Swift crashes on `--max-steps 9223372036854775807`, because it adds to it. That gets its own commit and a test.

## Tasks

Each ends in a commit. Tests come with the code they test.

### 1. Split the CI jobs (done)

`bootstrap-check.sh` and `check.sh` take parts. `.github/workflows/ci.yml` has the jobs of decision 9, without the interpreter's.

### 2. Ints, Strings, functions, the runner and the reports

Files: `compiler/interpreter.kite`, `compiler/main.c`, `seed/join.sh`, `tools/namecheck.py`, `tools/testcheck.py`, `bootstrap-check.sh`.

The loop with steps, `if`, `while`, `let`, `var`, assignment, calls, operators, `expect` in all its forms, both reports, the diff, the groups, the flags and the driver's errors. Owns the driver's table of errors, and from the first table the rows for steps, `while`, `expect`, `!`, `if`, operators and calls.

### 3. Lists, tuples, `for` and lambdas

The list methods, the sort, `range`, patterns, indexes, assignment to an index, cells and late declarations, the item and recursion limits. Owns the rows for those.

### 4. Records, cases, Dicts, Sets, Strings and memory

`match`, `?`, `if let`, `with`, `or`, `or_err`, `then`, the String and Dict methods, the memory count and its walk, the refusal of app cores. Owns the remaining rows. `algorithms.kite` and `algocheck.py` run through it.

### 5. The comparison

Files: `tools/testcheck.py`, `tools/randomcheck.py`, `bootstrap-check.sh`, `.github/workflows/ci.yml`.

The groups of the design, with pinned counts, plain and with sanitizers, and a job for them on both hosts. This task owns the list of messages that can't be reached.

### 6. Speed

Time `examples/algorithms.kite`, 1,959 tests of `algocheck.py`, the fixtures and the compiler's own tests in both builds. Profile first. Fix what is cheap, and write down what is left.

### 7. Seed and docs

Files: `seed/compiler.c`, `seed-check.sh`, `README.md`, `REFERENCE.md`, `CONTRIBUTING.md`.

`seed-check.sh` runs `kite test`. The seed is regenerated in every commit that changes `compiler/`, because the emitter's job compares it. `REFERENCE.md` says how Strings behave in both builds. Every command shown runs.

### 8. Break each check once

In a copy of the repository: an operator's result, a builtin, a message, a place, a lambda that copies a `var`, a step counted twice, the item limit off by one, the recursion limit, an `append` that copies, the order of a Dict, the groups past `--max-failures`, a JSON field, the exit status, a stale seed. Each has to compile and make its script exit 1.

### 9. Review and PR
