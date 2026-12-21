# App cores in compiled programs

> Since [the deletion of Swift](2026-12-20-delete-swift-design.md), the Swift sources this design names are gone, and the checks compare with pins in `fixtures/pins/` instead.

## Why

`kite emit-program` compiles a program to C, but refuses any file that uses `start`, `http` or `.then`. That leaves out three of the five examples and every app core. This change adds the test host to the C runtime, so every Kite program in the repository compiles and reports what the interpreter reports. It finishes the first step toward a Kite that builds without Swift. The [first design](2026-12-19-program-backend-design.md) still holds for everything this page doesn't mention.

## What exists

- `Interpreter.swift` has the host: `send`, `expectEffect`, `respond`, `expectFailure`, `httpEffect`, and the `then` method.
- `Value.swift` has `Effect`, `App`, `matches` and `renderEffect`. `Runner.swift` has `checkApps`, which runs when a test's body ends without a failure.
- `runtime/kite.c` ends a test at a trap with one `longjmp` target per test.

## Decisions

1. **Runtime does the work (coordinator).** The emitter names `start` and `http` and compiles `.then` like any method. The queue, matching, rollback, rendering and messages are in `runtime/kite.c`. The emitter stays string building with the same output for the same source.
2. **No budgets (coordinator).** A compiled update has no step or memory budget. The `while` cap, the recursion depth and the item limit apply inside `update` and roll it back.
3. **Rollback by `longjmp` (coordinator).** Each `send` sets its own target and restores the outer one. Memory the failed update held may leak until the program exits.
4. **No language changes (coordinator).**
5. **The typed compiler stays as it is (coordinator).**
6. **A compiled program never writes a source file (coordinator).**
7. **`abs` of the smallest Int traps in the interpreter too (coordinator).** The message is `integer overflow in abs`.
8. **A program generator in the repository (coordinator).** `tools/randomcheck.py` is Python and gives the same program for the same seed.
9. **Effects and Next are items with a tag (my call).** An effect is a `KData` whose tag is the `http.get` or `http.post` builtin and whose items are the arguments, then the `on:` value if there is one. A Next is a `KData` with the state first and the effects after it. Both reuse the code that counts, copies and frees lists.
10. **How the runtime finds `update` (my call).** The interpreter looks up the global name `update`, which can be a function or an enum case. The emitter writes `k_app_update`, a function that returns that value, or an empty value when the program has neither.
11. **Apps are freed at the end of their test (my call).** The runtime keeps a list of the test's apps, as the interpreter does, checks them in the order they started, and then clears each one. An app that holds itself in its own state is freed too.

## What the interpreter does

These are the details that a test can see. The fixtures cover each one.

### Values

- `http` is a value that prints `http` and equals itself. It has `get` and `post` and nothing else, so `http.then` is an error. `http.get` without a call is a function value that prints `<http.get>` and equals nothing, itself included.
- `http.get` takes one argument and `http.post` two. The first must be a String. `on:` is the only label, and the last one wins if there are two.
- Two effects are equal when the kind and arguments are, and `on:` is equal or missing on either side. A lambda equals nothing, so an effect with a lambda in `on:` matches only an effect written without `on:`.
- `.then` works on every value but `http`. On a Next it adds to the effects. On anything else, including an effect or an app, it makes a Next. It ignores labeled arguments. It reports the first argument that is not an effect.
- A record field wins over a method with its name, so `then`, `send` or `state` can be fields.
- A Next prints as `state.then(effect).then(effect)`. With no effects it prints as the state, but doesn't equal it.
- An app prints `<app>`, and equals only itself. Its one field is `state`.

### Global names

The builtins `start` and `http` win over enum cases with those names. A pattern with such a name still means the case. Parameters and variables named `start` or `http` hide the builtins where they are in scope. `app.send` uses the global `update` and ignores local names.

### `send`

