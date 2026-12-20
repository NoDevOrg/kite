# The parser in Kite

> Since [the deletion of Swift](2026-12-20-delete-swift-design.md), the Swift sources this design names are gone, and the checks compare with pins in `fixtures/pins/` instead.

## Why

The aim is a Kite that builds with only a C compiler. The [lexer](2026-12-19-kite-lexer-design.md) is the first part of the compiler written in Kite. This change adds the second, the parser, and requires it to build the same syntax tree as the Swift parser. The checker and the emitter will read that tree, so its types are the interface between this change and the next two.

## What exists

- `Parser.swift` is a recursive descent parser over the Swift lexer's tokens. It also slices the source for tuple types, for the text of an `expect` and for the message about `+=`.
- `AST.swift` has the tree. `Checker.swift`, `Interpreter.swift`, `ProgramCompiler.swift` and the typed compiler read it.
- `compiler/lexer.kite` has `lex`, `Token` and `SourceError`.
- `compiler/main.c` calls one fixed function, `dump_tokens`.
- `runtime/kite.c` stops a value that grows over 1,000,000 items. The output for the finished compiler will be longer than that.

## Decisions

1. **No language changes, no type checking, no budgets in compiled programs, the typed modes stay as they are (coordinator).** The parser keeps type annotations and nothing checks them.
2. **The Swift parser is the reference (coordinator).** Two bugs in it are fixed here, because both parsers then agree and a test pins each. See "Bugs in the Swift parser".
3. **`kite dump-ast <file.kite>` (coordinator).** It parses one file without the prelude. An error prints the line that `kite check` prints, on stdout, with status 1. Wrong arguments exit with 2.
4. **`fn dump_ast(path: String, source: String) -> Result<String, String>` (coordinator).** `ok` is the dump and `err` is the error line.
5. **The tree mirrors `AST.swift` one to one (my call).** The checker and the emitter will be ports of Swift files that switch over those cases. The same cases with the same payloads in the same order let each `switch` become a `match`.
6. **The dump names a node by its Kite case (my call).** `ex_call` in the dump is `ex_call` in `parser.kite`. `AstDump.swift` maps the Swift cases to these names.
7. **Depth is a number at the start of a line, not indentation (my call).** Indentation makes the dump of deeply nested input grow with the square of its depth.
8. **One function for all binary operators (my call).** Swift has one call per precedence level, six for each operand. The Kite parser loops while the next operator binds tightly enough, which accepts the same language, builds the same tree and uses one call. It also reads a run of `!` and `-` in a loop. Compiled Kite stops at 100,000 calls, so fewer calls for each level of nesting let it read deeper input.
9. **The dump keeps its own stack (my call).** The parser builds a long chain of operators in a loop, so the tree can be much deeper than any call the parser made. `parse_dump` walks it with a list of nodes to print, and needs no recursion.
10. **The script joins the files (my call).** `bootstrap-check.sh` concatenates the files in `parts` into its temporary directory. There is no committed copy to get out of date.
11. **`k_set_max_items(int64_t)` in the runtime (coordinator for the API, my call for the shape).** A host calls it before it calls Kite code. The default stays 1,000,000, and so does the limit of a program's own tests.
12. **The driver sets 20,000,000 items (my call).** The reasons are under "The item limit".
13. **The interpreter keeps its default budgets (my call).** The joined sources take about 6 of the 10 million steps, so the checks need no raised ones.
14. **`tools/namecheck.py` reads the names from `kite dump-ast` (my call).** It needs no second parser for Kite.
15. **`ast_` is one more case prefix for the parser (my call).** The dump's stack holds expressions, statements, patterns and lines, and needs an enum for that. The entry point for the dump is `dump_ast`. The lexer's design called it `dump_tree`, and is corrected.

## The dump

One line per item:

```
<depth> <kind> <line>:<col> <fields>
```

An item's children follow it, one deeper. The place is there when the Swift type has a `loc`. `fn f(x: Int) -> Int { x + 1 }` gives

```
0 program types=0 enums=0 fns=1 tests=0
1 fn 1:1 f
2 param x
3 annotation 1:9 Int
2 result
3 annotation 1:17 Int
2 body
3 st_expr
4 ex_binary 1:25 +
5 ex_name 1:23 x
5 ex_int 1
```

Every line ends with a newline, the last one too. A `B` is `true` or `false`. `insert` and the two ends of `replace` are byte offsets, and the second end is just past the range.

