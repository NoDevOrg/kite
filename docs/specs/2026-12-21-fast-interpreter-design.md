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
2. **The common case of an operation is a `static inline` function in `runtime/kite.h` (my call).** It covers two Ints in `+ - * / %` and the comparisons, a field of a record, `count` of a list, an index in range, `append`, `drop_last` and `xs[i] = v` on a list with one reference, and a case with a payload. Everything else goes to the function in `kite.c`, which still has every case and every trap. The C compiler chooses what it inlines. Forcing it took GCC 92 seconds for the seed instead of 32, and gained 3%.
3. **A field remembers its place (my call).** A program has one `KName` for each spelling. It holds the index at which a record last had the field, and the inline path compares the name at that index before it uses it. So a wrong place costs a search and never gives a wrong value.
4. **One block for a small value (my call).** Up to four items are in the block of the value itself. A block that is given back is kept for the next value of its size. Builds with the address sanitizer don't keep blocks, so that it still sees every use after free.
5. **The interpreter compiles each function to a list of operations before the tests run (my call).** This replaces decision 5 of the [interpreter's design](2026-12-19-kite-interpreter-design.md), "nothing is compiled to another form". It is what removes the waste: where a variable is, what an operator or a method is, and where a value goes are all known before the program runs. See "The operations".
6. **The budgets stay exact (user).** See "Budgets".
7. **The seed changes, because `compiler/interpreter.kite` does.** `bootstrap-check.sh` and `seed-check.sh` compare it with the C that the compiler prints, and nothing pins its bytes. No pin in `fixtures/pins/` changes.

## The operations

`run_compile` walks the tree once and appends to one list, `ops`, for all functions, tests and lambdas. An operation is a case of `enum RunOp` with what it needs: numbers, resolved operands and the place for its error. `run_test` keeps the index of the next one, `pc`.

**Operands.** A variable of the current call, a captured variable and a constant need no operation of their own. An operation names them by a number: 0 and up is a variable by its place in the call, then come captured variables, -1 is the result of the operation before, and lower numbers are constants. A captured or local variable that lives in a cell has its own operation, because a cell can be empty.

**Left before right.** `a + b` may read `a` after it has evaluated `b` only if nothing in `b` can assign `a`. Only a statement in the same function can assign a variable. So a left operand that is a variable stays where it is unless `b` holds a block with statements, and is pushed first if it does.

**Results.** The result goes to `value`, is pushed on `vals`, or goes straight into a variable, which joins `x = x + 1` into one operation.

**Loops.** The condition of a `while` is compiled again after the body when it has no block in it, so a round needs no jump of its own.

**Calls.** `calls` still has what a call restores. `nodes` and `ats` are gone. A method that calls a function for each item is still a loop of its own over `counts` and `vals`.

**Names that can't be resolved before.** A name that a scope declares after a lambda has read it may or may not be there yet when the lambda is made. In a function that has such a name, a lambda looks names up as it does today.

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

## The emitter

This section gets its numbers when the first two layers are done.
