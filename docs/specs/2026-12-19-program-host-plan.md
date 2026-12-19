# App cores in compiled programs: plan

Goal: `kite emit-program` compiles all five examples, and the binaries report what `kite test` reports. The design is in [2026-12-19-program-host-design.md](2026-12-19-program-host-design.md).

## Constraints

- The output of the typed modes and the checks for them don't change.
- C11, libc and pthreads only. No warnings under `-Wall -Wextra -Werror`.
- The interpreter changes only in `abs`.
- `trials/` is read and never written.
- Every message added to the runtime has a fixture test that produces it.

## Review focus

The order of checks in each call, what a rollback leaves behind, reference counts of the state and action across a `longjmp`, and names.

## Changes from review

A different model, gpt-6.3-astra, reviewed the spec and plan against the source. This section wins over the tasks below.

Accepted:

- A failed update keeps what it already sent to its own app. The spec said the app keeps what it held before, which is wrong. `rollback.kite` has tests for a nested send, a nested check and a nested failure.
- Builtins receive the labels of a call, since `http.get` has to check them. They take the same `Call` that methods take.
- `update` and `on:` get their own references to the state, the action and the response. `respond` takes a reference to the `on:` value before it removes the effect.
- The trap target is set after `update` is looked up and after `on:` has run, and is restored when the update succeeds and when it fails.
- The limits file needs `--max-update-steps`, and its tests leave a failure unchecked so that they fail.
- The fixtures follow the reviewer's list of messages and of the order in which each call checks its arguments. It adds a case `update` with the wrong number of values, and NUL bytes in an action, a url and a failure's text.
- The break for rollback replaces the state with the action, because a failed update has no new state.

Declined:

- App handles that don't count. They are counted like other objects. Every app is emptied while the test's list still holds all of them, so apps that hold each other are freed and none is used after it is freed. `apps.kite` tests both under the leak check.
- Keeping `throws` in the emitter. No error is left for it to report, and the port to Kite has less to carry.

Tasks 2 and 3 became one commit, because the script's lists of files changed together.

## Tasks

### 1. `abs` in the interpreter

Files: `Sources/kite/Interpreter.swift`, `fixtures/failures.kite`, `fixtures/programs.kite`.

`abs` traps on the smallest Int with the runtime's message. Check: the new test crashes `kite test` before the change, and `program-check.sh` passes after it.

### 2. The host

Files: `runtime/kite.h`, `runtime/kite.c`, `Sources/kite/ProgramCompiler.swift`, `fixtures/apps.kite`, `fixtures/rollback.kite`, `fixtures/app-failures.kite`, `fixtures/failures.kite`, `fixtures/limits.kite`, `program-check.sh`.

Runtime:

- Kinds `K_MODULE`, `K_EFFECT`, `K_NEXT` and `K_APP`. `KApp` holds the state, the pending effects as a list, `asserted` and the failures.
- Builtins `k_start`, `k_http_get` and `k_http_post`. A module field lookup returns the last two.
- `equal`, `render` and `free_object` handle the new kinds. `compare` and `pretty` need nothing.
- `then` in `call_method`, before the switch on the receiver's kind.
- `trap` jumps to `trap_target`. `run_test` and `send` each set it to a buffer of their own, and `send` restores the old target, the depth and the empty outcome.
- `send`, `expect_effect`, `respond` and `expect_failure` as the design describes them.
- `check_apps` runs inside the test's `setjmp`, after the body's value is dropped. `KTest` gains the test's line and column for it. The apps are cleared after every test, also one that failed.

Emitter:

- `start` joins the builtins, and `http` becomes `k_http()`.
- `.then` compiles as an ordinary member, and the `unsupported` error goes away. Nothing in the emitter can fail any more, so `throws` goes away with it.
- `k_app_update` returns the global `update` or an empty value.

Check: `program-check.sh` compares the reports of each fixture.

### 3. Examples and sanitizers

File: `program-check.sh`.

All five examples and the two trial cores, the pinned difference in `language.kite`, the sanitizer runs, and the refusal cases that remain. `apps.kite`, `todos.kite` and the trial cores without rollbacks run with leak detection.

### 4. Random programs

Files: `tools/randomcheck.py`, `program-check.sh`.

The script writes a Kite file with random functions, a random app core and tests for both. It runs the file through the interpreter and through a sanitized binary, and exits 1 if the JSON differs. Functions use Ints, Bools, Strings, lists, tuples, Options, nested loops, lambdas, shadowing, early exits, `?` and in-place updates. Core tests send random actions, check effects, some of them wrong, respond, and check failures. It avoids what the two are known to disagree on: budgets and non-ASCII text.

Check: the fixed seed passes. With one runtime operation broken in a copy of the repository, it reports the difference. By hand, run many seeds.

### 5. Break each check once

In a copy of the repository: matching ignores the body, rollback keeps the new state, `respond` answers the newest effect, no check for unhandled effects at the end, and one changed host message. Record each in the spec under "Checked".

### 6. Documentation

`README.md`, `REFERENCE.md` and `CONTRIBUTING.md` where they say what `emit-program` refuses or covers, and the first design's list of differences. Run every command shown.

### 7. Review and PR

`sol-loop` on the diff from `origin/program-backend`, then a PR with that base. Read both CI logs for the summary lines.
