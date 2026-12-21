# The checker in Kite

> Since [the deletion of Swift](2026-12-20-delete-swift-design.md), the Swift sources this design names are gone, and the checks compare with pins in `fixtures/pins/` instead.

## Why

The aim is a Kite that builds with only a C compiler. The [lexer](2026-12-19-kite-lexer-design.md) and the [parser](2026-12-19-kite-parser-design.md) are written in Kite. This change adds the third part, the checker, and requires it to print what `kite check` prints. The emitter comes next and will only see programs that passed this checker.

## What exists

- `Checker.swift` walks the tree and collects diagnostics. `main.swift` merges the prelude into the program first, and prints the diagnostics as text or as JSON.
- `compiler/parser.kite` has the tree, and `parse(source)`.
- `compiler/main.c` runs `dump-tokens` and `dump-ast`.
- Every `.kite` file in the repository that is a whole program checks clean, so comparing those says little. The comparison needs programs with errors. Two files in `trials/` and the later parts of the compiler continue another file, and have errors alone.

## Decisions

1. **No language changes, no type checking, no budgets in compiled programs, the typed modes stay as they are (coordinator).**
2. **The Swift checker is the reference (coordinator).** Its output depended on hash order in five places, which this change fixes first. See "Order".
3. **The Kite checker prints both forms of `kite check` (coordinator).** `fn dump_diagnostics(path: String, source: String) -> Result<String, String>` gives the text and `fn dump_diagnostics_json(path: String, source: String) -> Result<String, String>` the JSON. `ok` means no diagnostics, so the driver exits with 0. `err` holds the same kind of output with one or more diagnostics, and the driver exits with 1. A lexing or parsing error is one diagnostic.
4. **The driver prints the time (my call).** A pure function can't read a clock. The text of a checked program ends in `N error(s) in `, with no newline, and the driver adds `X ms` and the newline. A lexing or parsing error has no summary line, as in Swift. The comparison requires the summary line to be the last one on both sides and in the same format, and removes only its number.
5. **The driver's commands are `check <file>` and `check <file> --json` (my call).** `kite check` also accepts the flags of `kite test` and ignores them. The driver refuses them.
6. **A file that can't be read is a diagnostic too (my call).** In the JSON form the driver asks `check_unreadable(path)` for it, so that C doesn't have to escape JSON.
7. **The walk keeps its own stack (coordinator for the requirement).** Expressions, statements, patterns and the search for missing cases all use a list of what is still to do. No function in `checker.kite` calls itself, so the depth of a tree never stops the checker.
8. **A scope is one Dict (my call).** Swift has three sets. They are always disjoint in effect: a name is a `let`, a `var` that can be assigned, or a `var` from outside the lambda. The Dict maps a name to 0 for a `let` and to the number of lambdas around it, plus one, for a `var`. A `var` can be assigned where that number is the current one. Entering a lambda adds one to the current number and copies nothing.
9. **Diagnostics are `SourceError`s (my call).** The type has the same three fields as Swift's `Diagnostic`.
10. **The emitter's entry points (my call).** `check_load(source)` parses a file and merges the prelude, and `check(program, size)` returns the diagnostics. `size` is the number of bytes in the source, which caps the loops. No token adds more than three items to the walk: a `-` at the start of a statement adds an operator, a 0 and the rest of its block.

## The diagnostics

`~` marks a message that can end in `; did you mean 'x'?`.

