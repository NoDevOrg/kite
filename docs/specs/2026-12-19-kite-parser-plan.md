# The parser in Kite: plan

Goal: the compiled `compiler/parser.kite` prints the same bytes and exits with the same status as `kite dump-ast`, on every `.kite` file in the repository, on files that fail to parse, and on random edits of tokens. The design is in [2026-12-19-kite-parser-design.md](2026-12-19-kite-parser-design.md).

## Architecture

`cat compiler/lexer.kite compiler/parser.kite` is one program. Every parsing function takes the parser, which holds the source bytes and the tokens and never changes, and an index into the tokens. It returns `Result<(node, index after it), SourceError>`. `compiler/main.c` picks `dump_tokens` or `dump_ast` by its first argument.

## Constraints

- No change to the language, to the typed modes or to `ProgramCompiler.swift`.
- `trials/` is read and never written. `examples/apps/`, `apps-check.sh` and its workflow belong to another change.
- The conventions in the lexer's design bind `parser.kite`.
- The scripts run on macOS's bash 3.2 and on Linux.

## Review focus

Every field of `AST.swift` in the dump, the order in which errors are found, the split of an `expect`, caps that could be too small, and checks that can't fail.

## Changes from review

A different model, gpt-6.3-astra, reviewed the spec and plan against the source. This section wins over the tasks below.

Accepted:

- Eight of the 34 calls of `expect("T")` can't fail, because the code before each has looked at the same token. `parsecheck.py` names them, and requires a source for every other place. Some calls of `ident()` can fail only on a keyword, so each place gets the kinds of token that can reach it.
- The split of an `expect` has to be the operator that was parsed and also be outside any bracket, so that `expect (a == b)` stays an assertion. `expect-check.sh` pins an `if`, a `match` and a chain, and the edges have lambdas and parentheses.
- Chains don't nest calls, so they are a separate group that never traps.
- The design says which operations check the item limit, and promises nothing about memory. The calls from C also cover a limit of 0 and `range`.
- `in_interpreter` removes the tests from each part before it joins them. The tests of the lexer stand in the middle of the joined file.
- Only a pattern may have a name that starts with a case prefix, and only if it is a declared case.
- A `;` is one of the edge inputs. `REFERENCE.md` said that newlines separate statements, which was never required.
- The design states the newline, the spelling of a Bool and the ends of a range in the dump.

Declined: nothing.

Two things in the tasks changed for another reason. The interpreter needed no larger budgets. Tasks 4 and 5 became one commit, because the driver's new commands change the calls in both tools.

## Tasks

Each ends in a commit. Tests come with the code they test.

### 1. Two bugs in the Swift parser

Files: `Sources/kite/Parser.swift`, `expect-check.sh`.

A failing `expect` with an `==` in its right side, recorded, has to keep the rest of the line. An oversized number in a pattern has to fail `kite check` at the number. Both fail before the change.

### 2. The reference dump

Files: `Sources/kite/AstDump.swift`, `Sources/kite/TokenDump.swift`, `Sources/kite/main.swift`.

`dump-ast` next to `dump-tokens`, with the same argument check.

### 3. The item limit

Files: `runtime/kite.h`, `runtime/kite.c`, `fixtures/calls.c`, `fixtures/calls.kite`, `bootstrap-check.sh`.

`k_set_max_items`. `calls.c` lowers the limit, sees a call trap with the number in the message, sees that a limit out of range changes nothing, raises it and sees the same call return.

### 4. The parser and the driver

Files: `compiler/parser.kite`, `compiler/main.c`, `tools/lexcheck.py`, `bootstrap-check.sh`.

The driver takes `dump-tokens <file>` or `dump-ast <file>`. The own tests cover each kind of node, the place of each kind of error, and the dump. The script runs the tests from the joined file in both.

`lexcheck.py` learns the driver's command. Its limits group uses sources over 20,000,000 items: a source over the limit, a string that repairs grow over it, and a dump over it.

### 5. The comparison

Files: `tools/parsecheck.py`, `bootstrap-check.sh`.

The groups of the design. Every error in its table has an owner here: the tool holds a list of (source, place, message), with one entry or more for each failing place in `Parser.swift`:

- each call of `expect("T")`: after a tuple type and type arguments, after type parameters, a type's braces and colon, an enum's braces and its payloads' `)`, a function's `(`, `:`, `)`, `->` and body, the `=` of `let` and `var`, `in`, `]` after an index, `)` after arguments, after a lambda, a parenthesis, a tuple and a list, a record's colon and braces, a match's braces and arrow, the `=` of `if let`, the pattern's two `)`, and the `{` of each block;
- each call of `ident()` and `typeName()`, with a keyword, a symbol, a string and the end of the file;
- every other `throw`, with each operator of message 8, a target that spans lines, a target with invalid UTF-8, and the two forms of `NAME` in message 9;
- each of these at the end of the file where the parser can get there.

Edge inputs for each rule under "Syntax rules" in `REFERENCE.md`:

| Rule | Parser.swift | Inputs |
|---|---|---|
| newlines separate statements | `parseBlock`, `parseStmt` | several statements on one line, and a blank line between two |
| comments | the lexer | a comment between every two tokens of an expression, and inside a tuple type |
| `(` and `[` on the same line | `parsePostfix` | each on the next line after a name, a call, a string, a `}`, and after a comment |
| a line that starts with `.` | `parsePostfix` | a chain over lines, and `?` on the next line |
| a binary operator on the next line | `parseBinary` | each operator at the end of a line and at the start of one |
| a line that starts with `-` | `parseBinary`, `parseStmt` | after a name, an `if`, a `match`, a `}` of a record, a `for` and a `while` |
| no `+=` | `parseStmt` | errors 8, and `x++` |

And `expect` with every operator at its top, with `==` inside parentheses, lists, blocks, lambdas and `if`, with a chain of `==`, at two depths of indentation with tabs, and after other code on its line. Lambdas with one name, several, `_`, a block body, and nested. `if let` with each pattern and `else if let`. Patterns nested three deep. Tuples, parentheses and `t.0.1`. Records against blocks after `if`, `match` and `for`. Commas, newlines and trailing commas in types, enums, records, arms, arguments, lists and parameters.

### 6. Names

Files: `tools/namecheck.py`, `bootstrap-check.sh`.

For each part: the prefixes of its cases and functions, no declaration that the prelude or an earlier part has, and no field, parameter, variable or pattern name that starts with a case prefix unless it is a declared case. And `kite check` on each prefix of the parts.

### 7. Break each check once

In a copy of the repository: swap two levels of precedence, let `(` start a call on the next line, let `-` at the start of a line start a statement, move `insert_at` by one, move one place, change one message, drop a field from the Kite dump, break the naming scheme, remove the raised limit, and change the file count. `bootstrap-check.sh` has to exit 1 each time and the break has to compile. Record the results in the design under "Checked", with the larger random runs and the nesting each parser reaches.

### 8. Documentation

`README.md`, `REFERENCE.md`, `CONTRIBUTING.md` and the corrections in the lexer's design. Run every command shown.

### 9. Review and PR

`sol-loop` on the diff from `origin/kite-lexer`, then a PR with that base. Read both CI logs for the summary lines.