1. It takes one positional argument. Without a global `update` it traps, which ends the test.
2. It calls `update(state, action)`, and reports wrong arguments at the place of the `send`. Everything `update` can trap with from here on, a wrong parameter count and a plain case called `update` included, rolls back.
3. A Next result replaces the state and adds its effects to the end of the queue. Any other value replaces the state.
4. On a trap there is no result, so nothing replaces the state or joins the queue. The failure goes to the end of the app's failures. Its message is `update(ACTION) failed and was rolled back: MESSAGE`, and its place is where the trap fired. The call depth goes back to what it was.
5. There is no snapshot to restore. An update can hold an app, through its action or its state, and send to it, check its effects or start a new one. All of that stays when the update then fails, also when the app is the one that received the action. The end of the test checks apps that `update` started.

### The other calls

- `asserted` counts the checked effects at the front of the queue. `expect_effect` compares the effect at that position. A match with an `on:` adds one to the count. A match without `on:` is removed from the queue, since nothing will answer it. Whether the test wrote `on:` makes no difference there.
- `respond` needs `asserted` above zero. It takes the first effect off the queue, lowers the count, calls the `on:` value with the response, and sends the result. The effect is gone before the call, so a trap in the `on:` value is not rolled back by this call. It ends the test, or fails the update that called `respond`. A trap in the `update` that follows is rolled back.
- `expect_failure` looks at the oldest failure only and removes it when the text is in the message. An empty text is in no message, because that is what Foundation's `contains` answers.
- At the end of the test, effects are reported before failures, for the first app that has either. The place is the test's own. Checked effects that were never answered count as unhandled.

## Where a compiled program differs

The complete list is in `README.md`. This change adds two entries and removes one.

- An update that only stops at the step budget keeps running. `examples/language.kite` has such a test, `a runaway update runs out of steps and is rolled back`. Its loop has a cap of 1,000,000,000, so the compiled update stops at the cap, rolls back, and `expect_failure("ran out of steps")` fails because the message names the cap. The other eight tests give the same report.
- `expect_failure` compares bytes, like every String operation in the runtime.
- `abs` of the smallest Int no longer differs.

A state with a field called `then` can't ask for effects, in either. The field hides the method. This is how the language works today and nothing here changes it.

## Known traps

- Two names that map to one C name, a name that hides a builtin, and a NUL in a message were the bugs review found in the first change. All user names get a prefix (`kf_`, `kv_`, `kc_`, `kr_`, `kn_`, `fields_`) that no runtime name uses.
- `setjmp` and changing locals don't mix. The function that calls it changes nothing after the call.
- The runtime's `outcome` is shared. A rollback has to clear it, or a passing test would report the rolled-back failure.
- A leak check on a file with rollbacks would report memory that the design allows to leak, so those files run without it.

## Checks

`program-check.sh` gains these, and prints one line per group.

- `fixtures/apps.kite`: passing tests for the rules above. Its rollbacks hold no counted memory, so it runs with leak detection.
- `fixtures/rollback.kite`: passing tests for rollback, without leak detection.
- `fixtures/app-failures.kite`: a failing test for every message of the host.
- `fixtures/failures.kite` gains the messages that need no `update`, and `abs`. `fixtures/app-limits.kite` has updates that reach the recursion and item limits. It is apart from `limits.kite` because the interpreter runs it twenty times slower after that file's dicts.
- Four one-test programs whose `update` is a function of one parameter, a plain case, and cases of one and two values. One program with a NUL in an action, a url and a failure's text.
- The five examples, with pinned counts. `language.kite` is compared without its runaway test, and the runaway test's failure is pinned on the unchanged file.
- The two app cores in `trials/2026-12-08-fresh-agent/cores-after-docs`, read and not changed.
- Address and undefined behavior sanitizers on all of these except `limits.kite` and `app-limits.kite`. The address sanitizer can't follow a `longjmp` out of 100,000 calls.
- `tools/randomcheck.py` with a fixed seed.

## Checked

Run on 2026-12-19 on Linux (aarch64) with Swift 6.4.1 and its clang 21. CI runs the same script on macOS and on Linux x86-64.