| # | Message | Place | When |
|---|---|---|---|
| 1 | `type 'T' is declared twice` | the `type` | an earlier `type`, or the prelude, has the name. The later fields count from then on |
| 2 | `enum 'E' is declared twice` | the `enum` | the same for an `enum`. The later cases count from then on |
| 3 | `case 'c' is already declared in E; case names are global` | the case | any enum has the case already, this one included. The first declaration counts |
| 4 | `'f' is already declared` | the `fn` | a built-in, a case or an earlier function has the name |
| 5 | `'x' is a case name; pick another name for this variable` | the `fn`, `let`, `var` or lambda | a parameter, or the whole pattern of a `let` or `var`, is a case's name |
| 6 | `let needs a pattern that always matches; use match for the others`, and the same with `var` | the statement | the pattern can fail, and isn't a bare case name |
| 7 | `can't assign to 'x' inside a lambda; a lambda can read outer vars but not change them` | the statement | `x` is a `var` from outside the lambda |
| 8 | `'x' is not a var; declare it with var to assign it` | the statement | `x` is a `let`, a parameter or a global |
| 9 | `unknown name 'x'` ~ | the statement | an assignment to a name that isn't there. It suggests a `var` |
| 10 | `for needs a pattern that always matches` | the `for` | the pattern can fail, or is a bare case name |
| 11 | `break and continue only work inside a for or while loop` | the statement | no loop in the same function or lambda |
| 12 | `return only works inside a function` | the statement | it is in a test, outside any lambda |
| 13 | `unknown name 'x'` ~ | the name | it is neither in scope nor global. It suggests either |
| 14 | `T is missing field 'f'` | the record's type | one for each declared field that isn't given, in declared order |
| 15 | `T has no field 'f'` ~ | the record's type | one for each given field that isn't declared, in the order given, after 14 |
| 16 | `unknown type 'T'` ~ | the record's type | |
| 17 | `this arm matches everything, so the arms after it never run` ~ | the pattern, or the `match` when the pattern is `_` | an arm before the last always matches. It suggests a case when the pattern is a name |
| 18 | `match does not handle V, V` | the `match` | up to eight values that no arm matches |
| 19 | `this pattern always matches, so write let instead of if let` | the `if` | |
| 20 | `? only works inside a function, where it can return early` | the `?` | it is in a test, outside any lambda |
| 21 | `c carries N value(s) but the pattern has M` | the pattern | |
| 22 | `unknown case 'c'` ~ | the pattern | a pattern `c(...)` with no such case |

`Checker.swift` also calls `checkBinding` for the names a `for` binds. That can't report anything, because the names a pattern binds never include a case.

The diagnostics come out by line and column. Those that share a place are a `fn` and its parameters, the fields of one record, the parameters of one lambda, and the `_` arms of one `match`. They keep the order in the table: 4 before 5, 14 before 15, and arms, parameters and fields in source order. So the order in which the two checkers visit the tree doesn't show.

The prelude's own places, lines 1 to 3, never show. Only its names matter, and a user's declaration that clashes with it is reported in the user's file.

## Order

Swift's sets and dictionaries have another order in every run. Five suggestions picked the first of the closest names in that order, so a tie gave a different answer from run to run. Now the candidates are sorted first, by their bytes:

| Suggestion | Candidates, in order | Before |
|---|---|---|
| 9 | the `var`s that can be assigned, sorted | a set |
| 13 | the names in scope, sorted, and then the globals, sorted | two sets, the names in scope first |
| 16 | the types, sorted | a dictionary's keys |
| 17 | the cases, sorted | a dictionary's keys |
| 22 | the cases, sorted | a dictionary's keys |
| 15 | the fields as declared | the same. It never varied |

A name in scope still wins over a global at the same distance, as it did before. The closest name wins, and then the first in the table's order. A suggestion is at most two edits away.

Nothing else depended on hash order. Missing cases come from the enum's declared list, and the dictionaries are otherwise only looked up by key. Swift documents `sorted` as stable since 5.8 (SE-0372), so diagnostics at one place already kept their order.

## Missing cases

`uncovered` in `Checker.swift` is the usefulness check from Maranget's "Warnings for pattern matching". Each arm is a row with one pattern. It looks at the first column:

- The first row whose pattern there is a constructor decides the column's type. A constructor is a case, `true`, `false` or a tuple. A name that isn't a case and `_` match anything. A number or a string is neither.
- If that type has a list of constructors, it tries each in declared order, and `false` before `true`. It keeps the rows with that constructor or with a pattern that matches anything, and replaces the first column by the constructor's own. If the arity differs, the new columns are all `_`.
- Otherwise, also when the deciding row names an unknown case, it keeps only the rows whose pattern matches anything and drops the column. The value there prints as `_`.
- With no columns left, the value is missing if there is no row.

