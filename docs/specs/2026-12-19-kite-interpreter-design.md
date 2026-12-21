# The interpreter and `kite test` in Kite

> Since [the deletion of Swift](2026-12-20-delete-swift-design.md), the Swift sources this design names are gone, and the checks compare with pins in `fixtures/pins/` instead.

**Later change.** [App cores, `--record` and `watch` in Kite](2026-12-19-kite-test-host-design.md) adds what this page leaves out. Since then `kite test` from the seed refuses nothing, so decisions 2 and 8, the two rows about a sentence on stderr, and the checks for refused files no longer hold. `dump_tests` has two more parameters. The rest still describes the code, apart from the next paragraph.

**Later change.** [A faster `kite test`](2026-12-21-fast-interpreter-design.md) replaces decision 5 and "The loop". `run_compile` turns each function, test and lambda into a list of operations, and `run_test` is one loop over those. `nodes`, `ats` and `names` are gone. The values, the budgets and "Update in place" are as described here, and cases for operations start with `op_`.

## Why

The aim is a Kite that builds and runs without Swift. A C compiler is enough to build a `kite` with `check` and `emit-program` from [the seed](2026-12-19-kite-seed-design.md). Running tests still needs the Swift build, or a C compiler for each change to a test. `kite test` is the loop that people and agents work in: no compile step, a budget for each test, and a report. This change writes the interpreter and the test runner in Kite, for everything except app cores. The next change adds those, `--record` and `watch`.

## What exists

- `Interpreter.swift` walks the tree from `Parser.swift`. `Runner.swift` runs each test under a budget. `main.swift` prints the two reports.
- `compiler/` has the lexer, the parser, the checker and the emitter in Kite. `parser.kite` has the same tree as `AST.swift`.
- `compiler/main.c` calls one Kite function with Strings and prints the String that comes back.
- `runtime/kite.c` has the same operators, methods, messages and reports for compiled programs. It ends a test with `longjmp`, and has no step or memory budget.

## Decisions

1. **An interpreter, not compiled tests. No language change. No change to what the emitters print. Swift's `kite test` is the reference and stays as it is (coordinator).**
2. **App cores, `--record`, `--max-update-steps` and `watch` are the next change (coordinator).** The `kite` from the seed refuses them with one sentence and status 2.
3. **The part is `compiler/interpreter.kite` (my call).** It comes after the emitter, and "Names" below has its prefixes.
4. **One loop holds all the state, and guest calls don't use the host's stack (coordinator for the choice to make, my call).** See "The loop".
5. **The loop walks the parser's tree (coordinator).** Nothing is compiled to another form. A pass before the run collects, for each function and test, which variables lambdas share. See "Variables".
6. **Memory is counted, not measured (coordinator for the candidate, my call for the rule).** See "Memory".
7. **`fn dump_tests(path, source, form, failures, steps, memory, items) -> Result<String, String>` (my call).** All are Strings, because the driver can only pass Strings. `form` is `text`, `quiet` or `json`.
8. **A file uses app cores if it names the global `start` or `http` (my call).** The check follows scopes, so a variable called `start` is fine. Nothing else can make an app or an effect. `x.then()` without effects works, and `x.then(1)` gives its error.
9. **CI (coordinator for the limit, my call for the split).** `bootstrap-check.sh` takes the names of the parts to compare. Each part runs with the sanitizers under a name of its own, and the comparison of whole files in both interpreters is three parts, each with its share of the sets of flags. Linux has ten jobs for them. macOS has three, because its machines are faster and fewer.

## Measurements behind decision 4

A prototype with Ints, calls, `if`, `while`, `let` and assignment, one process, on Linux arm64 with 20 cores:

| Program | Steps | Swift | Prototype |
|---|---|---|---|
| a loop with arithmetic | 7,800,008 | 586 ms | 1,975 ms |
| `fib(27)` | 7,627,451 | 630 ms | 1,337 ms |
| a function with 11 variables, called 120,300 times | 5,654,408 | 576 ms | 1,301 ms |

