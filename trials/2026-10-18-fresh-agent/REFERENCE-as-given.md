# Kite reference

Kite is a small language for app logic. A program is one `.kite` file of `type`, `enum`, `fn` and `test` declarations. Every value is immutable: methods return new values, and loops change local `var`s. This page describes the spike interpreter as it stands.

```
./kite check file.kite            # names, patterns, scopes; no tests run
./kite test file.kite [--quiet]   # check, then run every test; --quiet prints failures only
```

## Syntax rules

- Statements are separated by newlines. There are no semicolons.
- `//` starts a comment.
- A `(` starts a call only on the same line as the callee. A line that starts with `.` continues a method chain.
- A binary operator continues onto the next line, so don't start a line with `-`. A line of just `-1` after `let x = y` reads as `y - 1`.
- There is no `+=`, `-=`, `*=` or `++`. Write `x = x + 1`.

## Values and types

Type annotations are required on function parameters and return values. The spike parses them but doesn't check them yet.

| Type | Literals and notes |
|---|---|
| `Int` | `42`, `-7`. 64-bit; overflow and division by zero are runtime errors. `/` truncates toward zero. No floats. |
| `String` | `"hi\n"`. Escapes: `\n \t \" \\`. |
| `Bool` | `true`, `false` |
| `List<T>` | `[1, 2, 3]`, `[]` |
| `Dict<K, V>` | `dict()`, then `.set(k, v)`. Any value can be a key. Keeps insertion order. |
| `(A, B)` | Tuples: `(1, "one")`. Read fields with `t.0`, `t.1`. |
| `Option<T>` | `some(x)`, `none` |
| `Result<T, E>` | `ok(x)`, `err(e)` |

`==` and `!=` compare any two values structurally: lists, records, enums and dicts included. `<`, `>`, `<=`, `>=` work on Ints and on Strings.

Operators from loosest to tightest: `||`, `&&`, `== !=`, `< > <= >=`, `+ -`, `* / %`, unary `! -`, then calls, `.field` and `?`. `+` also joins two Strings or two Lists.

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

- Record literals list every field: `User { name: "ada", age: 36 }`. Read with `u.name`. Copy with changes using `u.with(age: 37)`.
- Enum cases are constructors: `circle(3)`, `rect(2, 5)`, `empty`. **Case names are global**: two enums can't share a case name, and no variable, parameter or function may use one. The prelude declares `ok`, `err`, `some` and `none`.
- A function body is a block. Its last expression is the result. `return expr` leaves early. There's no overloading, and arguments are positional, never labeled. Recursion works up to 100,000 calls deep.
- Lambdas look like `x -> x + 1` or `(acc, x) -> acc + x`, and a body can be a block of statements: `x -> { ... }`. A lambda can read the `var`s around it but can't assign them.

## Statements and control flow

```
let n = 3                       // immutable
let (a, b) = (1, 2)             // destructuring works in let, var, for and match
var total = 0                   // mutable local
total = total + n

let label = if n > 2 { "big" } else if n > 0 { "small" } else { "none yet" }

for x in [1, 2, 3] { total = total + x }
for (i, c) in "abc".chars().enumerated() { ... }
for (key, value) in d.entries() { ... }

while lo <= hi, max 64 {        // the cap is required; running past it is an error
  if done { break }
  if skip { continue }
  ...
}
```

- `if` is an expression. Without `else`, its value is unit.
- `for` takes only a List. Use `s.chars()` for a String, `d.entries()` for a Dict, and `range(a, b)` for numbers.
- `while condition, max N { }` evaluates `N` once. If the condition is still true after `N` iterations, the program stops with `while loop at L:C hit its cap of N iterations`. Pick a cap you can justify from the input sizes.
- `match subject { pattern -> expr ... }` separates arms with newlines or commas, and must cover every case; the checker names any value it misses. An arm's body is one expression, so for statements write a block: `some(j) -> { return j }`. Use `none -> {}` for "do nothing."
- Patterns: `_`, a name (which binds), Int, String and Bool literals, cases like `some(x)` and `link(v, rest)`, nested patterns, and tuples like `(a, _)`.

## Errors

There are no exceptions. Failure is a value: `Option` for "might be missing," `Result` for "might fail, and here's why."

```
fn parse_age(s: String) -> Result<Int, String> {
  let n = s.to_int().or_err("not a number")?     // ? unwraps ok/some, or returns the err/none
  if n < 0 { err("negative") } else { ok(n) }
}
```

- `x?` works only inside a function. On `ok(v)` or `some(v)` it gives `v`. On `err(e)` or `none` it returns that value from the function.
- `opt.or(default)` unwraps an Option or Result, using the default for `none` or `err`.
- `opt.or_err(e)` turns an Option into a Result.

## Built-ins

`range(a, b)` is the list `[a, a+1, ..., b-1]`, and it's empty when `b <= a`. `min(a, b)`, `max(a, b)` and `abs(n)` take Ints. `dict()` makes an empty Dict.

| On | Member | Result |
|---|---|---|
| List | `count` | Int; a property, no parentheses |
| | `at(i)` | `some(item)`, or `none` when `i` is out of range, including negative `i` |
| | `set(i, v)` | new list with index `i` replaced; **an out-of-range `i` is a runtime error** |
| | `append(v)`, `reverse()` | new list |
| | `slice(a, b)` | items `a..<b`, clamped to the list's bounds |
| | `map(f)`, `filter(f)`, `fold(init, (acc, x) -> ...)` | as usual |
| | `sort()` | ascending: Ints, Strings, Bools, and Lists or tuples of those compared element by element |
| | `sort_by(f)` | stable sort by the key `f(x)` returns; a tuple key sorts by several fields |
| | `contains(v)`, `join(sep)`, `enumerated()` | Bool; one String from a list of Strings; list of `(index, item)` |
| String | `count`, `chars()` | Int; list of one-character Strings |
| | `slice(a, b)` | characters `a..<b`, clamped |
| | `lower()`, `is_alnum()`, `to_int()` | String; Bool (letter or digit); `Option<Int>` |
| Int | `to_string()` | String |
| Dict | `count`, `get(k)`, `has(k)` | Int; `Option<V>`; Bool |
| | `set(k, v)`, `remove(k)` | new dict |
| | `keys()`, `values()`, `entries()` | lists in insertion order; `entries()` gives `(key, value)` tuples |

## Tests

```
test "parse_age rejects words" {
  expect parse_age("x") == err("not a number")
  let n = 3
  expect n * 2 == 6
}
```

- `expect a == b` fails the test with a diff when `a != b`. The first failing `expect` stops its test.
- `expect a` with no `== b` is a snapshot: the first run writes the current value of `a` into the file after `==`.

## App cores (not needed for algorithms)

A core is `fn update(state, action) -> ...` that returns the new state, or `state.then(effect)` to also ask the host to do something, like `http.get(url, on: loaded)`. In tests, `let app = start(initial)`, `app.send(action)`, `app.expect_effect(http.get(url))` and `app.respond(value)` drive it, and `app.state` reads it.