A value prints as `c`, `c(a, b)` or `(a, b)`. The search stops at eight values.

The Swift function calls itself for each column. In Kite, `check_missing` keeps the positions it has still to search on a list, with the next constructor to try in each. It finds the same values in the same order, because both search depth first, and the first eight of the parts are the first eight of the whole. A row is a linked list of patterns, so dropping a column or adding a few copies nothing. The path to a position is a linked list of constructors, and a value prints from it in one pass.

Both searches can take time exponential in the number of columns. The Kite loop has a cap of 1,000,000,000,000 rounds. That is out of reach in practice and isn't a proof: the Swift code would still be searching where the Kite code traps, days later.

## JSON

`JSONEncoder` with pretty printing, sorted keys and unescaped slashes prints:

```
[
  {
    "col" : 1,
    "file" : "a.kite",
    "line" : 3,
    "message" : "unknown name 'x'"
  }
]
```

Objects are separated by `,` and a newline. An empty array is `[`, an empty line and `]`. A newline follows the last `]`. In a string, `"` and `\` get a backslash, and bytes 8, 9, 10, 12 and 13 print as `\b`, `\t`, `\n`, `\f` and `\r`. Other bytes below 32 print as `\u00` and two lowercase hex digits. Everything else prints as it is, so do `/`, byte 127, U+2028 and U+2029.

## Deep input

The parser traps on nesting between 11,000 and 100,000 levels and reads chains of any length. The checker adds no limit of its own. The script pins nested constructs at 10,000 levels and chains of 100,000, each with an unknown name at the deepest point, so that a walk that stops early shows. `Checker.swift` calls itself for each level on a 1 GB stack.

By hand, 17 constructs were nested three levels below the deepest that `dump-ast` reads, from 11,106 levels of `if` to 99,985 tuple patterns. Both checkers printed the same for each. `check` calls the parser from two calls further down than `dump-ast` does, so it traps up to two levels earlier, always at a line of the parser. At 40,000 levels the Swift checker still handled all 17. Chains of 1,000,000 gave the same output in both.

## The item limit

The driver's limit of 20,000,000 items in one value holds for the checker too. The output can be much longer than the source: 500 empty literals of a type with 500 fields give 250,000 diagnostics and 30 MB of JSON. The Kite checker traps on that and the driver exits with 3. Swift prints it.

## Checks

`tools/diagcheck.py` compares the compiled checker with `kite check`, in text and in JSON, on stdout, stderr and exit status. It also requires the two forms of the Swift output to say the same.

- **Ties.** `kite check`, 20 times on each of ten inputs whose suggestions tie, against answers that are written out.
- **Files.** Every tracked `.kite` file and the joined compiler.
- **Errors.** For each place in `Checker.swift` that calls `report` or `checkBinding`, sources that reach it, with the position and the message written out. The tool finds the places in `Checker.swift` and fails when one has no source. Also lexing and parsing errors, several errors in one file, and an unreadable file.
- **JSON.** Every byte in a message, in UTF-8 of each length, invalid UTF-8, and paths with quotes, backslashes and non-ASCII letters.
- **Matches.** Pattern sets over types of several shapes, many matches to a file. The checkers have to agree on every set. On the well-typed sets an oracle in Python checks the Swift answer too. It lists the values of the type down to one level below the patterns, with one number and one string that no pattern names. It requires that the checker reports something exactly when some value has no arm, and that no arm matches any value a reported one stands for. When it reports fewer than eight, they have to add up to every value without an arm. A value that has one of the named numbers or strings is left out of the list, because the search never looks at those.
- **Random edits of programs.** Renamed uses, deleted, copied and moved declarations, statements and arms, replaced patterns, `let` against `var`, assignments, shadowed cases. The line counts each diagnostic and the group fails if one is never reached.
- **Random edits of tokens.** The edits of `parsecheck.py` that parse.
- **Nesting and limits.** What "Deep input" says, long output below the item limit, and a trap above it.
- **The interpreter.** Both functions on every tracked file, the joined compiler and the pinned errors.
- **Sanitizers.** Files, errors, matches and random edits, with leak detection on Linux.
- **Names.** `tools/namecheck.py` with three parts.

## Checked

Run on 2026-12-19 on Linux (aarch64, 20 cores) with Swift 6.4.1 and its clang 21. CI runs the same scripts on macOS and on Linux x86-64.

| Check | Result | What it doesn't cover |
|---|---|---|
| Ties | 10 inputs give the written answer in 20 runs each. Before the change, 7 of them gave two or more answers in 20 runs | Ties between names that aren't ASCII, which can't exist |
| Files | 25 files and the joined compiler have no errors, and 4 files that continue another one have the same 246 | |
| Errors | 148 sources print the 255 errors written in `diagcheck.py`, in both forms, from all 24 places that can report. 3 unreadable paths print the same | |
| The labels of those places, by hand | an instrumented copy of `Checker.swift` reported from the place each label names. The call for the names of a `for` never did | |
| JSON | 277 texts and 5 paths print the same | Paths that aren't UTF-8 |
| Matches, seed 1 in the script | all 3,795 small sets and 5,000 random ones agree. 3,111 miss a value and 4,202 don't, as the oracle says. 1,482 mix types | The oracle doesn't check the 1,482, nor the order of the values |
| Matches, seed 11, by hand | 200,000 random sets agree. With the small ones, 72,391 miss a value, 71,684 don't and 59,720 mix types | The same |
| Nesting | 17 constructs, 11 chains and 4 wide inputs print the same | |
| Limits | 90,000 errors give the same JSON, and 30 MB of it traps with status 3 | |
| Random edits of programs, seed 1 in the script | 2,000 agree | |
| Random edits of programs, seed 11, by hand | 40,000 agree. 19,534 have several errors, 7,850 have none and 518 don't parse | Programs unlike the repository's |
| Random edits of tokens, seed 11, by hand | the 12,601 of 100,000 that parse agree | |
| Sanitizers, in the script | files, errors, JSON, 2,000 sets and 500 edits, with leak detection on Linux | The trap over the item limit |
| Sanitizers, by hand | 50,000 sets, 10,000 edits of programs, 20,000 edits of tokens and the nesting group | |
| Interpreter | 29 files, the joined compiler and 292 sources with errors give the same text and JSON under the default budgets. The joined compiler takes between 7 and 8 of the 10 million steps | Sources that aren't valid UTF-8 |
| The checker's own tests | 11 pass in both | |

The programs among the 40,000 that had each diagnostic, a `~` for one with a suggestion:

| Diagnostic | Programs | Diagnostic | Programs | Diagnostic | Programs |
|---|---|---|---|---|---|
| 1 type twice | 218 | 9, 13 unknown name | 11,658 | 16 unknown type ~ | 554 |
| 2 enum twice | 102 | 9, 13 unknown name ~ | 17,185 | 17 arm for everything | 926 |
| 3 case twice | 392 | 10 `for` pattern | 787 | 17 arm for everything ~ | 277 |
| 4 function twice | 1,779 | 11 `break` | 289 | 18 missing case | 4,588 |
| 5 case as a variable | 3,088 | 12 `return` | 212 | 19 `if let` | 288 |
| 6 `let` pattern | 1,354 | 14 missing field | 1,511 | 20 `?` | 172 |
| 6 `var` pattern | 789 | 15 extra field | 387 | 21 number of values | 949 |
| 7 outer `var` | 609 | 15 extra field ~ | 1,100 | 22 unknown case | 883 |
| 8 not a `var` | 1,550 | 16 unknown type | 2,808 | 22 unknown case ~ | 1,661 |

`./check.sh` takes 44 seconds on this machine, and took 80 before the checker. The compiled checker checks the joined sources in 42 ms, and `kite check` in 16.

Each of these was changed once in a copy of the repository. `bootstrap-check.sh` exited 1 every time, and 0 on an unchanged copy. Each changed program compiled. The groups also ran one by one, to see which of them notice. These ran before the change to the time in CI below, so their random edits chose each file equally often.

| Change | What failed |
|---|---|
| The names of a block that stands alone leak out | errors, the interpreter. The random edits didn't find it |
| A lambda can assign an outer `var` | its own tests, errors, random edits, the interpreter |
| A `let` may have a case's name | the same |
| A case may be declared twice | its own tests, errors, matches, both kinds of edits, the interpreter |
| A match may miss one case | its own tests, files, errors, matches, nesting, edits, the interpreter |
| `true` is tried before `false`, which names other values first | its own tests, matches |
| The values inside a missing case trade places | its own tests, errors, matches, random edits, the interpreter |
| Nine missing values instead of eight | errors, matches, nesting, random edits, the interpreter |
| Two diagnostics at one place trade places | its own tests, errors, limits, random edits, the interpreter |
| No sorting by place | its own tests, files, errors, matches, edits, the interpreter |
| `match doesn't handle` instead of `match does not handle` | the same, and nesting |
| A tuple arm that matches everything is reported at the `match` | its own tests, errors, matches, the interpreter |
| No `\f` in JSON | its own tests, JSON, the interpreter |
| The last of two tied suggestions wins | its own tests, ties, files, errors, matches, edits, the interpreter |
| Names in scope and globals are sorted together | ties, files, edits, the interpreter |
| `Checker.swift` doesn't sort the types | ties |
| `none` is missing from the prelude | its own tests, files, errors, matches, edits, the interpreter |
| The driver exits with 0 after an error | every group that has an error, the lexer's too |
| The JSON form returns its errors as `ok` | the same, and the interpreter |
| The walk calls itself for the left side of an operator | nesting |
| The cap of the walk is a third | nesting |
| `Checker.swift` reports from one more place | files, errors, random edits, the interpreter |