So walking the tree by name costs 2.1 to 3.4 times what Swift takes, under the limit of five. `gprof` counted 21 calls of `k_binary` for each step of the loop, most of them packing two numbers into one and comparing operators as Strings. Both can go.

The other choice was a function that calls itself, as in Swift. It doesn't fit Kite. A list changes in place only while one variable holds it, and state that goes through arguments and results is always held twice. It would also need a host stack for 100,000 guest calls of several host calls each, with a new limit in the runtime.

## The loop

`run_tests` runs every test in one function and owns all its state in `var`s:

| State | What it is |
|---|---|
| `nodes`, `ats` | what waits for a value: an expression or a block, and in one number how far it got and how many variables there were |
| `vals` | operands that are done |
| `names`, `slots`, `base` | the variables of all calls, innermost last, and where those of the current call start |
| `calls`, `closure` | what each waiting call goes back to, and the function that is running |
| `loops`, `counts` | what `break` goes back to, and the numbers of loops and of methods that call a function |
| `cells` | variables that lambdas share with their block |
| `steps`, `last`, `unsampled`, `built`, `wall` | the budgets |

`mode` says what the next round does: start an expression, give a value to what waits for it, start a statement, call a function value, return from a call, change a variable in place, go on with a method that calls a function, or count the memory. Taking something off `nodes` also drops the variables declared since it was put there, so no scope needs code at its end.

A guest call adds entries to these lists and no host call. At 99,999 calls deep the host is as deep as at the start. The limit of 100,000 is a counter.

**Traps.** A guest trap stores the message and the place, and ends the loop for this test. Functions outside the loop return a Result or a record with the message. Nothing in the interpreter may trap by itself on any guest program, so it checks overflow, indexes and sizes before each operation. Where a guest value can be deeper than 100,000 levels, the functions that walk it keep a list instead of calling themselves: printing, comparing, sorting keys and counting memory. `run_equal`, which compares two values, keeps such a list too.

**`break`, `continue`, `return` and `?`** take entries off the lists until they are as long as the loop or the call found them.

## Values

`enum RunValue` has a case for each kind in `Value.swift`, without apps, effects and modules.

- Every value that holds others, and every String, has a number. An operation that builds or changes one gives it the next number. So two values with one number are one value that several places share. The memory count needs that. `==` in the interpreter is its own function, which leaves the numbers out.
- A String also has its size in bytes, because Kite can only ask for that by making a list of the bytes.
- Two functions are never equal, even to themselves.
- A Dict is a host Dict from the key's printed form to the key and the value, as in Swift. Two lambdas are one key, `<fn>`. `1.then()` is another value than `1` and prints the same, so it's the same key. Dicts are equal if the printed keys and the values are. The text for an Int or a String key is made without the general printing function.
- A record holds its type, its field names and its values.

String methods are the host's. So `count`, `chars`, `slice`, `lower` and `is_alnum` do here what they do in compiled programs. This is the one place in the compiler that uses `count` and `slice` on text from a program.

## Variables

Swift has an `Env` for each scope, and looks names up at run time from the inside out. A lambda keeps the `Env`, so it sees later assignments, and also variables that the block declares after the lambda was made. In one scope, a second `let x` replaces the first, also for lambdas.

Here the variables of all scopes are in two lists. A name is looked up from the end of the list down to the start of the current call, then among what the closure captured, then in the globals. That is the order in Swift, because a call's `Env` has the closure's `Env` as its parent.

A lambda captures the names that it or a lambda inside it reads, without its own parameters. It copies values. A copy isn't enough for two kinds of name, and those live in `cells`, where the variable holds the cell's number:

1. A `var` that some lambda in the function reads and some statement in the function assigns.
2. A name that its scope declares after a lambda in that scope has read it. The lambda may have to see that declaration later. The scope makes such a cell when it opens, still empty. Looking a name up skips empty cells, and a lambda that captures an empty cell also captures what the name means further out.

`run_find_scopes` finds both kinds before the tests run, with one walk over the program in the order of the source. Most functions have neither.

