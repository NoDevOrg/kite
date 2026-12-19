# Kite reference

Kite is a small language for app logic. A program is one `.kite` file of `type`, `enum`, `fn` and `test` declarations. Every value is immutable: methods return new values, and loops change local `var`s. Kite checks every index and every limit, so a program can't read memory it doesn't own or run without bound. This page describes the spike interpreter as it stands.

```
./kite check file.kite             # names, patterns, scopes; no tests run
    --json                         # every error as JSON, for tools
./kite test file.kite              # check, then run every test
    --quiet                        # print failures only
    --record                       # write missing and wrong expected values into the file
    --max-failures N               # show N failures in full, then group the rest (default 20)
    --json                         # every result as JSON, for tools
./kite watch file.kite             # run the tests again after each change to the file
./kite emit-program file.kite      # print the program and its tests as C, to compile with runtime/kite.c
./kite dump-tokens file.kite       # print the file's tokens, one per line
./kite dump-ast file.kite          # print the file's syntax tree, one node per line
```

There are two builds of `kite`. One is built with Swift, and one from the seed with only a C compiler. Both do everything on this page.

`emit-program` compiles everything on this page. Compiled programs have no step or memory budget, so an update that only the step budget would stop keeps running.

Text that isn't ASCII is the one thing on which the builds differ. `kite test` from the Swift build counts a character as a reader sees it, so an `e` followed by a combining accent is one. It also treats two spellings of one character as equal, and `lower()` and `is_alnum()` know all of Unicode. `kite test` from the seed and compiled programs count Unicode code points, compare Strings byte by byte, and know only ASCII in `lower()` and `is_alnum()`. That includes the text that `app.expect_failure` looks for.

## Syntax rules

- Put each statement on its own line. There are no semicolons. A statement ends where the next token can't continue it.
- `//` starts a comment.
- A `(` starts a call, and a `[` starts an index, only on the same line as what comes before it. A line that starts with `.` continues a method chain.
- A binary operator continues onto the next line. A line that starts with `-` right after an expression, including an `if` or `match`, reads as subtraction: `-1` after `let x = y` means `y - 1`. After a `for` or `while` block it starts a new expression. When in doubt, write `0 - 1` or wrap it in parentheses.
- There is no `+=`, `-=`, `*=` or `++`. Write `x = x + 1`.

## Values and types

Type annotations are required on function parameters and return values. The spike parses them but doesn't check them yet.

| Type | Literals and notes |
|---|---|
| `Int` | `42`, `-7`. 64-bit; overflow and division by zero are runtime errors. `/` truncates toward zero. No floats. |
| `String` | `"hi\n"`. Escapes: `\n \t \" \\`. |
| `Bool` | `true`, `false` |
| `List<T>` | `[1, 2, 3]`, `[]`. Read with `xs[i]`; assign a var's item with `xs[i] = v` or `grid[r][c] = v`. |
| `Dict<K, V>` | `dict()`, then `.set(k, v)`. Any value can be a key. Keeps insertion order. |
| `Set<T>` | `set()`, then `.add(x)`. Keeps insertion order. |
| `(A, B)` | Tuples: `(1, "one")`. Read fields with `t.0`, `t.1`. |
| `Option<T>` | `some(x)`, `none` |
| `Result<T, E>` | `ok(x)`, `err(e)` |

`==` and `!=` compare any two values structurally: lists, records, enums, dicts and sets included. `<`, `>`, `<=`, `>=` work on Ints and on Strings.

`&&` and `||` short-circuit. Operators from loosest to tightest: `||`, `&&`, `== !=`, `< > <= >=`, `+ -`, `* / %`, unary `! -`, then calls, `.field` and `?`. `+` also joins two Strings or two Lists.

## Declarations

```
type User { name: String, age: Int }          // record; commas or newlines between fields
enum Shape { circle(Int), rect(w: Int, h: Int), empty }

fn area(s: Shape) -> Int {
  match s {
    circle(r) -> 3 * r * r
    rect(w, h) -> w * h
    empty -> 0
  }
}
```