### The time in CI

The first run in CI passed, but the Linux job took 12 minutes 11 seconds, over the limit of 10. On a machine held to four cores, `check.sh` took about 250 seconds and left many of them idle. It now takes 154, with every check and every count kept:

- `program-check.sh` and `bootstrap-check.sh` run side by side. So do the plain, the sanitized and the interpreter groups of `bootstrap-check.sh`.
- `program-check.sh` compiles the runtime once for each set of flags, not once for each program. `randomcheck.py` starts first, because it keeps one core busy for most of a minute.
- The random edits of programs choose small files more often, because a large one takes many times as long to check. The same 2,000 and 500 edits run, and the 2,000 still reach every diagnostic. Fewer of them are of the large files.

In copies, a failure in each step that now runs in the background made its script exit 1, and a failure in either script made `check.sh` exit 1.

## Code review

`gpt-6.2-sol` reviewed the diff from `kite-parser` in two rounds and approved it. The driver now uses a monotonic clock, because the wall clock can step back and print a negative time. A comment no longer says that the cap of the search can't be reached. Two things stay. JSON over the item limit traps, as a long tree dump does. And the search isn't pruned, because it does what the Swift one does.

## Found on the way

- The driver didn't free its buffer when a path could be opened and not read, such as a directory. The sanitized error group found it, and the driver now does.
- In a `match` whose first arm with a constructor has a misspelled case, `kite check` also says `match does not handle _`, because that arm decides the type of the column. With the misspelled arm later, it doesn't. Both checkers do this. It is extra output next to the right error, so it stays.
- A parameter called `_` is in scope as a name, so `fn f(_: Int) -> Int { q }` gets `did you mean '_'?`. Both do this too.

## Not in this change

- The emitter in Kite.
- Any use of the Kite checker by the `kite` command.
- Type checking, and any new diagnostic.
- The flags that `kite check` ignores, and paths that aren't UTF-8.
