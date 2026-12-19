# App cores in compiled programs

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
4. On a trap the state, the queue and `asserted` keep what they held, and the failure goes to the end of the app's failures. Its message is `update(ACTION) failed and was rolled back: MESSAGE`, and its place is where the trap fired. The call depth goes back to what it was.
5. A rollback undoes only the app that received the action. If `update` started another app or sent to one, that stays. The end of the test checks apps that `update` started.

### The other calls

- `asserted` counts the checked effects at the front of the queue. `expect_effect` compares the effect at that position. A match with an `on:` adds one to the count. A match without `on:` leaves the queue, since nothing will answer it. Whether the test wrote `on:` makes no difference there.
- `respond` needs `asserted` above zero. It takes the first effect off the queue, lowers the count, calls the `on:` value with the response, and sends the result. The effect is gone before the call, so a trap in the `on:` value ends the test and is not rolled back. A trap in the `update` that follows is rolled back.
- `expect_failure` looks at the oldest failure only and removes it when the text is in the message. An empty text is in no message, because that is what Foundation's `contains` answers.
- At the end of the test, effects are reported before failures, for the first app that has either. The place is the test's own. Checked effects that were never answered count as unhandled.

## Where a compiled program differs

The complete list is in `README.md`. This change adds two entries and removes one.

- An update that only stops at the step budget keeps running. `examples/language.kite` has such a test, `a runaway update runs out of steps and is rolled back`. Its loop has a cap of 1,000,000,000, so the compiled update stops at the cap, rolls back, and `expect_failure("ran out of steps")` fails because the message names the cap. The other eight tests give the same report.
- `expect_failure` compares bytes, like every String operation in the runtime.
- `abs` of the smallest Int no longer differs.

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
- `fixtures/failures.kite` gains the messages that need no `update`, and `abs`. `fixtures/limits.kite` gains updates that reach the recursion and item limits.
- Three one-test programs whose `update` is a case, a plain case and a function of one parameter.
- The five examples, with pinned counts. `language.kite` is compared without its runaway test, and the runaway test's failure is pinned on the unchanged file.
- The two app cores in `trials/2026-12-08-fresh-agent/cores-after-docs`, read and not changed.
- Address and undefined behavior sanitizers on all of these except `limits.kite`.
- `tools/randomcheck.py` with a fixed seed.

## Not in this change

- Budgets in compiled programs.
- Hosts other than the test host.
- Freeing what a trap leaves behind.