The weak reference in `Env.storable` has no counterpart. It keeps a lambda and its scope from holding each other, and can't be seen from a program: every way to read a variable goes through `lookup`, which returns a strong copy, so `a lambda outlived the scope it was made in` can't be reached.

**A cell outlives its scope.** A lambda that left the scope may still hold the number. The memory count below walks everything that the test can reach, and clears the cells that it didn't meet. Until then a dead cell holds its last value, and when its scope ends that value counts as built once more. If the last value is also in a variable further out, the next change to that variable copies it, once for each such cell. Swift doesn't copy there. It takes a captured `var` that the scope assigns, and that ends up holding the same list as a variable outside.

## Budgets

**Steps.** Swift counts one for each expression that it starts, before anything inside it. `expect a < b` counts three more for comparing the two results. The loop counts at the same places, in the same order, A test fails on the first step past the limit, at the place of the last call, assignment or `expect` that started. That place carries over from one test to the next, as in Swift.

**Items.** The same checks at the same places with the same messages: `range`, `+` on Strings and Lists, `append`, `set` and `add` for a new key, `join`, `bytes` and `decode_utf8`. The host's own limit has to stay out of the way, so the driver sets it to 1,000,000,000 for `test`.

**Recursion.** 99,999 calls work and the next one fails, as in Swift. Calls through `map` and the other methods count too.

**Memory.** Swift asks the allocator how many bytes are in use. It asks every 4,096 steps, after every 65,536 items built, and before it builds something of 16,384 items or more, for which it adds 48 bytes for each item. The first answer in a test is the base that later ones are compared with. Over the limit, the test fails with `test "x" needed more than 256 MB of memory (--max-memory)`.

Kite can't ask. The rule here:

> A value that holds others counts as 48 bytes and another 48 for each item, and an entry of a Dict or Set as three items. A lambda counts as four items more than the variables it has captured. Text counts as its bytes, in steps of 48. A value that several places share counts once. A test fails when the values it can still reach, and what it is about to build, count more than the limit.

48 is the number that Swift charges for an item before it builds one. Measured with the default limit, Swift's interpreter holds:

| Values appended in a loop | Fit in 256 MB in Swift | Bytes each | Counted here |
|---|---|---|---|
| Ints | 6,218,750 | 43 | 48 |
| short Strings | 4,312,500 | 62 | 48 and the text |
| `(n, n)` | 1,953,125 | 137 | 192 |
| a record with two fields | 1,421,875 | 189 | 192 |
| `some(n)` | 1,953,125 | 137 | 144 |
| `cons(n, rest)` | 1,859,375 | 144 | 144 |
| `[n]` | 2,156,250 | 124 | 144 |
| Dict entries | 2,093,750 | 128 | 144 |
| Set items | 2,093,750 | 128 | 144 |

How it is counted: `built` is the sum of everything that the test has built, dead or alive. It is also where values get their numbers from. Every operation adds its cost before it builds, so a large one can't take memory first and fail later. When `built` passes a mark, the loop walks everything that the test can reach, visits each number once, and adds it up. If that and the pending cost are over the limit, the test fails. Otherwise the next mark is as far ahead as the limit allows, and at least a quarter of the limit or 4,096 items. What the item limit refuses is never built, so it costs nothing and that message comes first. So the walks cost at most a constant for each item built, and a test never fails for what it has dropped.

Variables and waiting calls don't count themselves, only their values do. There are at most 100,000 calls. The process takes more than the rule counts, because a boxed value has a header. With the default limit of 256 MB, the process held 605 MB when a test failed that keeps lists of Ints, 702 MB for tuples, 754 MB for records, 879 MB for `some(n)`, 824 MB for Dicts, 670 MB for lambdas, 331 MB for long Strings and 1,287 MB for short ones. Swift's held between 250 and 282 MB on the same programs. So `--max-memory` bounds what a program holds, and the process takes 1.3 to 5 times that.

Swift's first answer in a test is only the base, so a first value that is too large by itself gets through there. Here it fails. That shows only with a `--max-memory` under 48, or a larger `--max-items`.

## Update in place

