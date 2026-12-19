# Whole-program C backend: plan

Goal: `kite emit-program` compiles `examples/algorithms.kite` to C, and the binary's reports match `kite test`. The design is in [2026-12-19-program-backend-design.md](2026-12-19-program-backend-design.md).

## Constraints

- The typed modes keep their output. `compiler-check.sh`, `binding-check.sh`, `arithmetic-check.sh`, `fold-check.sh` and `rules-check.sh` keep passing.
- C11 and libc only. No warnings under `-Wall -Wextra -Werror`.
- The interpreter and the language don't change.
- Emitter output depends only on the source and the path given.
- Each slice runs against the interpreter before the next one starts.

## Review focus

Reference counts across `goto` and nested expressions, cells and late shadowing, evaluation order, and the text of every message.

## Changes from review

A different model, gpt-6.2-sol, reviewed the spec and plan against the source. This section wins over the tasks below.

Accepted:

- Slice 1 also owns `min`, `max`, `abs` and its overflow trap, String `+` and its item limit, the general `has no field` message, and refusing flags the binary doesn't have.
- Slice 2 also owns general method dispatch and its arity messages, list `count`, the limits on `range`, list `+`, `append` and `join`, and cell ownership.
- Slice 3 also owns the Dict indexing message, `to_string`, constructor arity, record field messages and the limits on dicts and sets. It includes programs that use `start` or `http` as their own names.
- The failing fixture needs one test per message, and one per path where the same method is reached in two ways.
- The passing fixture needs tests for evaluation order, `?` leaving an expression half evaluated, `break` in a `while` condition, rebinding, nested lambdas that outlive their block, and closures saved across iterations.
- Two unknown labels in `with` are a known difference, because the interpreter's answer changes between runs.
- The JSON comparison keeps the `file` line, since both programs can be given the same path.

Declined:

- A stack check sized to each frame. The 16 MB reserve covers a function with a million slots.
- Leaving the sort's comparison order out. It decides which pair `can't sort` names, and the port is the runtime's only sort.

## Tasks

### 1. Slice 1: scalars, functions, loops, reports

Files: `Sources/kite/ProgramCompiler.swift`, `Sources/kite/main.swift`, `runtime/kite.h`, `runtime/kite.c`, `program-check.sh`, `check.sh`, `fixtures/failures.kite`, `fixtures/programs.kite`.

Int, Bool, String, functions, recursion limit and large stack, `if`, `let`, `var`, assignment, `while`, `break`, `continue`, `return`, `expect` in all its forms, the runner, both reports and the flags. Constructs from later slices fail with a location.

Check: `program-check.sh` compares both reports on both fixtures, with `--quiet` and `--max-failures`.

### 2. Slice 2: lists, tuples, lambdas

`for`, `range`, indexing, index assignment, tuple fields and patterns, lambdas with cells, functions as values, list methods, the Swift sort order, the item limit. Each trap in these groups gets a failing test.

Check: `program-check.sh`, with the new fixture tests.

### 3. Slice 3: records, enums, match, dicts, sets

Records and `with`, enum cases and constructors, `match`, `if let`, `?`, Option and Result methods, dicts, sets, String methods. Rejection of `start`, `http` and `.then`. Each remaining row of the spec's trap table gets a failing test.

Check: `program-check.sh` adds `examples/algorithms.kite`, `examples/rules.kite` and the rejection cases.

### 4. Differential and sanitizer runs

`tools/algocheck.py` reads `ALGO_RUNNER=compiled` and then emits, compiles and runs the generated file. `program-check.sh` runs it both ways and adds the sanitizer build. By hand, run 50 cases with two seeds.

### 5. Break each check once

Change a trap message, an arithmetic result, one solution in `algorithms.kite` and the comparison itself. See each one fail, restore it, and record the output in the spec under "Checked".

### 6. Documentation

`README.md` gets the Status entry and a usage section. `REFERENCE.md` gets the command, the missing budgets and the String differences. Run every command shown.

### 7. Review and PR

Review the diff with a different model, open the PR, and read both CI logs for the output of `program-check.sh`.
