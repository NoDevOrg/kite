# App cores, `--record` and `watch` in Kite

> Since [the deletion of Swift](2026-12-20-delete-swift-design.md), the Swift sources this design names are gone, and the checks compare with pins in `fixtures/pins/` instead.

## Why

The aim is a Kite that builds and runs without Swift. The `kite` that a C compiler builds from [the seed](2026-12-19-kite-seed-design.md) has a test runner written in Kite, but that runner refuses files with an app core, `--record` and `--max-update-steps`, and `kite watch` isn't there at all. Those are the parts that people and agents use most on an app. After this change only `emit-c`, `emit-header`, `emit-swift` and `emit-ts` need the Swift build.

## What exists

- `Interpreter.swift` has the test host: `send`, `expectEffect`, `respond`, `expectFailure`, `httpEffect` and `withBudget`. `Runner.swift` has the checks at the end of a test and `apply`, which edits the source. `main.swift` writes the file and has `watch`.
- `compiler/interpreter.kite` runs a test in one loop, `run_test`. A failure in the program is a message in a variable, and calls in the program use no host calls. The [interpreter design](2026-12-19-kite-interpreter-design.md) still holds for everything this page doesn't mention.
- `runtime/kite.c` has the host for compiled programs. The [host design](2026-12-19-program-host-design.md) lists its rules, which fixtures pin.

## Decisions

1. **No language change, no change to what the emitters print, no Swift source deleted. Swift's `kite test` is the reference (coordinator).**
2. **The typed emit commands stay in Swift (coordinator).**
3. **The interpreter stays a pure function. The driver writes files, polls them and reads the clock (coordinator).**
4. **An update is a frame, not a call of the host (my call).** See "Updates".
5. **`dump_tests` returns the report and the edits, not the edited source (my call).** A source can hold bytes that aren't UTF-8, in a comment for example. `decode_utf8()` would change them. The driver copies the bytes around each edit as they are.
6. **The first time that an `expect` runs under `--record` decides its value (my call, a change to both builds).** See "Bugs in the Swift build".
7. **`watch` looks at the file's time before it reads the file, and follows a symbolic link (my call, a change to both builds).** See the same section.
8. **`--record` in the driver replaces the file by renaming (coordinator for the rule, my call for the details).** See "Writing the file".

## Values

Four kinds join `enum RunValue`:

- `val_app(index)`. Two are equal if the index is. It prints `<app>`, and its one field is `state`.
- `val_effect(kind, arguments, on, number)`. Equal if the kind and arguments are, and `on:` is equal or missing on either side.
- `val_module`, which is `http`.
- `val_next(state, effects, number)` had no effects before.

`start`, `http.get` and `http.post` are builtins. `http.get` without a call prints `<http.get>` and equals nothing.

As a Dict key, a value is its printed form. `run_key` leaves the closing quote off the text of a String, so a String can't have the key of another value. `"a".then(effect)` now prints text that starts with a quote too, so its key gets a word in front that no printed value starts with.

## The state of the apps

`run_test` holds four lists with an entry for each app: `states`, `queues`, `asserted` and `failures`. They are separate because a list inside a record is copied when it changes. A queue is taken out of its list before it changes and put back after.

## Updates

`send` finds the global `update`, writes down the sizes of the loop's lists, and puts the function, the state and the action where a call takes its operands. Then the loop goes on as for any call. Two new phases of an `ex_call` node say what to do with the value that comes back: 2^31 + 2 ends an update, and 2^31 + 3 is the action that `respond` got from `on:`, which goes to `send`.

`updates` has an entry for each update that is running: its app, its action, where its steps started, the deadline around it, and the sizes of `nodes`, `vals`, `slots`, `calls`, `loops` and `counts` with the function and the base of the caller.

**A failure** ends the loop's round with a message in `wrong`. If an update is running, and it isn't the test's own step budget that ran out, the loop cuts its lists back to the sizes of the innermost update, adds the message to that app's failures, and goes on with `()` as the value of the `send` or `respond`. Nothing jumps, so nothing leaks.

### What a failed update leaves behind