The `text` fields below use the escape of the token dump: printable ASCII as it is, and a backslash or any other byte as `\x` and two hex digits. So a line never breaks inside a text, and a text that can hold a space is always the last field of its line. One space comes before it, also when it is empty. A name is an identifier, or a number in `t.0`, and needs no escape.

| Line | Children, in order |
|---|---|
| `program types=N enums=N fns=N tests=N` | every `type`, then every `enum`, `fn` and `test`, each in source order |
| `type L:C name generic=B` | for each field: `field name`, whose child is its `annotation` |
| `enum L:C name generic=B` | for each case: `case L:C name`, whose children are the payloads' `annotation`s |
| `annotation L:C text` | the `annotation`s of its arguments. `text` is the base name, or the source of a whole tuple type |
| `fn L:C name` | for each parameter `param name` with its `annotation`, then `result` with an `annotation`, then `body` with the statements |
| `test L:C text` | the statements |
| `st_let L:C`, `st_var L:C` | a pattern, an expression |
| `st_assign L:C name` | the indexes, if any, and then the value, which is always the last child |
| `st_for L:C` | a pattern, the list, `body` with the statements |
| `st_while L:C` | the condition, the cap, `body` with the statements |
| `st_break L:C`, `st_continue L:C` | none |
| `st_return L:C`, `st_expr` | an expression |
| `st_expect L:C asserts=B insert=N replace=A..B` | `source text`, `indent text`, the actual expression, and the expected one if there is one. `replace=none` when there is no range |
| `ex_int N`, `ex_string text`, `ex_bool B`, `ex_name L:C name` | none |
| `ex_list`, `ex_tuple` | the items |
| `ex_record L:C name` | for each field: `field name` with its value |
| `ex_field L:C name` | the object |
| `ex_call L:C` | the callee, then for each argument `arg` or `arg label` with its value |
| `ex_binary L:C op` | the left side, the right side |
| `ex_not L:C`, `ex_propagate L:C` | the operand |
| `ex_match L:C` | the subject, then for each arm `arm` with a pattern and an expression |
| `ex_if L:C` | the condition, the `then` block, and the `else` expression if there is one |
| `ex_if_let L:C` | the pattern, the subject, the `then` block, and the `else` expression if there is one |
| `ex_index L:C` | the base, the index |
| `ex_lambda L:C a,b` | the body |
| `ex_block` | the statements |
| `pat_wildcard`, `pat_bind L:C name`, `pat_int N`, `pat_string text`, `pat_bool B` | none |
| `pat_variant L:C name`, `pat_tuple L:C` | the patterns inside |

The children's number and kinds tell the optional ones apart, so the dump has one reading. `EnumCase.arity` and `TypeAnnotation.spelling` are computed from what is there.

## The types, and how the next parts read them

| Swift | Kite |
|---|---|
| `Loc` | `type Loc { line, col }` |
| `Expr` | `enum Expr`, cases `ex_int(Int)`, `ex_string(String)`, `ex_bool(Bool)`, `ex_name(String, Loc)`, `ex_list(List<Expr>)`, `ex_record(String, List<(String, Expr)>, Loc)`, `ex_field(Expr, String, Loc)`, `ex_call(Expr, List<Arg>, Loc)`, `ex_binary(String, Expr, Expr, Loc)`, `ex_not(Expr, Loc)`, `ex_match(Expr, List<Arm>, Loc)`, `ex_if(Expr, Expr, Option<Expr>, Loc)`, `ex_if_let(Pattern, Expr, Expr, Option<Expr>, Loc)`, `ex_index(Expr, Expr, Loc)`, `ex_lambda(List<String>, Expr, Loc)`, `ex_block(List<Stmt>)`, `ex_tuple(List<Expr>)`, `ex_propagate(Expr, Loc)` |
| `Stmt` | `enum Stmt`, cases `st_let`, `st_var`, `st_assign(String, List<Expr>, Expr, Loc)`, `st_for`, `st_while`, `st_break`, `st_continue`, `st_return`, `st_expr`, `st_expect(Expect)` |
| `Pattern` | `enum Pattern`, cases `pat_wildcard`, `pat_bind(String, Loc)`, `pat_variant(String, List<Pattern>, Loc)`, `pat_int`, `pat_string`, `pat_bool`, `pat_tuple(List<Pattern>, Loc)` |
| `Arg`, `Arm`, `Expect`, `TypeDecl`, `EnumCase`, `EnumDecl`, `TypeAnnotation`, `FnDecl`, `TestDecl`, `Program` | records with the same names. Fields are in snake case: `field_types`, `parameter_types`, `result_type`, `insert_at`. `replace` is an `Option<(Int, Int)>` |

