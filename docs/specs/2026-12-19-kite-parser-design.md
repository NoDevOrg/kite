# The parser in Kite

## Why

The aim is a Kite that builds with only a C compiler. The [lexer](2026-12-19-kite-lexer-design.md) is the first part of the compiler written in Kite. This change adds the second, the parser, and requires it to build the same syntax tree as the Swift parser. The checker and the emitter will read that tree, so its types are the interface between this change and the next two.

## What exists

- `Parser.swift` is a recursive descent parser over the Swift lexer's tokens. It also slices the source for tuple types, for the text of an `expect` and for the message about `+=`.
- `AST.swift` has the tree. `Checker.swift`, `Interpreter.swift`, `ProgramCompiler.swift` and the typed compiler read it.
- `compiler/lexer.kite` has `lex`, `Token` and `SourceError`.
- `compiler/main.c` calls one fixed function, `dump_tokens`.
- `runtime/kite.c` stops any value over 1,000,000 items. A dump of the joined sources is longer than that.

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
13. **`tools/namecheck.py` reads the names from `kite dump-ast` (my call).** It needs no second parser for Kite.
14. **`ast_` is one more case prefix for the parser (my call).** The dump's stack holds expressions, statements, patterns and lines, and needs an enum for that. The entry point for the dump is `dump_ast`. The lexer's design called it `dump_tree`, and is corrected.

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

The `text` fields below use the escape of the token dump: printable ASCII as it is, and a backslash or any other byte as `\x` and two hex digits. So a line never breaks inside a text, and a text that can hold a space is always the last field of its line. A name is an identifier, which needs no escape.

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

- `parse(source: String) -> Result<Program, SourceError>` is the entry point. Parse the prelude and the user's file, and join the four lists of the two programs. Nothing needs the source or the tokens again. An `expect` carries the text, offsets and indentation it needs.
- Walk with one function per enum, for example `check_expr(c, scope, expr)` with a `match` over every `ex_` case. `kite check` names any case that such a `match` misses.
- Return what a function learned, since Kite has no shared mutable state. A list of diagnostics can be passed in and returned, and appending to it stays cheap while nothing else holds it.
- A walk calls itself once or twice for each level of the tree. A chain like `a + b + c` is a tree as deep as the chain is long, and the parser accepts longer chains than such a walk can follow in 100,000 calls. A part that has to accept them loops down the left side of `ex_binary`, or keeps its own stack as `parse_dump` does.
- Names bound in patterns must not start with a case prefix. `pat_bnd(name)` is an unknown case, which `kite check` reports, but a bare `pat_wildcrd` is a new name that matches everything. `namecheck.py` reports it.

## Errors

The parser stops at the first error, and all lexing errors come before any parsing error. `D` is `end of file`, a string in double quotes, or any other token in single quotes.

| # | Message | Place | When |
|---|---|---|---|
| 1 | `expected 'T' but found D` | the token found | a fixed token is missing. The parser asks for one in 30 places |
| 2 | `expected a name but found D` | the token found | a field, case, function, parameter, lambda parameter, variable or pattern name is missing or is a keyword |
| 3 | `expected a type name but found D` | the token found | a declaration, a type parameter or an annotation has none |
| 4 | `expected 'type', 'enum', 'fn' or 'test' but found D` | the token found | something else is at the top level |
| 5 | `expected the test's name as a string` | the token found | `test` without a string |
| 6 | `expected '}' but found end of file` | the end | a block doesn't end |
| 7 | `a while loop needs a cap on its iterations: while condition, max 1000 { ... }` | the token after the condition, or after the comma | `, max` is missing |
| 8 | `kite has no 'OP'; write TARGET = TARGET OP value` | the operator | `+=`, `-=` or `*=` after an expression statement. `TARGET` is its source, which can hold newlines |
| 9 | `fields can't be assigned; build a new record with NAME = NAME.with(FIELD: value)` | the `=` | the target is a field, or an index of one. `NAME` is `x` unless the record is a plain name |
| 10 | `only a var, or an index of one like xs[i], can be assigned` | the `=` | any other target |
| 11 | `expected a field or method name after '.'` | the token after the dot | it is not an identifier or a number |
| 12 | `integer literal N is too large` | the number | it doesn't fit in 64 bits, in an expression or a pattern |
| 13 | `'T' is a type; build a value with T { field: value }` | the type name | no `{` follows it |
| 14 | `expected an expression but found D` | the token found | no expression starts with it |
| 15 | `expected a pattern but found D` | the token found | no pattern starts with it |