| | Swift | Here |
|---|---|---|
| `app.state` | not touched, because only a result replaces it | the same |
| `app.pending` | not touched by the result. What the update itself sent, checked or answered stays | the same |
| `app.asserted` | the same: `expect_effect` and `respond` inside the update stay done | the same |
| `app.failures` | one more at the end. `expect_failure` inside the update stays done | the same |
| other apps, and apps that the update started | everything stays. The end of the test checks the new ones | the same |
| `steps` | every step counts, for the test and for an update around this one | the same |
| `budgets`, `stepDeadline` | the update's budget goes, and the deadline is the least of the rest | the deadline that the update wrote down |
| `lastLoc`, `unsampledItems` | stay where the update left them | the same |
| `depth` | back to what it was | the length of `calls` |
| `edits` | an `expect` that the update recorded stays recorded | the same |
| variables that a lambda still holds | a method or an assignment that fails leaves the variable as it was | the value goes back into its cell before the rollback |

The last row is new here. An update can hand another app a lambda that reads one of its variables, and then fail on `xs = xs.append()`. The loop moves a value out of its variable to change it in place, and until now it didn't put it back on a failure, because the test was over.

### Steps

Swift counts steps once, in one number, and each budget knows where it started. A step fails when the number passes the start plus the limit of any budget. Swift looks through the budgets from the outside in and blames the first one that is over. That gives four rules:

1. The test's own budget ends the test, also inside an update.
2. If the budget of an outer update runs out while an inner one runs, the message names the outer one, and the inner one is rolled back with it: `update(inner) failed and was rolled back: update(outer) ran out of steps: ...`. The outer update goes on and fails at its next step.
3. If it has no next step, it succeeds. `fn update(s, a) { app.send(x) }` can end that way.
4. An `expect a < b` takes three steps after its sides are done, and can fail at any of them. The number of steps then stays at the one that failed, because the test goes on.

`--max-update-steps` is 1,000,000 if it isn't given.

### Memory

Swift blames the innermost budget, so an update that needs too much memory fails and is rolled back. The count here has one limit for everything the test can reach, and blames the innermost update. The apps' states, queued effects, recorded failures and the actions of running updates count. Each app also counts for six items, because it stays until the test ends. The point where the budget ends stays an allowed difference.

## Messages

| Message | Where | Place |
|---|---|---|
| `start takes one argument, the initial state` | `start` | the call |
| `http has no 'N'; it has get and post` | `http.N` | the field |
| `http.get takes (url, on: action); on: is optional` | a wrong count, a label other than `on:`, a url that isn't a String | the call |
| `http.post takes (url, body, on: action); on: is optional` | the same | the call |
| `M takes one argument` | `send`, `expect_effect`, `respond`, `expect_failure` | the call |
| `<app> has no field 'N'`, `<app> has no method 'M'` | anything else on an app | the field or call |
| `app.send needs a top-level fn update(state, action)` | `send`, `respond`. Not rolled back | the call |
| `update(A) failed and was rolled back: M` | the app's failures | where `M` happened |
| `update(A) ran out of steps: it took more than N (--max-update-steps)` | any step | the last call, assignment or `expect` |
| `update(A) needed more than N MB of memory (--max-memory)` | any build | as for a test |
| `expect S gives different values, and --record can write only one`, and both values | an `expect` under `--record` that runs again | the `expect` |
| `expect_failure takes part of the failure's message, as a String` | `expect_failure` | the call |
| `expected a failed update mentioning T, but every update succeeded` | `expect_failure` | the call |
| `the next failed update doesn't mention T`, then `+ actual   M` | `expect_failure` | the call |
| `expect_effect takes an effect, like http.get("/todos")` | `expect_effect` | the call |
| `expected E but no unchecked effects are pending` | `expect_effect` | the call |
| `the next effect doesn't match`, then both | `expect_effect` | the call |
| `nothing to respond to; check an effect with app.expect_effect first` | `respond` | the call |
| `then takes effects like http.get(url, on: action), not V` | `then` | the call |
| `the test ended with effects nobody handled:` and the list | the end of the test | the test |
| `the test ended with failed updates nobody checked:` and the list | the end of the test | the test |

