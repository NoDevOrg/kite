# The typed compiler in Kite

## Why

`kite emit-c`, `emit-header`, `emit-swift` and `emit-ts` are the last commands that need the Swift build. This change writes them in Kite, as the sixth part of `compiler/`, so that a C compiler is enough for every command. Swift stays as the reference, and nothing it prints changes.

## What exists

- `Compiler.swift` checks the types of pure functions and lowers their bodies to C expressions.
- `Layout.swift` has the types that cross into C, the order of struct fields and arguments, the signatures and the C exports.
- `Bindings.swift` prints the wrappers in Swift and TypeScript.
- `compiler-check.sh`, `binding-check.sh`, `arithmetic-check.sh`, `fold-check.sh` and `rules-check.sh` run the Swift-built `kite` and call the result from C, Swift and Node. `examples/apps` generates its bindings through `examples/apps/generate.sh`.
- The seed-built `kite` prints one line and exits with 2 for the four commands.

## Decisions

1. **One new part, `compiler/typed.kite`, after the interpreter (coordinator).** Its enum cases start with `ty_` and its functions with `typed_`. The entry points are `dump_c`, `dump_header`, `dump_swift` and `dump_ts`, each from a path and a source to a `Result<String, String>`, as the other dumps.
2. **The output of the Swift build doesn't change, and no Swift source goes away (coordinator).**
3. **No language change (coordinator).** None was needed.
4. **A list of work and no recursion (my call).** As in the other parts. `typed_function` is one loop that holds the state, and `typed_expr` turns an expression into steps. A chain of 100,000 operators is deeper than calls can nest.
5. **Code is a tree of texts until the end (my call).** A `match` writes the type of its subject in front of the subject's code, so the text can't be written in the order of the walk. Swift builds a new String at each level. `TypedCode` joins them once, so the work grows with the size of the output.
6. **Messages that can't appear are left out (my call).** The checker runs first and rejects the sources that would reach them. The table below has the reason for each, and `tools/typedcheck.py` fails when Swift has a message that is neither pinned nor in that list.
7. **The five scripts take `KITE` and `--no-swift` (coordinator for either build, my call for the form).** `typed-check.sh` runs all five. `--no-swift` leaves out the callers that are written in Swift. C, TypeScript and WebAssembly stay.
8. **The sources that the scripts compile move to `fixtures/typed/` (my call).** The scripts, `seed-check.sh` and `typedcheck.py` then read the same files.
9. **`seed-check.sh` checks the four commands with only a C compiler and a shell (my call for the split).** It runs `compiler-check.sh`, which calls compiled code from C, pins the `cksum` of 20 outputs and compiles the C among them. Node and Zig come from mise, so the Linux seed jobs install mise after `seed-check.sh` has finished, build `kite` from the seed again and run `typed-check.sh --no-swift` with it.
10. **Nothing is printed before everything is checked (from the review).** The wrappers of one function can be thousands of times as long as the source, and an error in a later function has to win over the item limit. Only the text that the command prints is made.

## Order

The first error wins, so the Kite code has to look at everything in the order of the Swift code.

1. The lexer and the parser, then the checker's first diagnostic in the order of the file.
2. The layout: the enums in order, with the name, the type parameters, emptiness, and for each case its number of values, a clash with a built-in and the type of its value. Then every `Option` and `Result` in signatures and then in fields. Then the records and their fields, and last the nesting.
3. A file without a function.
4. The signatures in order: a parameter twice, the result, the parameters, and the rules for lists.
5. The bodies in order. The type of a result is checked after its body.
6. Recursion. The walk starts at each function in order and follows the callees by name.

Inside a body, these are easy to get wrong:

- An `if` without `else` fails before its condition is looked at. An operator fails after both its sides.
- The number of a `match` is given after its subject and before its arms. The number of an addition is given after both sides. The number of a `fold` is given after its list and its seed.
- The pattern of an arm is checked after the body of the arm before it, and so is whether that body is a list. An `if` checks for a list after both its branches.
- The fields of a record literal are compiled in the order of the declaration, and each is checked before the next. Whether the record is flat and has every field once comes before all of them.
- A call checks the number and the labels of its arguments first, then each argument as soon as it is compiled. A `fold` checks its list, the shape of its arguments and their names before the seed.
- A subtraction and a minus sign count as additions. The three counters start at 0 in each function.
- The result of a function and the parameters of a call give the expected type, which blocks, branches and arms pass on. The value in a case, a field, an operand, a subject, a seed and the body of a `fold` get none.
- A name is first a local, then a case, then a parameter.
- A block has no place of its own, so its error is at the place of what is around it.

Swift's sets and dictionaries have another order in every process. They only matter where something goes through them in order, and nothing does. `seen`, `names` and `recordNames` only answer whether something is in them. `calls` is sorted before the walk. `tags.values` is only counted, and `snapshots` is only looked up and counted. So the output doesn't depend on them, and the `runs` group checks that.

## Messages that can't appear

| Message | Why |
|---|---|
| `missing field T.a` | the checker reports a missing or an unknown field first |
| `incomplete match` | every pattern that gets this far fits the type of the subject, and the checker has made sure that they cover it |
| `wildcard must be last` | the checker reports an arm that matches everything and isn't the last |
| the line without a place, for an error that isn't a `KiteError` | nothing that `compile` calls throws one |

## Where the two builds differ

As for the other commands:

- Wrong usage exits with 2 and prints usage on stderr. Each build prints its own.
- The driver's limit of 20,000,000 items holds for the source, the output and every text in between. The Kite code traps over it, and the driver exits with 3.
- Code that nests deeper than 100,000 calls can follow stops the parser.
- The driver reads anything that `fopen` can read, and Swift only regular files. Swift also repairs a path that isn't UTF-8 before it opens the file, and the driver opens the path as given.
- When stdout can't be written, the driver exits with 3 and Swift with 0.
- Swift crashes on an expression that is too deep for its stack of 1 GB, such as a sum of 2,250,000 numbers. The Kite code goes through it.

## Checks

`tools/typedcheck.py` runs both builds on each input with all four commands and compares stdout, stderr and the exit status.

- **Files.** Every tracked `.kite` file and the joined compiler. Then every function of those files by itself, with the types and enums of its file and the functions it calls, because a file stops at its first error. The group says how many of them compile and how many get past the checker.
- **Scripts.** Every source that the five scripts compile or reject, read from the scripts and from `fixtures/typed/`.
- **Limits.** A source of 1.5 KB whose C is over the item limit, with an error in a later function.
- **Errors.** At least one source for each place in the three Swift files that throws, with the place and the message written out.
- **Runs.** Swift's output is the same in 20 runs.
- **Nesting.** Deep and long sources.
- **Random programs.** Typed programs with every construct, all of which have to compile. The same programs with one part replaced by something of another type or shape, most of which are rejected.
- **Edits.** Random edits of tokens in the sources that compile.
- **The interpreter.** `kite test` runs the four entry points on the pinned sources.
- **Sanitizers.** Scripts, errors and random programs, with leak detection on Linux.

The parts' own tests, the names, the fixed point and the Swift direction of the seed come with the existing scripts.

## Not in this change

- Deleting Swift sources, or building the example apps without Swift in CI.
- Any new feature of the typed mode.
- A change to the seed's C beyond the new part.