## Bugs in the Swift parser

1. **A number in a pattern that doesn't fit in 64 bits became 0.** `match n { 99999999999999999999 -> 1, _ -> 2 }` gave 1 for `n = 0`. It is now error 12, as in an expression. The smallest Int can't be written as a pattern, as it can't be written as an expression, because its digits alone don't fit.
2. **An `expect a == b` split at the wrong `==` when `b` was an `if`, a `match` or a lambda with its own `==` outside any bracket.** `expect f(5) == if x == 1 { 3 } else { 4 }` reported its source as `f(5) == if x`, and `kite test --record` replaced everything after `x`, which lost the user's code. The parser now splits at the operator it parsed.

## The item limit

`k_set_max_items(n)` sets how many items one value can hold from then on. It ignores a limit below 0 or over 1,000,000,000. A host calls it between calls, not during one. The message of the trap names the limit in force.

The driver sets 20,000,000. The longest value is the output. The C for a file is about 7 times as long as its source, the token dump 9 times, and the tree dump is longer. The measured sizes are under "Checked". A compiler of 300 KB of Kite, about three times what is expected, stays under the limit in every dump. A list of 20,000,000 items takes 320 MB, so a runaway loop still stops before it fills a normal machine.

## Deep nesting

The Swift CLI parses on a 1 GB stack and has no check, so it crashes when the stack ends. Compiled Kite traps at 100,000 calls, with a message and status 3. They can't agree on every input without a limit in the Swift parser, which this change doesn't add. Where each one stops is measured under "Checked". The script pins three things: both give the same dump for nesting well inside the limit, the compiled parser traps with `recursion is deeper than 100000 calls` well past it, and the Swift parser still parses that input. The Swift crash is measured by hand only, because where it happens depends on the build.

## Known traps

- The second `:` check for an enum payload's label in Swift looks at the text only, so a string `":"` counts as a colon there. The argument label checks the kind. Both are copied.
- A keyword can be a label, a field after a dot and a payload label, but not a variable or a declared field.
- `(let) -> x` is read as a lambda, because the lookahead takes any identifier, and then fails on the name.
- The target in message 8 and a tuple type are source slices. They can hold newlines, comments and bytes that aren't UTF-8.
- The output of the joined sources is over the interpreter's limit too, so the interpreter runs get larger budgets, and the summary line names them.

## Checks

`tools/parsecheck.py` compares the compiled parser with `kite dump-ast` on stdout, stderr and exit status. It shares its runner with `lexcheck.py`. Every group runs from `bootstrap-check.sh`, with pinned counts.

- **Files.** Every `.kite` file that git tracks, and the joined compiler.
- **A pinned dump.** A source with every kind of node, and its dump written out, so that two dumps that both lack a field don't pass.
- **Errors.** At least one source for every place in `Parser.swift` that can fail, with the place and the message written out. The tool counts those places in `Parser.swift` and fails when the number changes.
- **Edges.** The syntax rules of `REFERENCE.md`, listed in the plan.
- **Random edits of tokens.** Delete, duplicate, swap, replace, splice from another file, and change the space between two tokens. The line says how many parsed and how many reached each message, and the group fails if one was never reached.
- **Nesting.** The three things above for parentheses, blocks, `if`, lambdas, patterns and types, and long chains of operators, prefixes, calls and `else if`.
- **The interpreter.** `dump_ast` on every tracked file and every error source that is valid UTF-8.
- **Sanitizers.** Files, errors, edges and random edits, with leak detection on Linux.
- **The driver.** Its commands, wrong usage, and a value over its limit, which traps with status 3.
- **Names.** `tools/namecheck.py`, and `kite check` on every prefix of the parts.

## Not in this change

- The checker and the emitter in Kite.
- Any use of the Kite parser by the `kite` command.
- A nesting limit in the Swift parser.
- Type checking.