`update` with a wrong number of parameters, as a case with one value or as a plain case gives the messages of an ordinary call, rolled back, at the place of the `send`.

## `--record`

`check` in `Interpreter.swift` compares, and under `--record` writes an edit instead of failing. A missing value is an insertion at `insertAt`. A wrong one replaces `replace`, which runs from the end of the left side to the end of the right one. The text is ` == ` and `pretty` of the value with the line's indentation. The first line starts at the column `indent + "expect " + source + " == "`, and 80 is the width. An assertion such as `expect a < b` never records.

Edits are made in the order in which tests run, and applied from the last in the file to the first. They are kept when the test, or the update around them, fails later. All offsets are in bytes of the source.

`pretty` counts characters. A carriage return followed by a newline is one character in Swift and two code points here, so the width counts such a pair as one. Any other text of several code points to a character can wrap at another place, which is the allowed difference about Strings.

`dump_tests` takes `record` as one more argument. Under it, the result, also one with diagnostics, starts with the size of the report in bytes and a newline. After the report come the edits in the order of the source, each as `FROM TO SIZE`, a newline and SIZE bytes of text. The numbers are ASCII digits.

### Writing the file

The driver writes only under `--record` and only when there is an edit.

1. It puts the new source together in memory from the bytes that it read and tested.
2. It finds the real file behind the path with `realpath`, so a symbolic link stays a link. It has to be a regular file that this user can write. Renaming would replace a read-only file without asking.
3. It makes a temporary file in the same folder with `mkstemp`, writes, gives it the owner and the mode of the original, calls `fsync`, closes it and renames it over the original.
4. It ignores `SIGXFSZ`, which would end it at a limit on the size of files, and goes on after a short write or `EINTR`. If a step fails, it removes the temporary file, prints `PATH: can't write the snapshots: REASON` on stdout, where Swift prints its error, and exits with 1. No report follows, as in Swift. The original is as it was.

Anyone who reads the file sees the old or the new source, and never half of one. If the process is killed, a file named `.kite-XXXXXX` can stay behind.

Not guaranteed: a change that someone else makes to the file while the tests run is overwritten, as in the Swift build, and hard links to the file keep the old source. The new file keeps its owner and group where the system lets this user set them, which often only root can, and loses access lists. A `--record` whose tests fail still writes, as in Swift. After a trap in the interpreter itself it writes nothing. The Swift build writes over the file in place, so it can leave half a file. It also works in a folder that it can't write, where this build fails.

## `watch`

`kite watch FILE` prints `--- FILE`, the report of a plain run, and waits until the file's modification time changes. It looks every 100 ms. A file that isn't there has no time. So one that is missing at the start prints nothing until it appears, and one that goes away prints `can't read FILE` once. Like Swift's, it takes the flags of `test` and ignores them. It never ends by itself.

**It never writes.** The Swift code has a comment about its own snapshot write, from a time when a plain run wrote new snapshots. Both builds run `watch` without `--record`, so there is no such write. An `expect` without a value is reported as a failure, the file stays as it is, and no second run follows.

Two writes within one tick of the file system's clock, with a read between them, look like one. Linux's clock for this ticks every few milliseconds. An editor that saves in two steps gets two reports, the first perhaps with an error.

## Bugs in the Swift build

Each gets a commit of its own with the change in Swift and a test.

1. **`--record` destroys a source in which an `expect` runs twice.** Every run adds an edit for the same place. `expect i` in a loop over 1, 2, 3 becomes `expect i == 3 == 2 == 1`. A wrong value in a function that is called twice leaves the rest of a longer text behind: `expect s == "b"ng enough"`, which no longer parses. With a shorter text near the end of the file, the process crashes. The same happens when an `expect` sits in a block inside the right side of another one. The rule now has two parts. The first time an `expect` runs under `--record`, it settles what the file will say, also when the value there was right. If it later gives a value that prints differently, the test fails with `expect S gives different values, and --record can write only one`, and both values. So a second `--record` writes nothing more. And a replacement that would cover an edit already made, or an edit that is inside an earlier replacement, isn't made. That `expect` fails as it would without `--record`, and the next run can record it. Edits that only touch are fine.
2. **`watch` misses a change that is made while the tests run.** It took the time of the file after the run. Now it takes the time before it reads the file. It also looked at a symbolic link and not at the file behind it, so it never saw a change there. Now it does.

