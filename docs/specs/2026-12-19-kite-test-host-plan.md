# App cores, `--record` and `watch` in Kite: plan

Goal: `kite test` and `kite watch` from the seed accept everything that the Swift ones accept and print and write the same. The design is in [2026-12-19-kite-test-host-design.md](2026-12-19-kite-test-host-design.md).

## Architecture

`run_test` in `compiler/interpreter.kite` gets the apps, a stack of running updates and the recorded edits. `dump_tests` returns the report and the edits as one String. `compiler/main.c` takes them apart, writes the file and watches it. `Interpreter.swift` and `main.swift` change only for the two bugs.

## Constraints

- `seed/compiler.c` is regenerated in every commit that changes `compiler/`.
- `trials/` is read only, and `--record` and `watch` run on copies in a temporary folder.
- Every CI job stays under 7 minutes. No path filters, no conditions on steps.
- `seed-check.sh` stays POSIX `sh`. The other scripts run on bash 3.2.
- The driver uses POSIX calls only.

## Review focus

Which budget a step is blamed on and what the count is afterwards. What a rollback cuts back and what it leaves. Offsets of edits. What is on disk when a write fails.

## Accounting on the update path

| Swift | Here |
|---|---|
| `send` finds `update` before its budget starts. Without one it fails outside the `do`, so the caller fails | the same, before the frame is pushed |
| `withBudget` starts at the current `steps`, and `call` with two arguments follows | the frame has `steps`. Mode 3 makes the call |
| `call` of a closure: labels, count, depth, then one step for the body | mode 3 as it is |
| `defer` in `withBudget`: the deadline is the least of the rest, on success and on failure | `deadline` from the frame, in phase 2^31 + 2 and in the rollback |
| `tick`: the first budget from the outside that is over | `run_step_error`: the test, then `updates` in order |
| `checkMemory`: the innermost budget | mode 7: the last of `updates`, or the test |
| `respond`: the queue and `asserted` change, then `on:` is called, then `send` | phase 2^31 + 3 with the app below it on `vals` |
| `then`, `send`, `expectEffect`, `respond` and `expectFailure` call neither `allocated` nor `checkSize` | `unsampled` and `last` stay |

## Changes from review

`gpt-6.3-astra` reviewed the design and this plan before any code. These win over the text below. The design has them already.

1. **Accepted: compiled reports aren't the reference for two files.** `seed-check.sh` pins the interpreted reports of `language.kite` and `app-limits.kite`, and compares the rest.
2. **Accepted: dropping the second edit doesn't make a second `--record` quiet.** `expect i == 1` over 1 and 2 would change back and forth. The first run of an `expect` decides now, also when it was equal, and another value fails the test.
3. **Accepted: what overlaps.** Only an `expect` inside the right side of another one can, once each is settled by its first run. A point strictly inside a replacement overlaps it. The later edit isn't made, and its `expect` fails as usual.
4. **Accepted: an update that sends to its own app keeps the inner result.** Task 3 pins the reviewer's example.
5. **Accepted: one place for recovery.** Every failure ends its round, and the next round handles mode -1. The three ways in which mode 5 loses a value each get a test with a lambda that escaped.
6. **Accepted: `SIGXFSZ`, short writes, `EINTR`, ownership.** A link whose target is in another folder is tested.
7. **Accepted: the callers of `dump_tests`.** Its own tests, `testcheck.py interpreter` and the driver change together. The source stays in memory until the edits are in.
8. **Accepted: `watch` followed no link.** Both builds do now. The script covers a file that goes away and comes back, a save during a run, and flags.
9. **Accepted: coverage exempted the messages of app cores.** The exemption goes, and each method and each `http` function has its own source.

Nothing was declined. The reviewer found no task to drop.

## Tasks

Each ends in a commit. Tests come with the code they test.

### 1. Two fixes in the Swift build

Files: `Interpreter.swift`, `main.swift`, `expect-check.sh`.

One commit for `--record` on an `expect` that runs twice, pinned in `expect-check.sh`: in a loop, in a function called twice with a longer and a shorter value, at the end of a file, in a block inside the right side of another. One commit for `watch`, pinned with the watch script of task 5, which first runs on the Swift build alone.

### 2. Effects, `start`, `send`, `state`, `expect_effect`, `respond`, the end of the test

Files: `compiler/interpreter.kite`, `compiler/main.c`, `tools/testcheck.py`, `tools/testcases.py`, the seed.

Values, keys, equality, printing, `then`, the builtins, the four methods, the queues, `run_app_errors` for the end of a test, the memory walk. The refusal of app cores and its walk go. Owns every row of the messages but the ones of task 3. `effects.kite` and `todos.kite` pass.

### 3. Rollback, `expect_failure`, the budget of an update

Files: the same.

The frame, the rollback, the value that goes back into its variable, the deadline, `--max-update-steps`, the memory message. Owns the rows for `update(A) ...` and `expect_failure`. `language.kite` and the fixtures `apps`, `app-failures`, `rollback` and `app-limits` pass. The refusal of `--max-update-steps` goes.

### 4. `--record`

Files: the same.

Edits, the width of a line, the result's format, the splice, the write. Owns the driver's error for writing and the trap under `--record`. The refusal goes.

### 5. `watch`

Files: `compiler/main.c`, `tools/watchcheck.py`.

The loop in the driver, its usage, and the script for both builds.

### 6. The comparison

Files: `tools/testcheck.py`, `tools/testcases.py`, `bootstrap-check.sh`, `.github/workflows/ci.yml`.

Groups `rollback`, `updates` for steps, `record`, `writes`, `apps` for random cores, `watch`. `coverage` reads `Runner.swift`. The groups `files` and `fixtures` run whole files. Sanitized runs of each.

### 7. Seed, speed, docs

Files: `seed-check.sh`, `README.md`, `REFERENCE.md`, `CONTRIBUTING.md`, the interpreter design, where it says that app cores are refused.

`seed-check.sh` runs `kite test` on all 24 programs, records and watches. Times of both builds on the examples, the app fixtures and the two trial cores. Profile if app cores are slower than 4 times Swift's time. `install.sh` stays as it is.

### 8. Break each check once

In a copy of the repository, each compiles and makes its script exit with 1: effect matching without the body, `on:` left out on one side, the order of `respond`, a rollback that keeps the new state, one that keeps the effects, an update's steps counted for the test only, one check at the end of a test, one message, the indentation of a recorded value, an offset off by one, the count of snapshots, a plain run that writes, a `watch` that records, a stale seed.

### 9. Review and PR
