# A faster `kite test`

## Why

Fast tests are one of Kite's reasons to exist. `kite test` runs an interpreter that is written in Kite and compiled to C. It takes about 4 µs for one round of a small loop, 4 times what the deleted Swift interpreter took and 200 times what the same loop takes when it is compiled. The checks run the compiler's own parts in that interpreter, so CI is slow for the same reason: the two slowest jobs take about 11 minutes.

## What exists

- `run_test` in `compiler/interpreter.kite` is one loop over the parser's tree. Each round starts an expression, or gives a value to the expression that waits for it.
- `compiler/emitter.kite` prints one call of the runtime for each operation, with the operands in slots.
- `runtime/kite.c` checks the kinds of the operands in each call. A list, a record, a tuple and a case with a payload each take two blocks from `malloc`.
- About 28,000 pins hold the reports, the messages, the step counts, the budgets and the bytes of `--record`.

## Measurements

The loop has 3,000,000 rounds of `total = total + i % 7; i = i + 1`. Linux arm64, 20 cores, Clang 21, the median of three.

| | The loop | The compiler's 62 tests |
|---|---|---|
| before | 12,300 ms | 3,080 ms |
| with the runtime prototype | 6,600 ms | 1,880 ms |

`gprof` counts these calls for one round of the loop: 293 `k_binary`, 86 `read_field`, 56 `k_update`, 54 `k_index`, 25 function calls. One round has 11 steps. The tree walk needs them for this:

- It puts each expression that waits on two lists, `nodes` and `ats`, and takes it off once for each operand. `ats` packs two numbers into one, and each round unpacks them.
- It finds each variable by comparing names from the innermost one out.
- It compares operators, methods and `count` as text, some of them several times for one operation.
- Every expression is a round of the main loop, also a variable or a number. A round tests `mode` up to eight times, tests the kind of the expression against a chain of cases, and clears the slots of the longest arm.

So a faster runtime helps every one of these operations, and doesn't change how many there are. Half of the target is left for the interpreter.

## Target

- `kite test` takes at most 1,300 ms for the loop, half of what the Swift interpreter took.
- The compiler's own tests take at most a third of the time before.
- No CI job takes longer than about 5 minutes, with every check that runs today.

## Decisions