- Record literals list every field: `User { name: "ada", age: 36 }`. Read with `u.name`. Copy with changes using `u.with(age: 37)`, or several at once with `u.with(name: "bo", age: 37)`.
- Enum cases are constructors: `circle(3)`, `rect(2, 5)`, `empty`. **Case names are global**: two enums can't share a case name, and no variable, parameter or function may use one. The prelude declares `ok`, `err`, `some` and `none`.
- A function body is a block. Its last expression is the result. `return expr` leaves early. There's no overloading, and arguments are positional. The only labels are the fields in `with(field: value)` and an effect's `on:`. Recursion works up to 100,000 calls deep.
- Lambdas look like `x -> x + 1`, `(acc, x) -> acc + x` or `_ -> 0`, and a body can be a block of statements: `x -> { ... }`. A lambda can read the `var`s around it but can't assign them.

## Statements and control flow

```
let n = 3                       // immutable
let (a, b) = (1, 2)             // destructuring works in let, var, for and match
var total = 0                   // mutable local
total = total + n

let label = if n > 2 { "big" } else if n > 0 { "small" } else { "none yet" }
let shown = if let some(age) = ages.get(name) { age.to_string() } else { "unknown" }

for x in [1, 2, 3] { total = total + x }
for (i, c) in "abc".chars().enumerated() { ... }
for (key, value) in d.entries() { ... }

while lo <= hi, max 64 {        // the cap is required; running past it is an error
  if done { break }
  if skip { continue }
  ...
}
```

- `if` is an expression. Without `else`, its value is unit. `if let pattern = value { }` runs its block when the pattern matches, with the pattern's names bound inside.
- `break`, `continue` and `return` work from any block inside the loop or function, including `if` branches and `match` arm blocks.
- `for` takes only a List. Use `s.chars()` for a String, `d.entries()` for a Dict, `s.items()` for a Set, and `range(a, b)` for numbers.
- Fields can't be assigned. Write `p = p.with(x: 3)`.
- `while condition, max N { }` evaluates `N` once. If the condition is still true after `N` iterations, the program stops with `while loop at L:C hit its cap of N iterations`. Pick a cap you can justify from the input sizes.
- `match subject { pattern -> expr ... }` separates arms with newlines or commas, and must cover every case; the checker names any value it misses. An arm's body is one expression, so for statements write a block: `some(j) -> { return j }`. Use `none -> {}` for "do nothing."
- Patterns: `_`, a name (which binds), Int, String and Bool literals, cases like `some(x)` and `link(v, rest)`, nested patterns, and tuples like `(a, _)`.

## Errors

Expected failure is a value: `Option` for "might be missing," `Result` for "might fail, and here's why." There are no exceptions to catch.

```
fn parse_age(s: String) -> Result<Int, String> {
  let n = s.to_int().or_err("not a number")?     // ? unwraps ok/some, or returns the err/none
  if n < 0 { err("negative") } else { ok(n) }
}
```

- `x?` works only inside a function. On `ok(v)` or `some(v)` it gives `v`. On `err(e)` or `none` it returns that value from the function.
- `opt.or(default)` unwraps an Option or Result, using the default for `none` or `err`.
- `opt.or_err(e)` turns an Option into a Result.

A bug is a **trap**: it stops the current test with a message naming the place and the values. These trap:

- `xs[i]` or `xs.set(i, v)` with `i` out of range: `index 5 is out of range for a list of 3 item(s)`. Use `xs.at(i)`, which returns an Option, when a missing item is expected and you'll handle it.
- Integer overflow and division by zero.
- A `while` loop passing its cap.
- Running past a budget: 10,000,000 steps per test (`--max-steps`), 256 MB of memory (`--max-memory`), or 1,000,000 items in one List, String, Dict or Set (`--max-items`). Recursion stops at 100,000 calls deep. The Swift build measures the memory that the process uses. The build from the seed counts what the test can still reach, at 48 bytes for each value that holds others and for each item in it, so the two reach that limit at different sizes.