| Check | Result | What it doesn't cover |
|---|---|---|
| `./check.sh` | exit 0, typed compiler checks included | |
| Failing tests | 351 give the same JSON, 49 of them in `app-failures.kite` and `app-limits.kite`. The text reports of the small `crlf.kite`, `failures.kite` and `app-failures.kite` match. The last two also match with `--quiet` and with `--max-failures` 0, 3 and 1000 | What `README.md` lists as a difference |
| Passing tests | 51 in fixtures, 28 in the five examples and 15 in two trial cores | |
| `language.kite` unchanged | 8 pass and the runaway test fails with the expected message | |
| Sanitizers | no reports on 20 files, and no leaks in seven of them | The two limits files. Leaks where a trap, a rollback or a lambda that reaches itself leaves memory behind |
| `randomcheck.py`, seed 1 in the script | 400 tests agree under the sanitizers | Records in functions, and cores whose updates send to apps |
| `randomcheck.py`, seeds 1 to 200, by hand | 80,000 tests agree. 34,768 printed a value, 689 passed, and 44,543 failed in some other way, 702 of them with a rolled-back update in the message | Not part of `check.sh`. Run before the code review's fixes |
| `randomcheck.py`, seeds 201 to 300 with 160 functions, by hand | every seed agrees, 800 tests each | The same |

Each of these was changed once in a copy of the repository. `program-check.sh` exited 1 every time, and 0 on an unchanged copy.

| Change in the runtime | What failed |
|---|---|
| Matching compares only the url | `app-failures.kite` and `apps.kite` |
| A failed update replaces the state with its action | `effects.kite`, `rollback.kite`, `app-failures.kite` and `language.kite` |
| A failed update empties the queue | `rollback.kite` |
| A failed update doesn't give its call depth back | `app-limits.kite` |
| A rolled-back failure stays in the shared `outcome` | every file with a passing rollback |
| `respond` answers the newest checked effect | `apps.kite` and `effects.kite` |
| No check for unhandled effects at the end | `app-failures.kite` |
| No check for failed updates at the end | `app-failures.kite` and the small programs |
| One word of the `nothing to respond to` message | `app-failures.kite` |
| The end-of-test place is one line off | `app-failures.kite` |
| `update` gets the app's state without a count | most files that start an app |
| Apps are not freed after their test | the leak check on `todos.kite`, `search.kite` and others |
| Printing escapes the newline of a carriage return and newline pair | `crlf.kite`, JSON report |
| Text reports start a new line inside that pair | `crlf.kite`, text report |

A failed update has no new state to keep, so the second row uses the action in its place.

The generator was tried the same way, with seed 1:

| Change in the runtime | Result |
|---|---|
| A shared list changes in place | 6 of 400 tests differ |
| A checked effect without `on:` stays queued when others wait | 3 of 400 tests differ |
| The product of two negative Ints is one too many | 1 of 400 tests differs |
| Short lists look for runs before they sort | 6 of 400 tests differ |
| A product is one too many when its left side is 7 | not found in 13 seeds |
| `drop_last` leaves a list of one alone | not found with seed 1, found with 2 of 12 other seeds |

The fourth row is a mistake the first change made. Three of the first 200 seeds found it. Swift sorts a list shorter than 64 items by insertion alone, and the runtime looked for a descending run first, so a list that can't be sorted could name another pair in its message. Of 3,954 such lists with many shapes, 389 differed before the fix and none after it. The generator now writes lists like these, and `failures.kite` has three.

The code review found that the runtime printed a carriage return followed by a newline as two characters. Swift reads the pair as one and doesn't escape it. `app.expect_failure("\\n")` passed in a compiled program where the interpreter failed. The generator didn't find this because it writes no carriage returns. `program-check.sh` now compares a file of them. The review also found that the generator and the sanitizer runs ignored an exit status that didn't fit the report. Both now check it.

The first CI run failed on Linux. Slicing an empty list added 0 to a null pointer, which C11 doesn't allow. The clang 17 in CI's image reports it and clang 21 doesn't, so it never showed up by hand. The random programs slice empty lists and no fixture did. `programs.kite` now has one. After the fix, 11 fixtures and examples and 100 random programs (seeds 201 to 300) gave no sanitizer reports in that image.

So the fixed seed is a check against broad mistakes. A mistake that needs one rare value takes many seeds or a fixture.

## Not in this change

- Budgets in compiled programs.
- Hosts other than the test host.
- Freeing what a trap leaves behind.