How the checker and the emitter are expected to use them:

- `parse(source: String) -> Result<Program, SourceError>` is the entry point. Parse the prelude and the user's file. The checker reads the four lists of both joined. The emitter also needs the user's `Program` by itself, because the runtime has the prelude's cases. Nothing needs the source or the tokens again. An `expect` carries the text, offsets and indentation it needs.
- Walk with one function per enum, for example `check_expr(c, scope, expr)` with a `match` over every `ex_` case. `kite check` names any case that such a `match` misses.
- Return what a function learned, since Kite has no shared mutable state. A list of diagnostics can be passed in and returned, and appending to it stays cheap while nothing else holds it.
- A walk calls itself once or twice for each level of the tree. A chain like `a + b + c` is a tree as deep as the chain is long, and the parser accepts longer chains than such a walk can follow in 100,000 calls. A part that has to accept them loops down the left side of `ex_binary`, or keeps its own stack as `parse_dump` does.
- Names bound in patterns must not start with a case prefix. `pat_bnd(name)` is an unknown case, which `kite check` reports, but a bare `pat_wildcrd` is a new name that matches everything. `namecheck.py` reports it.
- `parse_dump_item` lists the parts of any node in order, as `AstItem`s. A pass that looks for one kind of node, such as the emitter's search for names that lambdas read, can use it, but it also builds the text of each line.

## Errors

The parser stops at the first error, and all lexing errors come before any parsing error. `D` is `end of file`, a string in double quotes, or any other token in single quotes.

| # | Message | Place | When |
|---|---|---|---|
| 1 | `expected 'T' but found D` | the token found | a fixed token is missing. 26 places can raise it. Eight more ask for a token that the code before them has just seen |
| 2 | `expected a name but found D` | the token found | a field, case, function, parameter, lambda parameter, variable or pattern name is missing or is a keyword |
| 3 | `expected a type name but found D` | the token found | a declaration, a type parameter or an annotation has none |
| 4 | `expected 'type', 'enum', 'fn' or 'test' but found D` | the token found | something else is at the top level |
| 5 | `expected the test's name as a string` | the token found | `test` without a string |
| 6 | `expected '}' but found end of file` | the end | a block doesn't end |
| 7 | `a while loop needs a cap on its iterations: while condition, max 1000 { ... }` | the token after the condition, or after the comma | `, max` is missing |
| 8 | `kite has no 'OP='; write TARGET = TARGET OP value` | the operator | `+=`, `-=` or `*=` after an expression statement. `TARGET` is its source, which can hold newlines |
| 9 | `fields can't be assigned; build a new record with NAME = NAME.with(FIELD: value)` | the `=` | the target is a field, or an index of one. `NAME` is `x` unless the record is a plain name |
| 10 | `only a var, or an index of one like xs[i], can be assigned` | the `=` | any other target |
| 11 | `expected a field or method name after '.'` | the token after the dot | it is not an identifier or a number |
| 12 | `integer literal N is too large` | the number | it doesn't fit in 64 bits, in an expression or a pattern |
| 13 | `'T' is a type; build a value with T { field: value }` | the type name | no `{` follows it |
| 14 | `expected an expression but found D` | the token found | no expression starts with it |
| 15 | `expected a pattern but found D` | the token found | no pattern starts with it |

## Bugs in the Swift parser

1. **A number in a pattern that doesn't fit in 64 bits became 0.** `match n { 99999999999999999999 -> 1, _ -> 2 }` gave 1 for `n = 0`. It is now error 12, as in an expression. The smallest Int can't be written as a pattern, as it can't be written as an expression, because its digits alone don't fit.
2. **An `expect a == b` split at the wrong `==` when `b` was an `if`, a `match` or a lambda with its own `==` outside any bracket.** `expect f(5) == if x == 1 { 3 } else { 4 }` reported its source as `f(5) == if x`, and `kite test --record` replaced everything after `x`, which lost the user's code. The parser now splits at the operator it parsed, when that is outside any bracket. `expect (a == b)` still asserts a Bool.

## The item limit