Pick `xs[i]` when the index is right by construction, like `for i in range(0, xs.count)`, so a mistake traps instead of hiding behind a made-up default.

## Built-ins

`range(a, b)` is the list `[a, a+1, ..., b-1]`, and it's empty when `b <= a`. `min(a, b)`, `max(a, b)` and `abs(n)` take Ints. `dict()` and `set()` make an empty Dict and Set.

Values are immutable, but `xs = xs.append(v)`, `xs = xs.set(i, v)`, `xs[i] = v` and the same forms on a Dict or Set update in place when nothing else holds the value. A loop that builds a list this way is linear, not quadratic.

| On | Member | Result |
|---|---|---|
| List | `count` | Int; a property, no parentheses |
| | `xs[i]` | the item; **traps when `i` is out of range** |
| | `at(i)` | `some(item)`, or `none` when `i` is out of range, including negative `i` |
| | `first()`, `last()` | `some(item)`, or `none` for an empty list |
| | `set(i, v)` | new list with index `i` replaced; **traps when `i` is out of range** |
| | `append(v)`, `drop_last()`, `reverse()` | new list; `drop_last()` of an empty list is empty |
| | `slice(a, b)` | items `a..<b`, clamped to the list's bounds |
| | `map(f)`, `filter(f)`, `fold(init, (acc, x) -> ...)` | as usual |
| | `any(f)`, `all(f)`, `sum()` | Bool; Bool; the total of a list of Ints |
| | `sort()` | ascending: Ints, Strings, Bools, and Lists or tuples of those at any depth, compared element by element |
| | `sort_by(f)` | stable sort by the key `f(x)` returns; a tuple key sorts by several fields |
| | `contains(v)`, `join(sep)`, `enumerated()` | Bool; one String from a list of Strings; list of `(index, item)` |
| | `decode_utf8()` | one String from a list of UTF-8 bytes; **traps on an item that isn't an Int from 0 to 255** |
| String | `count`, `chars()` | Int; list of one-character Strings. Strings can't be indexed: use `s.chars()[i]` |
| | `slice(a, b)` | characters `a..<b`, clamped |
| | `bytes()` | list of the String's UTF-8 bytes, as Ints from 0 to 255 |
| | `lower()`, `is_alnum()`, `to_int()` | String; Bool (letter or digit); `Option<Int>` |
| Int | `to_string()` | String |
| Dict | `count`, `get(k)`, `has(k)` | Int; `Option<V>`; Bool |
| | `set(k, v)`, `remove(k)` | new dict |
| | `keys()`, `values()`, `entries()` | lists in insertion order; `entries()` gives `(key, value)` tuples |
| Set | `count`, `has(x)`, `items()` | Int; Bool; list in insertion order |
| | `add(x)`, `remove(x)` | new set |

To cut a String at byte offsets, take its bytes, slice them and decode the slice. `decode_utf8()` puts the character `�` (U+FFFD) where the bytes aren't valid UTF-8.

```
// The part of a line before its first comma.
fn before_comma(line: String) -> String {
  let bytes = line.bytes()
  var end = 0
  while end < bytes.count && bytes[end] != 44, max bytes.count { end = end + 1 }
  bytes.slice(0, end).decode_utf8()
}

test "cutting at a byte" {
  expect before_comma("né,36") == "né"
  expect "né".bytes() == [110, 195, 169]
  expect [110, 195].decode_utf8() == "n�"
}
```

## Tests

```
test "parse_age rejects words" {
  expect parse_age("x") == err("not a number")
  let n = 3
  expect n * 2 == 6
}
```