`REFERENCE.md` promises that `xs = xs.append(v)`, `xs[i] = v` and the same forms on a Dict or Set are linear when nothing else holds the value. The compiled interpreter changes a list in place when one host reference is left. So it takes the value out of its slot, puts unit there, takes the list out of the value, lets the value go, changes the list, and puts it back. For `grid[r][c] = v` it does that for each level.

What could hold a second reference: the variable with the last result, which every statement clears when it starts, as Swift does, and `match`, which holds its subject while an arm runs, so the list leaves through the result of the `match` and not inside an arm.

## The reports

Both are the same bytes as Swift's, without the time. Groups keep the order in which they were first seen among equals, because Swift's `sorted` is stable. Lines split at newlines, except after a carriage return, and empty lines are left out, as in `runtime/kite.c`.

The driver adds the time. The text report ends where the time goes, as `check` does. In the JSON report the time is in the middle, so the String has a NUL there, which JSON text can't contain. An error report ends in a newline and has no time. An empty error means that the file uses app cores.

## Errors

Every message in `Interpreter.swift` and `Runner.swift` outside the test host.

| Message | Where |
|---|---|
| `range takes (from, to) and counts from up to, not including, to` | `range` |
| `N() takes no arguments; HINT` | `dict`, `set` |
| `N takes K Int(s)` | `min`, `max`, `abs` |
| `integer overflow in abs` | `abs` |
| `WHAT ran out of steps: it took more than N (--max-steps)` | any step |
| `WHAT needed more than N MB of memory (--max-memory)` | any build |
| `WHAT would hold N items; a value can hold at most M (--max-items)` | `this list`, `this String`, `this dict`, `this set`, `range(a, b)` |
| `index I is out of range for a list of N item(s)` | `xs[i]`, `xs[i] = v`, `set` |
| `for needs a List, got V; use ...` | `for` |
| `a while loop's cap must be an Int of 0 or more` | `while` |
| `while needs a Bool condition` | `while` |
| `while loop at L:C hit its cap of N iterations` | `while` |
| `M takes one item`, `(index, value)`, `no arguments`, `(key, value)`, `one key` | the methods that also run in place |
| `set needs an Int index` | `set` |
| `only list items can be assigned with [i], not items of V` | `xs[i] = v` |
| `an index must be an Int` | `xs[i] = v` |
| `let pattern doesn't match V`, `var`, `for` | patterns |
| `expect S has nothing to compare with. Its value is ...` | `expect` |
| `expect S failed` and a diff | `expect a == b` |
| `expect S failed: it is false`, with both sides for a comparison | `expect` |
| `'!' needs a Bool` | `!` |
| `no arm matched V` | `match` |
| `if needs a Bool condition` | `if` |
| `a list index must be an Int, got V` | `xs[i]` |
| `Strings can't be indexed; ...`, `Dicts can't be indexed; ...`, `tuples can't be indexed; ...`, `V can't be indexed` | `x[i]` |
| `? needs a Result or an Option, got V` | `?` |
| `'OP' needs Bool operands, got V` | `&&`, `\|\|`, either side |
| `integer overflow in X OP Y` | `+ - * / %` |
| `division by zero` | `/`, `%` |
| `can't apply 'OP' to A and B` | all other operands |
| `T has no field 'N'; its fields are ...` | a field of a record |
| `a N-tuple has no field .M` | a field of a tuple |
| `V has no field 'N'` | a field of anything else |
| `functions take positional arguments; drop the labels` | a call |
| `expected N argument(s), got M` | a call |
| `recursion is deeper than 100000 calls` | a call |
| `N takes K value(s)` | a case |
| `V is not a function` | a call |
| `M takes one argument`, `no arguments`, `two arguments` | methods |
| `slice takes (from, to) Ints` | `slice` |
| `M's function must return a Bool` | `filter`, `any`, `all` |
| `then takes effects like http.get(url, on: action), not V` | `then` |
| `with takes labeled values: T.with(field: value)` | `with` |
| `T has no field 'L'` | `with` |
| `sum needs a list of Ints`, `integer overflow in sum` | `sum` |
| `at needs an Int index` | `at` |
| `join takes a String separator`, `join needs a list of Strings, found V` | `join` |
| `decode_utf8 needs a list of bytes, Ints from 0 to 255, found V` | `decode_utf8` |
| `or works on an Option or a Result, not V`, `or_err turns an Option into a Result, not V` | `or`, `or_err` |
| `V has no method 'M'` | methods |
| `can't sort: A and B don't compare` | `sort`, `sort_by` |