1. **No change to the emitter in this change (user).** The runtime comes first, then the interpreter. The last section has the case for the emitter.
2. **The common case of an operation is a `static inline` function in `runtime/kite.h` (my call).** It covers two Ints in `+ - * / %` and the comparisons, a field of a record, `count` of a list, an index in range, and `xs[i] = v` on a list with one reference. `append`, `drop_last` and a case with a payload have a short way at the start of their functions in `kite.c`. Everything else goes to the function in `kite.c`, which still has every case and every trap. The C compiler chooses what it inlines. Forcing it took GCC 92 seconds for the seed instead of 32, and gained 3%.
3. **A field remembers its place (my call).** A program has one `KName` for each spelling. It holds the index at which a record last had the field, and the inline path compares the name at that index before it uses it. So a wrong place costs a search and never gives a wrong value.
4. **One block for a small value (my call).** Up to eight items are in the block of the value itself. A block that is given back is kept for the next value of its size, up to 4,096 blocks of each size. Builds with the address sanitizer don't keep blocks, so that it still sees every use after free.
5. **The interpreter compiles each function to a list of operations before the tests run (my call).** This replaces decision 5 of the [interpreter's design](2026-12-19-kite-interpreter-design.md), "nothing is compiled to another form". It is what removes the waste: where a variable is, what an operator or a method is, and where a value goes are all known before the program runs. See "The operations".
6. **The budgets stay exact (user).** See "Budgets".
7. **The seed changes, because `compiler/interpreter.kite` does.** `bootstrap-check.sh` and `seed-check.sh` compare it with the C that the compiler prints, and nothing pins its bytes. No pin in `fixtures/pins/` changes.

## The operations

`run_compile` walks the tree once and appends to one list, `ops`, for all functions, tests and lambdas. An operation is a case of `enum RunOp` with what it needs: numbers, resolved operands and the place for its error. `run_test` keeps the index of the next one, `pc`.

**Operands.** A variable of the current call, a captured variable and a constant need no operation of their own. An operation names them by a number: 0 and up is a variable by its place in the call, -1 is the result of the operation before, -2 is a value on `vals`, lower numbers are constants, and those from -1,000,000,000 down are captured variables. A captured or local variable that lives in a cell has its own operation, because a cell can be empty.

**Left before right.** `a + b` may read `a` after it has evaluated `b` only if nothing in `b` can assign `a`. Only a statement in the same function can assign a variable. So a left operand that is a variable stays where it is unless `b` holds a block with statements, and is pushed first if it does.

**Results.** The result goes to `value`, is pushed on `vals`, or goes straight into a variable, which joins `x = x + 1` into one operation.

**Loops.** The condition of a `while` is compiled again after the body when it has no block in it, so a round needs no jump of its own.

**Calls.** `calls` still has what a call restores. `nodes` and `ats` are gone. A method that calls a function for each item is still a loop of its own over `counts` and `vals`.

**Names that can't be resolved before.** A name that a scope declares after a lambda has read it may or may not be there yet. Its variable is a cell that starts empty. Reading such a name takes an operation that has every variable it can mean, from the innermost out, and skips the empty cells. An assignment goes to the innermost one, also when that is still empty, as it did before.

**Not changed:** `RunValue`, the numbers of values, the count of the memory, the methods, printing, comparing, sorting, the reports.

## Budgets

A step counts at the same place as before. An operation carries what happened since the operation before it, in order: steps, the start of a statement, and a new last place. In most rounds the loop adds the steps and goes on. If the steps would reach the limit, or if the memory has to be counted, it goes through that list one entry at a time. So the step that fails, its place, and whether the steps or the memory fail first are what they are today.

`built` grows by the same amounts at the same points, because it decides when the memory is counted. A count sees the same values: a value that has been used up and would still be in `value` is cleared before the count, and a method that is waiting for its arguments is still on `vals`.

## Known traps

- `last`, the place for a step error, lives on from one test to the next.
- A count at the end of a block comes before its variables go.
- Every statement clears `value`. Without that, `xs = xs.append(v)` copies the list.
- `break` in the condition of a `while` belongs to the loop around it.
- An update that fails goes back to the sizes of the lists at the `send`, and keeps the steps and the last place.
- The interpreter may not call itself once for each level of the source. The parser can read code that is nested 100,000 levels deep, so `run_compile` keeps its own list of work, like the emitter.
- The compiler's tests run the interpreter inside the interpreter, with the limits of a normal test.
- The seed is compiled about ten times in one CI run, so the time that Clang and GCC need for it counts too.

## Checks

- Every existing pin, without recording. `KITE_PINS=record` isn't used.
- `KITE_REFERENCE` set to the kite of `main` for the inputs that have no pins, and for random programs with other seeds.
- New sources in `tools/testcases.py` for each shortcut that no existing check catches when it is broken. A break of each shortcut, with the check that goes red.
- `bench.sh` prints times for `kite test` and for the compiled program on `fixtures/bench/`. `bench.sh --floor` fails under a number of steps for each second that is far below what this change reaches, and above what `main` reaches.
- The set of summary lines of the CI logs per system, before and after the new grouping.

## Not in this change

- The language, the emitters' output, `trials/`.
- The emitted C for a known type.
- Windows.

## Changes from review

A second model read the plan and the code before the work began, and approved it with changes:

- An assignment goes to the innermost variable of its name, also when that is an empty cell. Reading skips empty cells.
- `value` counts as reachable when the next operation reads it, so a count may only clear it when nothing does.
- Leaving a scope or rolling back an update charges for the cells that go, as before.
- `k_call` checks the kind of the member slot before it takes the short way.
- `KName` keeps an initializer that the generated C already has, so that the C doesn't change.
- The kept blocks have a limit for each size, and `program-check.sh` has a program that moves blocks between sizes and kinds.
- The files in `fixtures/bench/` end in `.kite.txt`, so that the check tools don't ask for pins of them. The benchmark gives its own step budget and checks the number of tests that passed.
- `watchcheck.py` needs a test that is still running after 200 ms. Its loop now takes a second or more.
- The parts of `bootstrap-check.sh` that split the files into shares keep their shares, because the keys of the pins depend on them.

## Checked

Linux arm64, 20 cores, the median of three runs, in ms. The same five files in each column.

| `kite test`, built with GCC 13 | `main` | with the new runtime | with both |
|---|---|---|---|
| the loop, 3,000,000 rounds | 10,594 | 7,126 | 1,171 |
| lists and dictionaries | 1,934 | 1,283 | 558 |
| strings | 949 | 627 | 374 |
| an app core with thousands of updates | 3,059 | 2,014 | 840 |
| the compiler's 62 tests | 2,073 | 1,374 | 513 |

| built with Clang 21 | `main` | with the new runtime | with both |
|---|---|---|---|
| the loop | 11,948 | 6,906 | 966 |
| lists and dictionaries | 2,121 | 1,239 | 528 |
| strings | 952 | 637 | 359 |
| an app core | 3,427 | 1,946 | 758 |
| the compiler's 62 tests | 2,198 | 1,314 | 503 |

Both targets are met. The Swift interpreter took 2,665 ms for the loop.

- **Compile time.** The code in the header makes the seed slower to compile: 14 seconds instead of 9 with Clang, and 29 instead of 23 with GCC. `k_update` and `k_call` were in the header at first. As plain functions in `kite.c` they are as fast for the interpreter and save Clang 4 seconds. Taking `k_binary` or `k_index` out as well would save 2 to 3 seconds each, but the loop would take 7% to 20% longer.
- **The pins.** All of them match, and none was recorded again. `seed/compiler.c` is new because `compiler/interpreter.kite` is. For the same reason `seed-check.sh` has another number of errors, 529 instead of 525: checked alone, `interpreter.kite` uses four more names of the other parts.
- **One budget in three checks.** `interpreter.kite` grew from 137 KB to 183 KB, and lexing it in `kite test` takes more than the default 10,000,000 steps. `lexcheck.py` gives that file more, as `parsecheck.py` and `diagcheck.py` already did. All three also give it more memory, which takes them from 133 seconds to 51.
- **What is still slow.** `xs.slice(a, b)` counts the whole of `xs` as built, not only the part that it gives. So a lexer in Kite that cuts tokens out of a list of 183,000 bytes makes the interpreter count its memory every few tokens, 1,990 times for that file, and takes 23 seconds under the default memory limit. It took 38. Counting only the part would change where a test runs out of memory, so it isn't in this change.
- **Against the kite of `main`.** Eight more seeds of `testcheck.py random` gave the same reports under random budgets. So did builds of both interpreters in which `--max-memory` counts single items, so that memory runs out everywhere: 30,000 expressions, one for each kind of value with each method, operator and list of arguments, and 15,000 random programs that mix app cores, methods that call functions, failing updates, lambdas and wrong calls. More than 4,000,000 memory failures came at the same places.
- **What was wrong on the way.** The pins missed three mistakes. A failed update that a method had called, as in `[1, 0, 2].map(app.send)`, went on at the wrong operation. An `on:` that itself made a call with labels passed the labels on to `send`. `xs.count()`, which is an error, counted two items for reading `count`, which is free, so it could run out of memory first. The code review found the last one. All three are fixed and have cases in `OPERATIONS`.
- **The breaks.** Each shortcut was broken once, and a check went red for each one that can be seen from a program. Two can't: a kept block that goes back with a smaller size only wastes memory, and the checker refuses a pattern with the wrong number of values before the interpreter compares it.
- **The floor.** `bench.sh --floor` asks for 6,000,000 steps in a second. This machine reaches 26,000,000 to 34,000,000, and the kite of `main` 2,900,000, which fails.

## The emitter

The goal is reached without a change to `emit-program`, so it isn't part of this change. This is the case for it.

**Measured.** An interpreter for four operations in 40 lines of Kite, with a list of `enum` values and a list of Ints, ran a loop of 120,000,000 operations. `emit-program` prints C for it that takes 1,460 ms with Clang and 1,990 ms with GCC. The same function in C written by hand, with the same lists and checks but with Ints in C variables and the cases compared once, takes 210 ms and 230 ms. So known types are worth at most 7 to 9 times on code like this. `run_test` has more to do for each operation, so it would gain less.

**Where the time goes now.** In a profile of the loop, 40% of the time is in the C of `run_test` itself and nearly half in four small functions of the runtime that it calls: `k_binary`, `k_index`, `k_leave` and `k_drop`. One round takes 49 calls of `k_binary`. There were 293.

**A design.** The checker of `emit-program` only finds names. A new pass after it would find the types of local variables, and mark those that are always an Int, a Bool or a case without a payload. It needs the types of parameters, results and fields, which the source declares, and leaves everything that it isn't sure of as it is.

1. An Int or a Bool that is known stays in a C variable. `+`, `-` and `*` use the overflow built-ins and call the present trap with the same line and column.
2. `xs[i]` and `r.f` on a variable that is only read borrow the value instead of taking a reference.
3. `match` on an `enum` whose cases are known compares a number once in a `switch`.

Declared types aren't checked at run time today, so a program can pass a String where a function declares an Int, and the trap comes later or never. The pass has to check a value where it enters a known variable, or fall back to the present C, or the reports change.

**How to check its output.** The present emitter becomes the reference. For every pinned source and for random programs, both kinds of C are built, and their reports, statuses and traps have to be the same, with the sanitizers too. `fixtures/emitted.c` and the pins of `emit-program` change, and that diff shows every program whose C differs. The typed mode has its own emitter, and its pins must not change.

**Recommendation.** Don't start it for the speed of `kite test` alone. CI and the tests of real apps are fast enough now, and the pass is as large as this change. It's worth it once compiled programs need the speed.