- `expect a == b` fails the test with a diff when `a != b`. The first failing `expect` stops its test.
- `expect a < b`, `expect a != b`, `expect a && b`, `expect a || b` and `expect !a` fail the test when the expression is false. A failed comparison prints both sides.
- `expect a` with no operator has nothing to compare with, so it fails and prints the value of `a`. Write the `== b` yourself. `kite test --record` instead writes each missing value into the file, and replaces each wrong one, so read the diff before you keep it. An `expect` that runs more than once, in a loop or in a function that several tests call, gets the value of its first run. If it later gives another value, the test fails with `gives different values, and --record can write only one`.
- A trap fails only its own test, and the rest still run. Past `--max-failures`, failures are grouped by the function an `expect` called or the place a trap fired.

## App cores (not needed for algorithms)

A core is one file with one `update`. The host shows the state, sends actions, and runs the effects `update` asks for. `examples/effects.kite` runs every rule in this section as a test.

```
type State { name: String, saving: Bool, error: Option<String> }

enum Action {
  opened
  loaded(Result<String, HttpError>)
  rename(String)
  saved(Result<String, HttpError>)
}

fn update(state: State, action: Action) -> Next<State, Action> {
  match action {
    opened -> state.then(http.get("/name", on: loaded), http.post("/log", "opened"))
    loaded(ok(name)) -> state.with(name: name, error: none)
    loaded(err(e)) -> state.with(error: some(e.message))
    rename(name) -> {
      if name == "" { return state }
      state.with(name: name, saving: true).then(http.post("/name", name, on: saved))
    }
    saved(ok(_)) -> state.with(saving: false)
    saved(err(e)) -> state.with(saving: false, error: some(e.message))
  }
}
```

- `update` returns the new state. To also ask for effects, return `state.then(effect)` or `state.then(effect1, effect2)`. `Next<State, Action>` is the return type that covers both, and different branches can return either.
- The effects are `http.get(url, on: case)` and `http.post(url, body, on: case)`. The url is a String, so build it with `+` and `to_string()`. The body is any value.
- `on:` names an Action case that carries one value. The host wraps the answer in that case and sends it back to `update`. Leave `on:` out when no answer is needed.
- An http answer is a `Result<T, HttpError>`: `ok(value)`, or `err(HttpError { status: 404, message: "not found" })`. `HttpError` is built in, with the fields `status: Int` and `message: String`.

### Testing a core

```
test "open loads the name" {
  let app = start(State { name: "", saving: false, error: none })
  app.send(opened)
  app.expect_effect(http.get("/name"))
  app.expect_effect(http.post("/log", "opened"))
  app.respond(ok("ada"))
  expect app.state == State { name: "ada", saving: false, error: none }
}
```

| Call | What it does |
|---|---|
| `start(state)` | Makes an app with that state. It uses the file's `update`. |
| `app.send(action)` | Runs `update` once. Its effects join the end of the app's queue. |
| `app.state` | The current state. |
| `app.expect_effect(effect)` | Checks the next unchecked effect in the queue, in the order `update` asked for them. Write it without `on:` to compare the url and body only, or with `on:` to compare the case too. |
| `app.respond(value)` | Answers the oldest checked effect that has an `on:` case: it sends `case(value)` to `update`. Pass the bare `ok(...)` or `err(...)`. |
| `app.expect_failure("text")` | Checks that the oldest unchecked rolled-back update has `text` in its message. |

- A test fails if it ends with an effect that wasn't checked, or one with `on:` that wasn't answered: `the test ended with effects nobody handled`. An effect without `on:` is finished once `expect_effect` has checked it.
- `expect_effect` before `respond`. A `respond` with nothing checked fails with `nothing to respond to`.
- Answers go out oldest first, and you can't pick which effect to answer. With two requests waiting, the first `respond` goes to the first request.
- To test that an action is ignored, send it and compare the state. If it wrongly asked for an effect, the test fails at its end.

**A trap in `update` rolls the action back.** The app keeps its previous state, the failed update's effects are dropped, and the host is told what failed. Each update has its own budget of 1,000,000 steps (`--max-update-steps`), so a runaway update fails without taking its test down. In tests, every rolled-back update must be checked with `app.expect_failure("part of the message")`; one that nobody checks fails the test.