These can't be reached through `kite test`, because the checker refuses the program first: `unknown name`, on reading and on assigning, `unknown type`, a missing or extra field in a record literal, `is not a var`, `can't assign to ... inside a lambda`, `break and continue only work inside a loop`, in the interpreter and in the runner, `return or ? left the test early`, and `expect S needs a Bool, got V`. The parser makes an `expect` of that kind only from comparisons, `&&`, `||` and `!`, which give a Bool or fail before. `internal error: a lambda outlived the scope it was made in` can't be reached at all. The interpreter in Kite leaves them out.

Errors of the driver:

| What | Output | Status |
|---|---|---|
| wrong usage, such as an unknown flag, a flag without its number or a negative number | the driver's usage, on stderr, as for its other commands. Swift prints its own on stdout | 2 |
| `--record` or `--max-update-steps` | one sentence on stderr | 2 |
| a file that uses app cores | one sentence on stderr | 2 |
| a file that can't be read, doesn't parse or has diagnostics | what `kite test` prints, as text or JSON | 1 |
| a test fails | the report | 1 |
| the interpreter itself traps | the trap, on stderr | 3 |

## Differences from the Swift interpreter

Allowed, and there are no others:

- Strings count, split and slice by code point. `lower()` and `is_alnum()` know only ASCII. Strings compare by bytes, also as keys.
- Where the memory budget ends, as above.
- `with` with two unknown labels names the first.
- Past the 1 GB stack, Swift crashes.

Two more are in Swift's interpreter and not in the language. `--max-steps 9223372036854775807` crashed it, because a sum didn't fit an Int. This change fixes that, and `expect-check.sh` pins it. With `--max-items` near that number and a range of that size, Swift still crashes, where the interpreter in Kite says that the test needs more memory. No useful limit gets near it, so this change leaves it.

The runtime holds at most 1,000,000,000 items in one value. If `--max-items` and `--max-memory` both allow more, which takes 48 GB, the interpreter in Kite reports a range, a sum or a `join` of that size as more memory than the limit. Swift tries to build it. Growing a list past that size one item at a time traps.

## Names

Cases start with `val_` for values and `do_` for the work that a walk has left. Functions start with `run_`, except the dump `dump_tests`. `namecheck.py` gets both.

## Known traps

- `unsampledItems` and `lastLoc` in Swift live longer than a test. A step error in a test that calls nothing is reported at a place in an earlier test.
- `checkSize` moves `lastLoc` when a value has 16,384 items or more, and `allocated` when the count passes 65,536. A later step error shows that place.
- `assert` starts three more expressions after both sides are done.
- A list literal counts its items only when it has more than 64.
- `x = x.append(1)` skips the steps for the call, the field and the name.
- `for` puts the names of its pattern and the body's in one scope.
- A callee is evaluated, and its field looked up, before its arguments. `x = x.append(v)` evaluates `v` first and then reads `x`, which `v` may have assigned.
- `x[i] = v` evaluates the indexes, then `v`, and then reads `x`.
- A record literal evaluates its fields in the order of the type.
- `append`, `set`, `drop_last`, `remove`, `add` and `then` ignore labeled arguments.
- The parameters of a lambda can repeat, and the last one counts.
- `f.x` on a record finds a field before a method.
- A `break` in the condition of a `while` belongs to the loop around it.
- The sort has to compare the same pairs in the same order as Swift's, because the error names the first pair that doesn't compare.
- Dictionary order in Swift: `named` in `with` is the only place where it reaches the output. `counts` in `printText` is read through `order`, and `equal` on Dicts only asks whether all entries match.

## Checks

`tools/testcheck.py` runs `kite test` from the Swift build and from the driver, and compares stdout, stderr and status. Only the time is left out.

- **Files.** Every tracked `.kite` file and the joined compiler, with 11 sets of flags. Files that use app cores have to be refused with the sentence. How many are refused is pinned. Their other tests, 273 of them, run too, from a copy in which the lines of the tests with an app core are empty.
- **Errors.** A source for each row of the first table, with its message and place written out in `tools/testcases.py`. The tool reads the messages out of `Interpreter.swift`, and fails when one has no source and isn't on the list of those that can't be reached or belong to app cores. A message that several operators or methods share has a source for each.
- **Steps.** Programs whose number of steps was found with Swift and is pinned. Both builds pass with that number and fail with one less.
- **Items and recursion.** Just under and just over each limit.
- **Memory.** The rule: pinned sources on both sides of the limit, garbage that must not count, a value in many places, and tests after the one that failed.
- **The language.** `fixtures/interpreter.kite` has 435 tests of values, methods, scopes, shadowing, late declarations and shared variables. Most fail, so that the report shows the value. It is one of the files above, and `program-check.sh` compares its report with the compiled program's.
- **Sharing.** A value that holds the one before it twice, 200 levels deep, and a grid of one shared row pass with `--max-memory 32`.
- **Growth.** Eight loops that change a variable in place: `append`, also while a lambda holds the variable, `drop_last`, `xs[i] = v`, `xs[i][j] = v`, a Dict, a Set, and a DP loop. The CPU time for 80,000 rounds has to stay under 24 times that for 10,000. In step with the size it's 8, with the square 64.
- **Random programs.** Those of `randomcheck.py` without the app core, also with step and item budgets set at random so that tests stop in the middle.
- **Three ways.** Those programs without budgets, compiled by `emit-program`, give the same report.
- **Inside Swift.** The Swift interpreter runs `dump_tests` on five small sources with three sets of budgets, in both forms.
- **Sanitizers.** The fixtures, the errors, the steps and the refusals, with leak detection on Linux. Failing tests leave nothing behind, because a guest trap is no host trap.

`seed-check.sh` runs `kite test` from the seed on the same programs that it compiles, and compares the two reports. It also runs `algocheck.py` through it.

## Checked

On Linux arm64 with 20 cores. "CI" below has the runs on GitHub's machines.

**Speed.** The best of five runs of `kite test --quiet`, one at a time. The Kite build is `./build.sh` with GCC 13.

| File | Swift | Kite | |
|---|---|---|---|
| `algocheck.py`, 1,959 tests | 88 ms | 348 ms | 3.9x |
| `examples/algorithms.kite` | 8 ms | 33 ms | 3.9x |
| `fixtures/programs.kite` | 665 ms | 2,191 ms | 3.3x |
| `fixtures/interpreter.kite` | 256 ms | 521 ms | 2.0x |
| `fixtures/limits.kite` | 3,364 ms | 5,881 ms | 1.7x |
| the compiler's 53 tests | 595 ms | 2,359 ms | 4.0x |

About 100 ms of the first row is lexing, parsing and checking. `gprof` and `gcov` show no single place to fix in the rest. The 355,000 steps take about 22 million calls of the runtime, spread over the whole loop. `k_binary` has a quarter of the time, and its largest user is the comparison of names when a variable is looked up, with 9% of the calls.

**Update in place.** Milliseconds for a loop of N rounds in the Kite build:

| Loop | 10,000 | 20,000 | 40,000 | 80,000 |
|---|---|---|---|---|
| `xs = xs.append(i)` | 20 | 38 | 78 | 150 |
| `xs[i] = v`, on two lists | 71 | 111 | 225 | 463 |
| `g[i][j] = v` | 41 | 101 | 160 | 326 |
| `d = d.set(i, i)` | 28 | 56 | 112 | 233 |
| `s = s.add(i)` | 38 | 48 | 108 | 191 |
| a DP loop | 132 | 214 | 423 | 859 |

Removing the first key of a Dict again and again takes time with the square of the size, in both builds.

**Random programs.** 40 programs with 9,600 tests gave the same report in both interpreters and compiled, and in both interpreters with 200 random small budgets. `bootstrap-check.sh` runs 6 of them.

**Each check broken once.** Each line is one change to `compiler/interpreter.kite` in a clone. All of them compile. `./bootstrap-check.sh interpreter`, which then had all the groups of the interpreter, exited with 1 for each, and the groups of `testcheck.py` in the last column failed when run by themselves.

| Change | Fails |
|---|---|
| `<=` gives `<` | files |
| `max` gives the smaller | files, random |
| another text for `while needs a Bool condition` | errors, files |
| `?` fails at the place of the last call | errors, files |
| a lambda copies a `var` | memory, files |
| `!` takes two steps | steps, files, random |
| `append` allows one item too many | limits, files, random |
| one more call is allowed | limits, files |
| `append` copies the list | growth, 58 times as long for 8 times the rounds |
| `set` moves a key that is there to the end | files |
| the smallest group first | files, random |
| `line` in the JSON has the column | refusals, files, random |
| a failed test exits with 0 | all seven |
| twice the memory | memory |
| no new seed | `seed-check.sh` exits with 1 |

**What the checks don't cover.** Text that isn't ASCII in the methods of Strings, where the builds differ on purpose. The exact size at which Swift's memory budget ends. Values nested deeper than a test can build in 10,000,000 steps. Windows, and 32-bit machines, which the runtime doesn't support.

## CI

Pull request 12 at commit `19015c7`. All 18 jobs passed, and the longest took 5m46s. "Before" is the pull request below it, where `front` was one job of 9m41s on Linux.

| Job | Before | Now |
|---|---|---|
| Linux lexer and parser, plain / with sanitizers | in `front` | 4m33s / 5m41s |
| Linux checker, plain / with sanitizers | in `front` | 3m15s / 4m03s |
| Linux emitter, plain / with sanitizers | 6m31s as one job | 3m47s / 5m14s |
| Linux interpreter, with files 3 / with sanitizers | | 5m15s / 4m42s |
| Linux interpreter, files 1 / files 2 | | 3m36s / 4m16s |
| Linux programs | 4m00s | 5m46s |
| Linux seed, no Swift, GCC / Clang | 1m47s / 1m18s | 2m26s / 1m54s |
| macOS lexer, parser and checker | 4m07s | 4m53s |
| macOS emitter / interpreter | 2m20s / | 2m44s / 3m26s |
| macOS programs / seed | 1m52s / 20s | 1m46s / 26s |

The first run had one job for the interpreter and one for the lexer and the checker, and they took 14m03s and 8m49s on Linux. The comparison of whole files alone needs 459 seconds of processor time on the machine of the table above, because seven of the eleven sets of flags run every test of the heavy fixtures. So the sets of flags are split between three parts, and a run without a sanitized part doesn't build the driver with sanitizers.

The logs of the Linux jobs together have the same 77 summary lines of `bootstrap-check.sh` as a full run on one machine, apart from sizes of C, which has paths in it. The two seed jobs on Linux searched the container for Swift and found none, and ran `kite test` on 8 programs with 544 tests and on the 789 of `algocheck.py`.

## Code review

gpt-6.2-sol reviewed the change in three rounds with `sol-loop`. It approved it in the second, and the fixes and the split of the checks after that in the third.

- Counting the memory moved the place that the next failure reported. Fixed, with a test.
- A range, sum or `join` of more than 1,000,000,000 items, under limits that allow it, trapped in the runtime. It's a failure of the test now.
- The check skipped files that the interpreter refuses without saying how many. It pins 15 files and their 273 other tests now.
- Removing the first key of a Dict is quadratic. Not changed. It's the same in Swift, where it takes longer, and in compiled programs, which share the runtime.
- A `join` that fails for its arguments could report the memory instead. Round 2 found it, as a nit. Fixed, with two tests.
- Checks that run side by side could overwrite the inputs that they save when they fail. Round 3 found it, as a nit. Fixed after that round, by naming the files after the process.

## Not in this change

- App cores, their budget, `--record` and `watch`.
- Deleting Swift sources.
- Faster code in the runtime or the emitter.
- A type checker.