`k_set_max_items(n)` sets how many items one value can hold from then on. It ignores a limit below 0 or over 1,000,000,000. A host calls it between calls, not during one. The message of the trap names the limit in force. The limit applies where the runtime checked it before: `range`, joining Strings and Lists, `append`, `set`, `add`, `join`, `bytes` and `decode_utf8`. It isn't a limit on memory, and the arguments of a call from C aren't checked.

The driver sets 20,000,000. The longest value is the output, and the token dump is the longest output. It is 6.6 times as long as the joined sources, and 9 times as long as `examples/algorithms.kite`. The C is 4.8 and 7 times as long, and the tree dump 3.1 and 4.2 times. The two parts are 54 KB now. A finished compiler of 200 KB would give a token dump of up to 1.8 MB, over the old limit and a tenth of the new one. The slots of a list of 20,000,000 items take 320 MB. What the items point to comes on top of that.

## Deep nesting

The Swift CLI parses on a 1 GB stack and has no check, so it crashes when the stack ends. Compiled Kite traps at 100,000 calls, with a message and status 3. They can't agree on every input without a limit in the Swift parser, which this change doesn't add.

| Nested | Deepest the compiled parser reads | Deepest the Swift parser reads |
|---|---|---|
| parentheses, tuples, lists | 16,600 | 603,000 |
| records, `match` | 16,600 | 515,000 |
| blocks | 12,400 | 431,000 |
| `if`, `if let` | 11,000 | 406,000 |
| lambdas | 19,900 | 603,000 |
| arguments | 19,900 | 728,000 |
| indexes | 24,900 | 859,000 |
| `for`, `while` | 49,900 | 1,520,000 |
| `else if`, case patterns, type arguments | 49,900 | over 2,000,000 |
| tuple patterns | 99,900 | over 2,000,000 |
| tuple types | 49,900 | over 60,000, where it was stopped |

Chains of operators, `-`, `!`, `.b`, `()`, `[0]` and `?` don't nest calls in the Kite parser. Swift has one small call for each `-` and `!`. The compiled parser read 300,000 of each and the Swift one 1,500,000.

The script pins four things for each construct. Both give the same dump 10,000 deep. 110,000 deep, the compiled parser traps with `recursion is deeper than 100000 calls` and status 3, and the Swift parser still parses. Both give the same dump for chains of 100,000. A tuple type copies its source once for each type around it, in both parsers, so those use 2,000 and 55,000. The Swift crash is measured by hand only, because where it happens depends on the build.

In the interpreter, the Kite parser reads 12,000 nested parentheses. 16,000 run out of steps.

## Known traps

- The second `:` check for an enum payload's label in Swift looks at the text only, so a string `":"` counts as a colon there. The argument label checks the kind. Both are copied.
- A keyword can be a label, a field after a dot and a payload label, but not a variable or a declared field.
- `(let) -> x` is read as a lambda, because the lookahead takes any identifier, and then fails on the name.
- The target in message 8 and a tuple type are source slices. They can hold newlines, comments and bytes that aren't UTF-8.

## Checks

`tools/parsecheck.py` compares the compiled parser with `kite dump-ast` on stdout, stderr and exit status. It shares its runner with `lexcheck.py`. Every group runs from `bootstrap-check.sh`, with pinned counts.

- **Files.** Every `.kite` file that git tracks, and the joined compiler.
- **A pinned dump.** A source with every kind of node, and its dump written out, so that two dumps that both lack a field don't pass.
- **Errors.** At least one source for every place in `Parser.swift` that can fail, with the position and the message written out. The tool finds those places in `Parser.swift` by function and call, and fails when one has no source. It can't see which of two places with the same message a source reaches, so that was checked by hand once. It names the eight that can't fail.
- **Edges.** The syntax rules of `REFERENCE.md`, listed in the plan.
- **Random edits of tokens.** Delete, duplicate, swap, replace, splice from another file, and change the space between two tokens. The line says how many parsed and how many reached each message, and the group fails if one was never reached.
- **Nesting.** What "Deep nesting" says.
- **The interpreter.** `dump_ast` on every tracked file, the joined compiler and every error source that is valid UTF-8.
- **Sanitizers.** Files, errors, edges and random edits, with leak detection on Linux. The address sanitizer can't follow a `longjmp` out of 100,000 calls, so nesting runs without it.
- **The driver.** Its commands, wrong usage, a dump of 19 MB, and one over its limit, which traps with status 3.
- **Names.** `tools/namecheck.py`, and `kite check` on every prefix of the parts.