## Differences from the Swift interpreter

The list in the [interpreter design](2026-12-19-kite-interpreter-design.md) stays as it is. One entry reaches further now: `app.expect_failure` looks for its text byte by byte, and the Swift build by characters, so a composed `é` in the message is found there by a decomposed one. An empty text is in no message, in both.

## Errors of the driver

| What | Output | Status |
|---|---|---|
| wrong usage of `test` or `watch` | the usage on stderr | 2 |
| the file can't be written | `PATH: can't write the snapshots: REASON` on stdout | 1 |
| an `emit-` command of the typed compiler | it needs the Swift build, on stderr | 2 |
| the interpreter itself traps under `--record` | the trap on stderr, and nothing is written | 3 |

The sentences about app cores, `--record`, `--max-update-steps` and `watch` go away.

## Known traps

- `mode = 5` takes a value out of its variable. A failure has to put it back.
- `pending`, the size that waits for a memory count, has to be cleared when the count fails an update.
- A step fails at an exact number, and later counts depend on it.
- `last` and `unsampled` are never restored.
- `respond` takes the effect off the queue before it calls `on:`, and calls it under the budget that is around the `respond`, not under the update's.
- Global names: `start` and `http` win over enum cases with those names.
- A check that runs as root can write into a read-only folder.

## Checks

- **Files.** Every tracked `.kite` file and the joined compiler, whole, with the old sets of flags and new ones with `--max-update-steps`.
- **Errors.** A pinned source for each message above, and `coverage` reads `Runner.swift` too.
- **Rollback.** Pinned sources for each kind of trap inside `update`, and for each row of the table of what stays.
- **Steps.** Sources with the number of steps of an update and of the test, found with Swift. They pass with that number and fail with one less.
- **Record.** Both builds run on copies. The file, the report and the status have to be the same. A second run writes nothing, unless an `expect` sits inside another. The file is also compared with pinned bytes.
- **Writing.** A plain run leaves bytes and modification time alone. A read-only file, a read-only folder and a full disk, which a limit on the size of files stands in for, leave the original, print the error, exit with 1 and leave no temporary file. The mode and a symbolic link survive.
- **Watch.** A script waits for output, not for a time, in both builds.
- **Random programs.** App cores of `randomcheck.py` in both interpreters and compiled.
- **Sanitizers.** The app fixtures, rollbacks and recording, with leak detection on Linux.
- **The seed.** `seed-check.sh` compares `kite test` with every compiled program. Two differ, because compiled programs have no step budget: `language.kite` passes whole, and the update in `app-limits.kite` runs out of steps. Their reports are pinned. It also records a file to pinned bytes, and watches one.

## Checked

On Linux arm64 with 20 cores. "CI" below has the jobs.

**Speed.** The median time that `kite test` reports, of 41 runs or of 5 for the three longest, one at a time. The seed's build is `./build.sh` with GCC 13.

| File | Swift | From the seed | |
|---|---|---|---|
| `examples/effects.kite` | 1.1 ms | 1.5 ms | 1.3x |
| `examples/todos.kite` | 0.7 ms | 1.4 ms | 2.2x |
| `examples/language.kite` | 92 ms | 366 ms | 4.0x |
| `fixtures/apps.kite` | 2.1 ms | 4.1 ms | 1.9x |
| `fixtures/rollback.kite` | 2.3 ms | 3.7 ms | 1.6x |
| `fixtures/app-failures.kite` | 2.4 ms | 8.9 ms | 3.7x |
| `fixtures/app-limits.kite` | 1,242 ms | 925 ms | 0.7x |
| the trial core `cart.kite` | 2.4 ms | 7.5 ms | 3.2x |
| the trial core `search.kite` | 1.2 ms | 3.3 ms | 2.8x |

The interpreter was 1.7 to 4 times as slow as Swift's before this change, so nothing was profiled.

**Random programs.** 80 programs with 32,000 tests, each with an app core, gave the same report in both interpreters and compiled. Both interpreters also agreed under 640 random small budgets and left the same bytes after `--record`. `bootstrap-check.sh host` runs 6 programs with 1,800 tests.

**Each check broken once.** Each line is one change in a copy of the repository. All of them compile, and `./bootstrap-check.sh host` exited with 1 for each but the last, where `./bootstrap-check.sh emitter` did. The groups of `testcheck.py`, and `watchcheck.py`, failed when run by themselves.

| Change | Fails | `seed-check.sh` |
|---|---|---|
| an effect matches without its body | record, errors | exits with 1 |
| an effect without `on:` doesn't match one with it | rollback, updates, record, names | exits with 1 |
| `respond` answers the newest checked effect | record | exits with 1 |
| a rollback changes the state | rollback, updates, record | exits with 1 |
| a rollback keeps the effects that the update had ready | rollback, record | passes |
| an update's steps count for the test only | rollback, updates, record | exits with 1 |
| no check for failed updates at the end of a test | rollback, updates, record, errors | exits with 1 |
| another text for `http has no 'N'` | record, errors | exits with 1 |
| one more space before a recorded value's lines | record | exits with 1 |
| an edit starts one byte early | record, writes | exits with 1 |
| one snapshot too many in the report | record | exits with 1 |
| a plain run writes | rollback, writes, errors, names, watch | exits with 1 |
| `watch` records | watch | exits with 1 |
| no new seed | the emitter's part | exits with 1 |

`record` finds so much because it also runs every tracked file but `app-limits.kite`. Two more groups, `files` and `random`, weren't run by themselves here.

**What the checks don't cover.** A full disk is stood in for by a limit on the size of files. Nobody pulled the plug after a `rename`. Access lists, hard links and files of another owner are untested. `watch` runs on the local file systems of the machines, not on a network one. The width at which a value with characters of several code points wraps differs from Swift's, as allowed, and isn't compared.

## CI

The new parts are `host`, `host-sanitized`, `record-sanitized-1` and `record-sanitized-2`. The comparison of whole files has 14 sets of flags and not 11, so it is in four parts and not three. Linux has 16 jobs for the compiler in Kite, and macOS has five. With the programs and the seed that makes 26 jobs.

GitHub started no job for pull request 13 at commit `0ec6b7d`, because of the billing of the account. So there are no times from its machines, and nothing here ran on macOS. These Linux jobs ran in the same containers on Linux arm64, as root, from a clean clone:

- `./seed-check.sh --no-swift` in `debian:13` with GCC and with Clang. Both found no Swift, and ran `kite test` on app cores, `--record` and `watch`.
- `./check.sh` with `programs`, and with each of the parts that are new or changed, in `swift:6.2`.

To see which jobs would pass 7 minutes, each ran on four cores of one kind, next to `emitter-sanitized`. That job takes 158 s there and took 339 s on GitHub. `host-sanitized` with all of `--record` took 367 s, which is why it is split. The longest now are `record-sanitized-1` with 178 s and `interpreter-sanitized` with 175 s, so about 6m20s on GitHub by that measure. It is an estimate from one job.

`record-sanitized` leaves out `fixtures/limits.kite`. One run of it takes over a minute with the sanitizers, and it has nothing to record. `host` records it without them.

## Code review

gpt-6.2-sol reviewed the change in two rounds with `sol-loop`, and approved it in the second.

- The memory count left out the lists that hold the apps, so a test that started apps without end never reached its budget. Fixed, with a test.
- In `watchcheck.py`, the long run could end just before the file is saved, and then a `watch` that misses changes during a run could pass. Not changed. The save has most of a second to land in, the gap is milliseconds, and the script failed on the Swift build before its fix.

The split of the checks into more parts came after the review.

## Found and not fixed

- A String with a carriage return and a newline in it is recorded as those two raw characters, in both builds. A literal can't span lines, so the file no longer parses. Kite has no escape for a carriage return, so this needs a change to the language.
- The Swift build writes over the file in place.

## Not in this change

- Deleting Swift sources, and the typed emit commands.
- The default of `install.sh`.
- `watch --record`.
- Atomic writes in the Swift build.
