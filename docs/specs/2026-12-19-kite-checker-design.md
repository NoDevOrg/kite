# The checker in Kite

## Why

The aim is a Kite that builds with only a C compiler. The [lexer](2026-12-19-kite-lexer-design.md) and the [parser](2026-12-19-kite-parser-design.md) are written in Kite. This change adds the third part, the checker, and requires it to print what `kite check` prints. The emitter comes next and will only see programs that passed this checker.

## What exists

- `Checker.swift` walks the tree and collects diagnostics. `main.swift` merges the prelude into the program first, and prints the diagnostics as text or as JSON.
- `compiler/parser.kite` has the tree, and `parse(source)`.
- `compiler/main.c` runs `dump-tokens` and `dump-ast`.
- Every `.kite` file in the repository checks clean, so comparing those says little. The comparison needs programs with errors.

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

## The item limit

The driver's limit of 20,000,000 items in one value holds for the checker too. The output can be much longer than the source: 500 empty literals of a type with 500 fields give 250,000 diagnostics and 30 MB of JSON. The Kite checker traps on that and the driver exits with 3. Swift prints it.

## Checks

`tools/diagcheck.py` compares the compiled checker with `kite check`, in text and in JSON, on stdout, stderr and exit status. It also requires the two forms of the Swift output to say the same.

- **Ties.** `kite check` alone, many times on inputs whose suggestions tie, against answers that are written out.
- **Files.** Every tracked `.kite` file and the joined compiler.
- **Errors.** For each place in `Checker.swift` that calls `report` or `checkBinding`, sources that reach it, with the position and the message written out. The tool finds the places in `Checker.swift` and fails when one has no source. Also lexing and parsing errors, several errors in one file, and an unreadable file.
- **JSON.** Every byte in a message, in UTF-8 of each length, invalid UTF-8, and paths with quotes, backslashes and non-ASCII letters.
- **Matches.** Pattern sets over types of several shapes, many matches to a file. The checkers have to agree on every set. On the well-typed sets an oracle in Python checks the Swift answer too. It lists the values of the type down to one level below the patterns, with the numbers and strings that the patterns name and one more. It requires that the checker reports something exactly when some value has no arm, and that no arm matches any value a reported one stands for. Without numbers, strings and recursion, and with fewer than eight values reported, they have to add up to every value without an arm.
- **Random edits of programs.** Renamed uses, deleted, copied and moved declarations, statements and arms, replaced patterns, `let` against `var`, assignments, shadowed cases. The line counts each diagnostic and the group fails if one is never reached.
- **Random edits of tokens.** The edits of `parsecheck.py` that parse.
- **Nesting and limits.** What "Deep input" says, long output below the item limit, and a trap above it.
- **The interpreter.** Both functions on every tracked file, the joined compiler and the pinned errors.
- **Sanitizers.** Files, errors, matches and random edits, with leak detection on Linux.
- **Names.** `tools/namecheck.py` with three parts.

## Not in this change

- The emitter in Kite.
- Any use of the Kite checker by the `kite` command.
- Type checking, and any new diagnostic.
- The flags that `kite check` ignores, and paths that aren't UTF-8.
