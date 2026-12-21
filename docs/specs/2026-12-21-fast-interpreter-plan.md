# Plan: a faster `kite test`

The [design](2026-12-21-fast-interpreter-design.md) has the reasons and the measurements.

## Goal

`kite test` runs the loop of 3,000,000 rounds in at most 1,300 ms, and no CI job takes longer than about 5 minutes. Behaviour stays as the pins hold it.

## Global constraints

- No pin is recorded again. `emit-c`, `emit-header`, `emit-swift`, `emit-ts` and `emit-program` print what they print now.
- The names in `compiler/` keep their prefixes: `do_` and `val_` for cases, `run_` for functions, `Run` for types.
- `seed/compiler.c` comes only from `./seed/update.sh`.
- `runtime/` builds with GCC and Clang, with `-std=c11 -Wall -Wextra -Werror`, and for WebAssembly.
- Each commit passes the checks of its layer.

## Review focus

- Whether the entries that an operation carries give the same step, place and memory count in every case, also when a budget runs out between them.
- Whether a left operand can be read too early or too late.
- What `run_live` sees at each count.
- The fast paths in `kite.h` against the functions in `kite.c`.

## Changes from review

These win over the tasks below. The design has the list for the code.

- The benchmark files are `fixtures/bench/{loop,collections,text,app}.kite.txt`. No check tool sees them, so no count and no pin changes.
- The benchmark is committed after the interpreter, because its floor fails before.
- New sources go into a new group, `operations`, with the expected result written out. Groups with pins get no new sources.
- Step cases for every shortcut, one case with `--record` and a failed update, and a chain of 100,000 operators.
- `watchcheck.py` is checked with the faster build.

## Task 1: the benchmark and the floor

Files: `bench.sh`, `fixtures/bench/{loop,collections,text,core}.kite`, the count of `.kite` files in `bootstrap-check.sh` and `seed-check.sh`.

`fixtures/bench/` has files that git tracks, so the check tools would run them and look for pins that don't exist. New pins for new files are allowed: they come from the kite of `main`. If they make the checks much slower, the files get the ending `.kite.txt` and the script copies them.

Check: `./bench.sh build/kite` prints the table. `./bench.sh --floor` fails with the kite of `main`.

## Task 2: the runtime

Files: `runtime/kite.h`, `runtime/kite.c`.

The inline paths, the place of a field, one block for a small value, kept blocks, and a shorter way to a function call. `CONTRIBUTING.md` and the program backend's design say what goes into the header.

Check: `./program-check.sh`, `./seed-check.sh`, `./bootstrap-check.sh emitter interpreter interpreter-sanitized`, `./dist-check.sh`, `tools/randomcheck.py` with five more seeds. Each fast path broken once.

## Task 3: the interpreter

Files: `compiler/interpreter.kite`, `seed/compiler.c`, `tools/testcases.py`, `docs/specs/2026-12-19-kite-interpreter-design.md`.

1. `enum RunOp`, the operands, and `run_compile` with its list of work.
2. The loop over the operations with the entries for the budgets.
3. Methods, fields and operators by number.
4. Patterns that are resolved before the run.

Check: every `interpreter*`, `host*`, `record*` part of `bootstrap-check.sh`, the parts that run the compiler in the interpreter, `tools/testcheck.py` and `tools/randomcheck.py` with more seeds against the kite of `main`, each shortcut broken once.

## Task 4: CI

Files: `.github/workflows/ci.yml`, `bootstrap-check.sh` if a part has to be split, `CONTRIBUTING.md`, `README.md`.

Fewer and shorter jobs from the new times. The summary lines of each system have to be the same as on `main`, apart from times and sizes.

## Task 5: the documents

The "Checked" section and the emitter's case in the design, `README.md`, `CONTRIBUTING.md`.