## Checked

Run on 2026-12-19 on Linux (aarch64, 20 cores) with Swift 6.4.1 and its clang 21. CI runs the same scripts on macOS and on Linux x86-64.

| Check | Result | What it doesn't cover |
|---|---|---|
| Files | 28 files and the joined compiler give the same dump, 54,027 lines, also with the sanitizers | Files with errors |
| Errors | 213 sources print the error written in `parsecheck.py`, from all 53 places that can fail | Sources with more than one error. Both parsers stop at the first |
| The labels of those places, by hand | a copy of the Swift parser that reports its line raised each of the 213 errors at the place its label names | |
| Edges | 32 inputs and 2,430 pairs of expressions, 1,827 of which parse, give the same result, also with the sanitizers | |
| Nesting | 18 constructs and 8 chains behave as above | The sanitizers, and where exactly each parser stops |
| Limits | a dump of 19,200,145 bytes is the same, and one over 20,000,000 traps | |
| Interpreter | 28 files, the joined compiler and 212 errors give the Swift dump under the default budgets | Sources that aren't valid UTF-8 |
| The parser's own tests | 12 pass in both | |
| Random edits of tokens, seed 1 in the script, and seed 2 with the sanitizers | 3,000 and 2,000 agree | |
| Random edits, seed 11, by hand | 200,000 agree, and 25,136 of them parsed | Everything after the first error of an edit |
| Random edits, seed 12, with the sanitizers, by hand | 30,000 agree, and 3,763 parsed | The same |
| Calls from C | 51 behave as written in `calls.c`, eight of them about the item limit | |

The 174,864 edits of seed 11 that didn't parse reached every message: 68,202 a missing symbol, 34,540 a missing expression, 19,938 a missing name, 13,689 no declaration, 9,718 a missing type name, 7,423 a test without a name, 6,699 a missing field name, 2,804 a missing pattern, 2,155 a bare type, 2,109 an open block, 2,021 an assigned field, 1,868 a `while` without a cap, 1,349 a large number, 1,191 a bad target and 1,158 `+=`.

`bootstrap-check.sh` takes 30 seconds on this machine, and took 9 before. The compiled parser dumps the joined sources in 25 ms, and `kite dump-ast` in 23 ms.

Each of these was changed once in a copy of the repository. `bootstrap-check.sh` exited 1 every time, and 0 on an unchanged copy. The script stops at the first failure, so it also ran with every step reporting. Each changed program compiled, except the one that declares a type twice.

| Change | What failed |
|---|---|
| `+ -` and `* / %` trade their levels | the parser's own tests, files, edges, random edits, the interpreter |
| `(` on the next line starts a call | the same |
| `-` at the start of a line starts a statement | its own tests, edges, random edits. The tracked files and the interpreter's sources didn't find it |
| `insert_at` is one too large | its own tests, files, edges, limits, random edits, the interpreter |
| The place of an index is the token after the `[` | its own tests, files, edges, nesting, random edits, the interpreter |
| `expected pattern` instead of `expected a pattern` | its own tests, errors, random edits, the interpreter |
| The Kite dump leaves out a lambda's parameters | its own tests, files, edges, nesting, random edits, the interpreter |
| A function in `parser.kite` without `parse_` | the names |
| A case in `parser.kite` that starts with `tok_` | the names |
| A variable that starts with `st_` | the names |
| `parser.kite` declares `SourceError` too | the names, and `kite check` on the joined parts |
| `lexer.kite` calls a function of `parser.kite` | `kite check` on the parts up to the lexer |
| The driver doesn't raise the limit | the lexer's edges and limits, nesting, the parser's limits |
| The script expects 29 files | the file counts |
| The dump's loop has a cap six times smaller | nesting |
| `Parser.swift` has one more place that can fail | errors |

## Code review

`gpt-6.2-sol` reviewed the diff from `kite-lexer` in one round and approved it with four small findings. All four are fixed. Three corrected claims on this page and in `parsecheck.py`, about what the error labels prove, about Swift's prefix operators and about memory. The fourth marks the trailing spaces in the pinned dump, which an editor could have stripped.

## Not in this change

- The checker and the emitter in Kite.
- Any use of the Kite parser by the `kite` command.
- A nesting limit in the Swift parser.
- Type checking.
