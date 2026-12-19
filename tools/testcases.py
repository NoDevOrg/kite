"""What testcheck.py runs. The messages, places and numbers are written out here, so that two interpreters that
are wrong in the same way don't pass."""

# Each is a program, and the place and message of every test in it that fails.
ERRORS = [
    ('test "a" { let x = range(1) }', ['1:25 range takes (from, to) and counts from up to, not including, to']),
    ('test "a" { let x = range(1, "a") }', ['1:25 range takes (from, to) and counts from up to, not including, to']),
    ('test "a" { let x = range(1, 2, by: 3) }', ['1:25 range takes (from, to) and counts from up to, not including, to']),
    ('test "a" { let x = dict(1) }', ['1:24 dict() takes no arguments; add entries with .set(key, value)']),
    ('test "a" { let x = set(1) }', ['1:23 set() takes no arguments; add items with .add(item)']),
    ('test "a" { let x = min(1) }', ['1:23 min takes 2 Int(s)']),
    ('test "a" { let x = max(1, "a") }', ['1:23 max takes 2 Int(s)']),
    ('test "a" { let x = abs(1, 2) }', ['1:23 abs takes 1 Int(s)']),
    ('test "a" { let x = abs(-9223372036854775807 - 1) }', ['1:23 integer overflow in abs']),
    ('fn f(n: Int) -> Int { n } test "a" { let x = f() }', ['1:47 expected 1 argument(s), got 0']),
    ('fn f(n: Int) -> Int { n } test "a" { let x = f(n: 1) }', ['1:47 functions take positional arguments; drop the labels']),
    ('test "a" { let x = 5(1) }', ['1:21 5 is not a function']),
    ('enum E { aa, bb(Int) } test "a" { let x = bb() }', ['1:45 bb takes 1 value(s)']),
    ('enum E { aa, bb(Int) } test "a" { let x = bb(1, 2) }', ['1:45 bb takes 1 value(s)']),
    ('test "a" { let x = some(1, 2) }', ['1:24 some takes 1 value(s)']),
    ('test "a" { while 1, max 3 { } }', ['1:12 while needs a Bool condition']),
    ('test "a" { while true, max "3" { } }', ["1:12 a while loop's cap must be an Int of 0 or more"]),
    ('test "a" { while true, max -1 { } }', ["1:12 a while loop's cap must be an Int of 0 or more"]),
    ('test "a" { var i = 0\n  while i < 10, max 3 { i = i + 1 } }', ['2:3 while loop at 2:3 hit its cap of 3 iterations']),
    ('test "a" { for x in 5 { } }', ['1:12 for needs a List, got 5; use s.chars() for a String, d.entries() for a Dict and s.items() for a Set']),
    ('test "a" { for x in "ab" { } }',
     ['1:12 for needs a List, got "ab"; use s.chars() for a String, d.entries() for a Dict and s.items() for a Set']),
    ('test "a" { for (a, b) in [1] { } }', ["1:12 for pattern doesn't match 1"]),
    ('test "a" { let (a, b) = 5 }', ["1:12 let pattern doesn't match 5"]),
    ('test "a" { var (a, b) = (1, 2, 3) }', ["1:12 var pattern doesn't match (1, 2, 3)"]),
    ('test "a" { var xs = [1]\n  xs[1] = 2 }', ['2:3 index 1 is out of range for a list of 1 item(s)']),
    ('test "a" { var xs = [1]\n  xs["a"] = 2 }', ['2:3 an index must be an Int']),
    ('test "a" { var xs = 5\n  xs[0] = 2 }', ['2:3 only list items can be assigned with [i], not items of 5']),
    ('test "a" { var xs = [[1], [2]]\n  xs[1][1] = 2 }', ['2:3 index 1 is out of range for a list of 1 item(s)']),
    ('test "a" { var xs = [1]\n  xs = xs.append() }', ['2:17 append takes one item']),
    ('test "a" { var xs = [1]\n  xs = xs.append(1, 2) }', ['2:17 append takes one item']),
    ('test "a" { var xs = [1]\n  xs = xs.set(1) }', ['2:14 set takes (index, value)']),
    ('test "a" { var xs = [1]\n  xs = xs.set("a", 1) }', ['2:14 set needs an Int index']),
    ('test "a" { var xs = [1]\n  xs = xs.set(1, 1) }', ['2:14 index 1 is out of range for a list of 1 item(s)']),
    ('test "a" { var xs = [1]\n  xs = xs.drop_last(1) }', ['2:20 drop_last takes no arguments']),
    ('test "a" { var d = dict()\n  d = d.set(1) }', ['2:12 set takes (key, value)']),
    ('test "a" { var d = dict()\n  d = d.remove() }', ['2:15 remove takes one key']),
    ('test "a" { var s = set()\n  s = s.add() }', ['2:12 add takes one item']),
    ('test "a" { var s = set()\n  s = s.remove() }', ['2:15 remove takes one item']),
    ('test "a" { expect 1 == 2 }', ['1:12 expect 1 failed\n- expected\n+ actual\n- 2\n+ 1']),
    ('test "a" { expect 1 < 1 }', ['1:12 expect 1 < 1 failed: it is false\n  left:  1\n  right: 1']),
    ('test "a" { expect 5 }',
     ['1:12 expect 5 has nothing to compare with. Its value is\n  5\nadd == and the value you expect, or run kite test --record to write this one into the file']),
    ('test "a" { expect true && false }', ['1:12 expect true && false failed: it is false']),
    ('test "a" { let x = !1 }', ["1:20 '!' needs a Bool"]),
    ('test "a" { if 1 { } }', ['1:12 if needs a Bool condition']),
    ('type P { x: Int, y: Int } test "a" { let x = P { x: 1, y: 2 }.z }', ["1:62 P has no field 'z'; its fields are x, y"]),
    ('type P { x: Int, y: Int } test "a" { let x = P { x: 1, y: 2 }[0] }', ["1:62 P { x: 1, y: 2 } can't be indexed"]),
    ('test "a" { let x = [1][1] }', ['1:23 index 1 is out of range for a list of 1 item(s)']),
    ('test "a" { let x = [1][-1] }', ['1:23 index -1 is out of range for a list of 1 item(s)']),
    ('test "a" { let x = [1]["a"] }', ['1:23 a list index must be an Int, got "a"']),
    ('test "a" { let x = "a"[0] }', ["1:23 Strings can't be indexed; index their characters with s.chars()[i]"]),
    ('test "a" { let x = dict()[0] }', ["1:26 Dicts can't be indexed; d.get(key) returns an Option"]),
    ('test "a" { let x = set()[0] }', ["1:25 set() can't be indexed"]),
    ('test "a" { let x = (1, 2)[0] }', ["1:26 tuples can't be indexed; read fields with t.0, t.1"]),
    ('test "a" { let x = 5[0] }', ["1:21 5 can't be indexed"]),
    ('fn f(n: Int) -> Int { n? } test "a" { let x = f(1) }', ['1:24 ? needs a Result or an Option, got 1']),
    ('test "a" { let x = 1 && true }', ["1:22 '&&' needs Bool operands, got 1"]),
    ('test "a" { let x = 1 || true }', ["1:22 '||' needs Bool operands, got 1"]),
    ('test "a" { let x = false || 1 }', ["1:26 '||' needs Bool operands, got 1"]),
    ('test "a" { let x = 9223372036854775807 + 1 }', ['1:40 integer overflow in 9223372036854775807 + 1']),
    ('test "a" { let x = -9223372036854775807 - 2 }', ['1:41 integer overflow in -9223372036854775807 - 2']),
    ('test "a" { let x = 4611686018427387904 * 2 }', ['1:40 integer overflow in 4611686018427387904 * 2']),
    ('test "a" { let x = (-9223372036854775807 - 1) / -1 }', ['1:47 integer overflow in -9223372036854775808 / -1']),
    ('test "a" { let x = (-9223372036854775807 - 1) % -1 }', ['1:47 integer overflow in -9223372036854775808 % -1']),
    ('test "a" { let x = 1 / 0 }', ['1:22 division by zero']),
    ('test "a" { let x = 1 % 0 }', ['1:22 division by zero']),
    ('test "a" { let x = 1 + "a" }', ['1:22 can\'t apply \'+\' to 1 and "a"']),
    ('test "a" { let x = [1] < [2] }', ["1:24 can't apply '<' to [1] and [2]"]),
    ('test "a" { let x = (1, 2).2 }', ['1:26 a 2-tuple has no field .2']),
    ('test "a" { let x = 5.size }', ["1:21 5 has no field 'size'"]),
    ('test "a" { let x = "a".size }', ['1:23 "a" has no field \'size\'']),
    ('test "a" { let x = [1].map() }', ['1:27 map takes one argument']),
    ('test "a" { let x = [1].map(1, 2) }', ['1:27 map takes one argument']),
    ('test "a" { let x = [1].reverse(1) }', ['1:31 reverse takes no arguments']),
    ('test "a" { let x = [1].fold(1) }', ['1:28 fold takes two arguments']),
    ('test "a" { let x = [1].slice(1) }', ['1:29 slice takes two arguments']),
    ('test "a" { let x = [1].slice("a", 2) }', ['1:29 slice takes (from, to) Ints']),
    ('test "a" { let x = [1].filter(x -> x) }', ["1:30 filter's function must return a Bool"]),
    ('test "a" { let x = [1].all(x -> x) }', ["1:27 all's function must return a Bool"]),
    ('test "a" { let x = [1].any(x -> x) }', ["1:27 any's function must return a Bool"]),
    ('test "a" { let x = 1.then(2) }', ['1:26 then takes effects like http.get(url, on: action), not 2']),
    ('type P { x: Int, y: Int } test "a" { let x = P { x: 1, y: 2 }.with(3) }', ['1:67 with takes labeled values: P.with(field: value)']),
    ('type P { x: Int, y: Int } test "a" { let x = P { x: 1, y: 2 }.with(z: 3) }', ["1:67 P has no field 'z'"]),
    ('test "a" { let x = [1, "a"].sum() }', ['1:32 sum needs a list of Ints']),
    ('test "a" { let x = [9223372036854775807, 1].sum() }', ['1:48 integer overflow in sum']),
    ('test "a" { let x = [1].at("a") }', ['1:26 at needs an Int index']),
    ('test "a" { let x = [1].join(2) }', ['1:28 join takes a String separator']),
    ('test "a" { let x = ["a", 2].join("") }', ['1:33 join needs a list of Strings, found 2']),
    ('test "a" { let x = [1, -1].decode_utf8() }', ['1:39 decode_utf8 needs a list of bytes, Ints from 0 to 255, found -1']),
    ('test "a" { let x = ["a"].decode_utf8() }', ['1:37 decode_utf8 needs a list of bytes, Ints from 0 to 255, found "a"']),
    ('enum E { aa, bb(Int) } test "a" { let x = aa.or(1) }', ['1:48 or works on an Option or a Result, not aa']),
    ('enum E { aa, bb(Int) } test "a" { let x = aa.or_err(1) }', ['1:52 or_err turns an Option into a Result, not aa']),
    ('test "a" { let x = ok(1).or_err(1) }', ['1:32 or_err turns an Option into a Result, not ok(1)']),
    ('test "a" { let x = [1].foo() }', ["1:23 [1] has no field 'foo'"]),
    ('test "a" { let x = "a".foo(1) }', ['1:23 "a" has no field \'foo\'']),
    ('test "a" { let x = some(1).foo() }', ["1:27 some(1) has no field 'foo'"]),
    ('test "a" { let x = dict().add(1) }', ["1:30 dict() has no method 'add'"]),
    ('test "a" { let x = set().get(1) }', ["1:29 set() has no method 'get'"]),
    ('test "a" { let x = [1, "a"].sort() }', ['1:33 can\'t sort: "a" and 1 don\'t compare']),
    ('test "a" { let x = [1, 2].sort_by(x -> if x == 1 { true } else { 1 }) }', ["1:34 can't sort: 1 and true don't compare"]),
    ('enum E { aa, bb(Int) } test "a" { match 5 { aa -> 1, bb(n) -> n } }', ['1:35 no arm matched 5']),
    ('test "a" { let x = 5.foo }\ntest "b" { let x = 1 }\ntest "c" { 1 / 0 }', ["1:21 5 has no field 'foo'", '3:14 division by zero']),
]
# The messages in Interpreter.swift and Runner.swift that no program gets to, because `kite test` checks the file first. Each is
# the start of the message as it is in the source.
UNREACHABLE = [
    "'\\(name)' is not a var",
    "can't assign to '\\(name)' inside a lambda",
    "unknown name '\\(name)'",
    "unknown type '\\(type)'",
    "\\(type) is missing field",
    "expect \\(x.source) needs a Bool",
    "break and continue only work inside a loop",
    "return or ? left the test early",
    "internal error: a lambda outlived",
]
# Programs of one test, and the steps that it takes. Both builds pass with that many and fail with one less.
STEPS = [
    ('test "a" {  }', 0),
    ('test "a" { expect 1 == 1 }', 2),
    ('test "a" { expect 1 < 2 }', 5),
    ('test "a" { expect !false && true }', 4),
    ('test "a" { expect false || true }', 3),
    ('test "a" { expect true || false }', 2),
    ('test "a" { let x = 1 + 2 * 3 }', 5),
    ('test "a" { let x = "a" + "b" }', 3),
    ('test "a" { let x = -1 }', 3),
    ('test "a" { let x = { 1 } }', 2),
    ('test "a" { let x = { let y = 1\n  y } }', 3),
    ('test "a" { if true { 1 } else { 2 } }', 4),
    ('test "a" { if false { 1 } }', 2),
    ('test "a" { if false { 1 } else if true { 2 } else { 3 } }', 6),
    ('test "a" { var i = 0\n  while i < 3, max 9 { i = i + 1 } }', 23),
    ('test "a" { while true, max 9 { break } }', 2),
    ('test "a" { var i = 0\n  while i < 3, max 9 { i = i + 1\n    continue } }', 23),
    ('test "a" { for i in range(0, 3) { } }', 4),
    ('test "a" { for i in [1, 2, 3] { i } }', 7),
    ('test "a" { for i in [1, 2, 3] { break } }', 4),
    ('test "a" { for i in [1, 2, 3] { if i == 2 { continue } } }', 17),
    ('fn f(n: Int) -> Int { n } test "a" { f(1) }', 5),
    ('fn f(n: Int) -> Int { n } test "a" { f(f(1)) }', 9),
    ('fn f(n: Int) -> Int { return n } test "a" { f(1) }', 5),
    ('fn f(n: Int) -> Int { if n == 0 { 0 } else { f(n - 1) } } test "a" { f(5) }', 65),
    ('test "a" { let f = x -> x + 1\n  f(1) }', 7),
    ('test "a" { let f = (x, y) -> { x }\n  f(1, 2) }', 7),
    ('test "a" { let x = [1, 2, 3] }', 4),
    ('test "a" { let x = [] }', 1),
    ('test "a" { let x = (1, 2) }', 3),
    ('test "a" { let x = (1, 2).0 }', 4),
    ('test "a" { let x = [1, 2][0] }', 5),
    ('test "a" { var xs = [1]\n  xs = xs.append(2) }', 3),
    ('test "a" { var xs = [1]\n  xs = xs.set(0, 2) }', 4),
    ('test "a" { var xs = [1]\n  xs = xs.drop_last() }', 2),
    ('test "a" { var xs = [1]\n  xs[0] = 2 }', 4),
    ('test "a" { var xs = [[1]]\n  xs[0][0] = 2 }', 6),
    ('test "a" { var xs = [1]\n  let ys = xs.append(2) }', 6),
    ('test "a" { var x = 1\n  x = 2 }', 2),
    ('test "a" { var d = dict()\n  d = d.set(1, 2) }', 4),
    ('test "a" { var d = dict()\n  d = d.remove(1) }', 3),
    ('test "a" { var s = set()\n  s = s.add(1) }', 3),
    ('test "a" { let d = dict().set(1, 2).get(1) }', 9),
    ('test "a" { let x = [1, 2, 3].map(x -> x) }', 10),
    ('test "a" { let x = [1, 2, 3].filter(x -> x > 1) }', 16),
    ('test "a" { let x = [1, 2, 3].fold(0, (a, x) -> a + x) }', 17),
    ('test "a" { let x = [1, 2, 3].any(x -> x == 2) }', 13),
    ('test "a" { let x = [1, 2, 3].all(x -> x == 1) }', 13),
    ('test "a" { let x = [3, 1, 2].sort_by(x -> x) }', 10),
    ('test "a" { let x = [3, 1, 2].sort() }', 6),
    ('test "a" { let x = [1, 2, 3].map(abs) }', 7),
    ('fn f(n: Int) -> Int { n } test "a" { let x = [1, 2, 3].map(f) }', 13),
    ('type P { x: Int, y: Int } test "a" { let x = P { x: 1, y: 2 } }', 3),
    ('type P { x: Int, y: Int } test "a" { let x = P { x: 1, y: 2 }.x }', 4),
    ('type P { x: Int, y: Int } test "a" { let x = P { x: 1, y: 2 }.with(x: 3) }', 6),
    ('enum E { aa, bb(Int) } test "a" { let x = aa }', 1),
    ('enum E { aa, bb(Int) } test "a" { let x = bb(1) }', 3),
    ('enum E { aa, bb(Int) } test "a" { match bb(1) { aa -> 0, bb(n) -> n } }', 5),
    ('test "a" { match 3 { 1 -> 1, 2 -> 2, _ -> 3 } }', 3),
    ('test "a" { if let some(x) = some(1) { x } else { 0 } }', 6),
    ('test "a" { if let some(x) = none { x } }', 2),
    ('test "a" { let x = some(1).or(2) }', 6),
    ('fn f(x: Option<Int>) -> Option<Int> { some(x? + 1) } test "a" { f(some(1)) }', 12),
    ('fn f(x: Option<Int>) -> Option<Int> { some(x? + 1) } test "a" { f(none) }', 9),
    ('test "a" { let x = "abc".chars().reverse().join("") }', 8),
    ('test "a" { let x = 1.then() }', 3),
]

# Programs that build a value of N items. Both pass with --max-items N, and fail with one less at this place and
# with this message.
ITEMS = [
    ('test "a" { range(5, 12) }', 7, "1:17 range(5, 12)"),
    ('test "a" { [1, 2] + [3] }', 3, "1:19 this list"),
    ('test "a" { [1, 2].append(3) }', 3, "1:25 this list"),
    ('test "a" { var xs = [1, 2]\n  xs = xs.append(3) }', 3, "2:17 this list"),
    ('test "a" { var d = dict().set(1, 1)\n  d = d.set(2, 1) }', 2, "2:12 this dict"),
    ('test "a" { var d = dict().set(1, 1).set(2, 1)\n  d = d.set(2, 5) }', 2, "1:40 this dict"),
    ('test "a" { dict().set(1, 1).set(2, 1) }', 2, "1:32 this dict"),
    ('test "a" { var s = set().add(1)\n  s = s.add(2) }', 2, "2:12 this set"),
    ('test "a" { set().add(1).add(2) }', 2, "1:28 this set"),
    ('test "a" { "ab" + "cde" }', 5, "1:17 this String"),
    ('test "a" { ["ab", "c"].join("--") }', 7, "1:28 this String"),
    ('test "a" { "aé".bytes() }', 3, "1:23 this list"),
]

# How many calls each makes inside each other: `calls(n)` makes n. 99,999 are fine.
RECURSION = [
    ("fn f(n: Int) -> Int { if n == 1 { 0 } else { 1 + f(n - 1) } }", "1:51"),
    ("fn f(n: Int) -> Int { if n == 1 { 0 } else { match some(n) { some(m) -> f(m - 1), none -> 0 } } }", "1:74"),
    ("fn f(n: Int) -> Int { if n == 1 { 0 } else { g(n - 1)\n 0 } }\nfn g(n: Int) -> Int { if n == 1 { 0 } else { [f(n - 1)][0] } }", "1:47"),
]

# Programs that fit 32 MB of memory or don't. The first test may run out, and the second always passes.
HEAVY = {
    "ints": "var xs = []\n  for i in range(0, 90) { xs = xs.append(range(0, 50000)) }",
    "tuples": "var ys = []\n  for k in range(0, 50) { ys = ys.append(range(0, 20000).map(x -> (x, x))) }",
    "records": "var ys = []\n  for k in range(0, 50) { ys = ys.append(range(0, 20000).map(x -> P { x: x, y: x })) }",
    "cases": "var ys = []\n  for k in range(0, 50) { ys = ys.append(range(0, 20000).map(x -> some(x))) }",
    "strings": 'var ys = []\n  for k in range(0, 100) { ys = ys.append(range(0, 20000).map(x -> x.to_string() + "abcdefgh")) }',
    "long strings": 'var s = "0123456789"\n  for i in range(0, 16) { s = s + s }\n  var xs = []\n  for i in range(0, 400) { xs = xs.append(s + "a") }',
    "dicts": "var ys = []\n  for k in range(0, 40) { var d = dict()\n    for i in range(0, 20000) { d = d.set(i, i) }\n    ys = ys.append(d) }",
    "sets": "var ys = []\n  for k in range(0, 40) { var d = set()\n    for i in range(0, 20000) { d = d.add(i) }\n    ys = ys.append(d) }",
    "lambdas": "var ys = []\n  for k in range(0, 40) { ys = ys.append(range(0, 20000).map(x -> y -> x + y)) }",
    "a shared variable": "var xs = []\n  let f = x -> xs.count + x\n  for i in range(0, 90) { xs = xs.append(range(0, 50000)) }\n  f(1)",
}
LIGHT = {
    "dropped lists": "var n = 0\n  for i in range(0, 60) { n = n + range(0, 20000).map(x -> (x, x)).count }\n  expect n == 1200000",
    "dropped lambdas": "var n = 0\n  for i in range(0, 200) { var xs = range(0, 20000)\n    let f = x -> xs.count + x\n    xs = xs.append(1)\n    n = n + f(0) }\n  expect n == 4000200",
    "a shared tree": "var t = T { v: 0, kids: [] }\n  for i in range(0, 200) { t = T { v: i, kids: [t, t] } }\n  expect t.v == 199",
    "shared rows": "let row = range(0, 100000)\n  var g = []\n  for i in range(0, 100000) { g = g.append(row) }\n  expect g.count == 100000",
}
# The memory rule in numbers. With --max-memory 1, which is 21,845 items of 48 bytes, the interpreter in Kite
# passes these with this N and not with the next. Swift asks the system instead, so its limit isn't a number.
MEMORY = [
    ("let x = range(0, N)", 21844),
    ("let x = range(0, N).map(x -> (x, x))", 5461),
    ("let x = range(0, N).map(x -> x.to_string())", 21389),
    ("var d = dict()\n  for i in range(0, N) { d = d.set(i, i) }", 5461),
    ("var d = set()\n  for i in range(0, N) { d = d.add(i) }", 5461),
    ("let x = range(0, N).map(x -> y -> x)", 3403),
    ("for i in range(0, N) { start(i) }", 3328),
]
# Programs in which the memory is counted and found to be enough. The count must not move the place of a later
# failure, and a value past the limit on items has to fail there and not at the memory.
SETTLED = [
    ('fn key() -> Int { 0 }\ntest "a" { var d = dict()\n  for i in range(0, 5500) { d = d.set(i, i) }\n  d.set(key(), 9) }\n'
     'test "b" { while true, max 200000 { 1 } }\n', ("--max-memory", "2", "--max-steps", "200000")),
    ('test "a" { let x = range(0, 600000)\n  let y = range(0, 500000)\n  x + y }\n', ("--max-memory", "64")),
    ('test "a" { var s = "x"\n  for i in range(0, 14) { s = s + s }\n  range(0, 1000).join(s) }\n', ("--max-items", "100000000", "--max-memory", "8")),
    ('test "a" { var s = "x"\n  for i in range(0, 14) { s = s + s }\n  range(0, 1000).map(i -> s).join(1) }\n', ("--max-items", "100000000", "--max-memory", "8")),
]

# Loops whose work has to grow with N, and not with its square.
GROWTH = {
    "append": "var xs = []\n  for i in range(0, N) { xs = xs.append(i) }\n  expect xs.count == N",
    "append to a shared variable": "var xs = []\n  let f = x -> xs.count + x\n  for i in range(0, N) { xs = xs.append(i) }\n  expect f(0) == N",
    "xs[i] = v": "var xs = range(0, N)\n  for i in range(0, N) { xs[i] = i + 1 }\n  expect xs[N - 1] == N",
    "xs[i][j] = v": "var xs = [range(0, N), [0]]\n  for i in range(0, N) { xs[0][i] = i + 1 }\n  expect xs[0][N - 1] == N",
    "drop_last": "var xs = range(0, N)\n  for i in range(0, N) { xs = xs.drop_last() }\n  expect xs.count == 0",
    "dict.set": "var d = dict()\n  for i in range(0, N) { d = d.set(i, i) }\n  expect d.count == N",
    "set.add": "var s = set()\n  for i in range(0, N) { s = s.add(i) }\n  expect s.count == N",
    "best[i] from best[i - 1]": "var best = range(0, N).map(i -> 0)\n  for i in range(1, N) { best[i] = max(best[i - 1], i % 7) }\n  expect best[N - 1] == 6",
}

# App cores. `CORE` has an update for each way to fail, and for what one can do to another app.
CORE = """type S { n: Int, xs: List<Int> }
enum A { add(Int), index(Int), over, div, cap, deep, big, arm(Int), bad, spin(Int), ask(String), ask_bad, quiet, to(S, A), last(S, A), then_bad(S, A), start_bad, check(Int), answer(S, Int), later(Int), asked }
fn down(n: Int) -> Int { down(n + 1) }
fn update(s: S, a: A) -> Next<S, A> {
  match a {
    add(n) -> s.with(n: s.n + n)
    index(i) -> s.with(n: s.xs[i])
    over -> s.with(n: 9223372036854775807 + s.n)
    div -> s.with(n: s.n / 0)
    cap -> { while true, max 3 { } s }
    deep -> s.with(n: down(0))
    big -> s.with(xs: range(0, 1000001))
    arm(n) -> match n { some(_) -> s, none -> s }
    bad -> s.with(n: s.n + "a")
    spin(n) -> { var i = 0 while i < n, max 10000000 { i = i + 1 } s.with(n: i) }
    ask(u) -> s.then(http.get(u, on: add))
    ask_bad -> s.then(http.get("/x", on: add), 5)
    quiet -> s.then(http.post("/q", s.n))
    to(app, b) -> { app.send(b) s.with(n: s.n + 100) }
    last(app, b) -> app.send(b)
    then_bad(app, b) -> { app.send(b) 1 / 0 }
    start_bad -> { let b = start(s) b.send(ask("/n")) 1 / 0 }
    check(n) -> { expect s.n < n s }
    answer(app, n) -> { app.expect_effect(http.get("/a")) app.respond(n) 1 / 0 }
    later(f) -> s.then(http.get("/l", on: f)), asked -> { let next = s.then(http.get("/z")) let other = s.with(n: 9) 1 / 0 }
  }
}
"""
# Goes between CORE and the body. The test is on line 28 and its body starts on line 30.
TWO = 'test "a" {\n  let a = start(S { n: 1, xs: [5] }) let b = start(S { n: 1, xs: [5] })\n  '
FAILED = "failed and was rolled back: "
UNCHECKED = "28:1 the test ended with failed updates nobody checked:\n  "
UNHANDLED = "28:1 the test ended with effects nobody handled:\n  "
CHECK = '\ncheck each with app.expect_failure("part of the message")'
HANDLE = "\ncheck each with app.expect_effect and answer it with app.respond"
# An action, and the failure that its update leaves behind, with its place.
TRAPS = [
    ("index(3)", "index 3 is out of range for a list of 1 item(s)", "7:31"),
    ("over", "integer overflow in 9223372036854775807 + 1", "8:43"),
    ("div", "division by zero", "9:26"),
    ("cap", "while loop at 10:14 hit its cap of 3 iterations", "10:14"),
    ("deep", "recursion is deeper than 100000 calls", "3:30"),
    ("big", "range(0, 1000001) would hold 1000001 items; a value can hold at most 1000000 (--max-items)", "12:28"),
    ("arm(2)", "no arm matched 2", "13:15"),
    ("bad", "can't apply '+' to 1 and \"a\"", "14:26"),
    ("ask_bad", "then takes effects like http.get(url, on: action), not 5", "17:22"),
    ("check(0)", "expect s.n < n failed: it is false\n  left:  1\n  right: 0", "23:19"),
    ("spin(2000000)", "update(spin(2000000)) ran out of steps: it took more than 1000000 (--max-update-steps)", "15:56"),
    ("5", "no arm matched 5", "5:3"),
]
# The bodies of tests with two apps, and how each fails, or nothing.
ROLLBACKS = [
    # The state, the queue and what is checked stay. A failed update adds nothing but its failure.
    ('a.send(ask("/a")) a.expect_effect(http.get("/a")) a.send(ask("/b")) a.send(ask_bad) a.send(div) a.respond(4)'
     ' a.expect_effect(http.get("/b")) a.respond(5) a.expect_failure("not 5") a.expect_failure("zero") expect a.state.n == 10', []),
    # Neither does one that had its effects and its next state ready.
    ('a.send(asked) a.expect_failure("zero") expect a.state.n == 1', []),
    # Failures are checked in order, and those of one app don't show in the other.
    ('a.send(div) a.send(index(3)) b.send(over) a.expect_failure("zero") a.expect_failure("index 3") b.expect_failure("overflow")', []),
    ('a.send(div) a.send(index(3)) a.expect_failure("index")', ["30:48 the next failed update doesn't mention \"index\"\n+ actual   update(div) " + FAILED + "division by zero"]),
    # What an update sends to another app, or to its own, stays when it fails.
    ('a.send(then_bad(b, add(5))) a.expect_failure("zero") expect (a.state.n, b.state.n) == (1, 6)', []),
    ('a.send(then_bad(a, add(5))) a.expect_failure("zero") expect a.state.n == 6', []),
    ('a.send(to(a, add(5))) expect a.state.n == 101', []),
    ('a.send(then_bad(a, ask("/y"))) a.expect_failure("zero")', [UNHANDLED + 'http.get("/y", on: add)' + HANDLE]),
    ('a.send(then_bad(b, quiet)) b.expect_effect(http.post("/q", 1)) a.expect_failure("then_bad(<app>, quiet)")', []),
    # The inner update fails, and the outer one goes on.
    ('a.send(to(b, div)) b.expect_failure("update(div) failed and was rolled back: division") expect (a.state.n, b.state.n) == (101, 1)', []),
    ('a.send(then_bad(b, div)) a.expect_failure("then_bad") b.expect_failure("update(div)")', []),
    ('a.send(to(b, to(a, div))) a.expect_failure("zero") expect (a.state.n, b.state.n) == (101, 101)', []),
    # Checks that a failed update made stay made.
    ('b.send(ask("/a")) a.send(answer(b, 7)) a.expect_failure("zero") expect b.state.n == 8', []),
    # An update that fails in a respond. The effect is gone, and the next answer goes to the next effect.
    ('a.send(ask("/a")) a.send(ask("/b")) a.expect_effect(http.get("/a")) a.expect_effect(http.get("/b")) a.respond("x") a.respond(2)'
     ' a.expect_failure("can\'t apply") expect a.state.n == 3', []),
    # An app that a failed update started is checked at the end.
    ('a.send(start_bad) a.expect_failure("zero")', [UNHANDLED + 'http.get("/n", on: add)' + HANDLE]),
    # Effects come before failures, and the first app before the second.
    ('a.send(div) a.send(ask("/a")) b.send(quiet)', [UNHANDLED + 'http.get("/a", on: add)' + HANDLE]),
    ('b.send(quiet) a.send(div)', [UNCHECKED + "update(div) " + FAILED + "division by zero (at 9:26)" + CHECK]),
    ('a.send(div) a.send(over)', [UNCHECKED + "update(div) " + FAILED + "division by zero (at 9:26)\n  update(over) " + FAILED + "integer overflow in 9223372036854775807 + 1 (at 8:43)" + CHECK]),
    # Recursion and the item limit give back what they took.
    ('a.send(deep) a.send(deep) a.send(big) a.expect_failure("100000 calls") a.expect_failure("100000 calls") a.expect_failure("1000001 items") a.send(add(1)) expect a.state.n == 2', []),
]
# An update that gives another app a lambda which reads `xs`, and then fails to change `xs`. The lambda still sees
# the old value. Each is what `xs` is, and the statement that fails.
ESCAPED = [
    ("[1, [2, 3]]", "xs = xs.append()"), ("[1, [2, 3]]", "xs = xs.set(9, 1)"), ("[1, [2, 3]]", "xs = xs.drop_last(1)"),
    ("[1, [2, 3]]", "xs[1][5] = 3"), ("[1, [2, 3]]", 'xs[1]["a"] = 3'), ("[1, [2, 3]]", "xs[0][0] = 3"), ("[1, [2, 3]]", "xs[7] = 2"),
    ("[1, [2, 3]]", "xs = xs.add(2)"), ("[1, [2, 3]]", "xs = 1 / 0"), ("dict().set(1, 2)", "xs = xs.set(1)"),
    ("dict().set(1, 2)", "xs = xs.remove()"), ("set().add(1)", "xs = xs.add()"), ('"abc"', "xs = xs.append(1)"),
]
ESCAPE = """enum A { keep(Int), bad(Int) }
fn update(s: Int, a: A) -> Int { match a { keep(f) -> f, bad(app) -> { var xs = VALUE let f = x -> xs app.send(keep(f))
  CHANGE
  0 } } }
test "a" { let a = start(0) let b = start(0) a.send(bad(b)) a.expect_failure("update(bad(<app>)) failed") let f = b.state
  expect f(1) == VALUE }
"""

# More messages of the test host, without CORE. Each is a program and how its tests fail.
HOST = [
    ('test "a" { start() }', ["1:17 start takes one argument, the initial state"]),
    ('test "a" { start(1, 2) }', ["1:17 start takes one argument, the initial state"]),
    ('test "a" { start(state: 1) }', ["1:17 start takes one argument, the initial state"]),
    ('test "a" { http.put("/") }', ["1:16 http has no 'put'; it has get and post"]),
    ('test "a" { http.then(http.get("/")) }', ["1:16 http has no 'then'; it has get and post"]),
    ('test "a" { http.get() }', ["1:20 http.get takes (url, on: action); on: is optional"]),
    ('test "a" { http.get(1) }', ["1:20 http.get takes (url, on: action); on: is optional"]),
    ('test "a" { http.get("/", to: 1) }', ["1:20 http.get takes (url, on: action); on: is optional"]),
    ('test "a" { http.post("/") }', ["1:21 http.post takes (url, body, on: action); on: is optional"]),
    ('test "a" { http.post(1, "/") }', ["1:21 http.post takes (url, body, on: action); on: is optional"]),
    ('test "a" { http.get("/").then(http.get("/"), 1) }', ["1:30 then takes effects like http.get(url, on: action), not 1"]),
    ('test "a" { start(1).send() }', ["1:25 send takes one argument"]),
    ('test "a" { start(1).expect_effect(1, 2) }', ["1:34 expect_effect takes one argument"]),
    ('test "a" { start(1).respond() }', ["1:28 respond takes one argument"]),
    ('test "a" { start(1).expect_failure(text: "a") }', ["1:35 expect_failure takes one argument"]),
    ('test "a" { start(1).queue }', ["1:20 <app> has no field 'queue'"]),
    ('test "a" { start(1).map(2) }', ["1:24 <app> has no method 'map'"]),
    ('test "a" { start(1).send(2) }', ["1:25 app.send needs a top-level fn update(state, action)"]),
    ('test "a" { start(1).expect_failure(2) }', ["1:35 expect_failure takes part of the failure's message, as a String"]),
    ('test "a" { start(1).expect_failure("a \\"b\\"") }', ['1:35 expected a failed update mentioning "a \\"b\\"", but every update succeeded']),
    ('test "a" { start(1).expect_effect("/") }', ['1:34 expect_effect takes an effect, like http.get("/todos")']),
    ('test "a" { start(1).expect_effect(http.get("/", on: some)) }', ['1:34 expected http.get("/", on: some) but no unchecked effects are pending']),
    ('test "a" { start(1).respond(2) }', ["1:28 nothing to respond to; check an effect with app.expect_effect first"]),
    ('fn update(s: Int, a: Int) -> Int { s.then(http.post("/a", [1, 2], on: ok)) }\ntest "a" { let app = start(1) app.send(2) app.expect_effect(http.post("/a", [1])) }',
     ['2:60 the next effect doesn\'t match\n- expected http.post("/a", [1])\n+ actual   http.post("/a", [1, 2], on: ok)']),
    ('fn update(s: Int) -> Int { s }\ntest "a" { start(1).send(2) }',
     ['2:1 the test ended with failed updates nobody checked:\n  update(2) failed and was rolled back: expected 1 argument(s), got 2 (at 2:25)\ncheck each with app.expect_failure("part of the message")']),
    ('enum E { update }\ntest "a" { start(1).send(2) }',
     ['2:1 the test ended with failed updates nobody checked:\n  update(2) failed and was rolled back: update is not a function (at 2:25)\ncheck each with app.expect_failure("part of the message")']),
    # The text is looked for byte by byte, and an empty one is nowhere.
    ('fn update(s: Int, a: String) -> Int { 1 / 0 }\ntest "a" { let app = start(1) app.send("x") app.expect_failure("") }',
     ['2:63 the next failed update doesn\'t mention ""\n+ actual   update("x") failed and was rolled back: division by zero']),
]
# The e with an accent in two spellings. The Swift build finds one in the other, and this one doesn't.
SPELLINGS = 'fn update(s: Int, a: String) -> Int { 1 / 0 }\ntest "a" { let app = start(1) app.send("\u00e9") app.expect_failure("e\u0301") }\n'

# Tests with CORE and two apps: the body, the steps of its largest update, and those of the test.
UPDATES = [
    ('a.send(add(1))', 10, 28),
    ('a.send(ask("/a")) a.expect_effect(http.get("/a")) a.respond(3) expect a.state.n == 4', 11, 54),
    ('a.send(to(b, add(1)))', 25, 46),
    ('a.send(last(b, add(1)))', 17, 38),
    ('a.send(spin(10))', 73, 91),
    ('a.send(check(5))', 11, 29),
    ('a.send(to(b, to(a, to(b, add(1)))))', 55, 82),
    ('[1, 2, 3].map(n -> a.send(add(n)))', 10, 67),
]

# A file that --record changes, what it is afterwards, how many snapshots are written, and whether a test fails.
RECORDED = [
    ("a missing value", 'test "a" { expect 1 + 1 }\n', 'test "a" { expect 1 + 1 == 2 }\n', 1, False),
    ("a wrong value", 'test "a" { expect 1 + 1 == 3 }\n', 'test "a" { expect 1 + 1 == 2 }\n', 1, False),
    ("several on a line", 'test "a" { expect 1 expect 2 == 22222 expect [3] }\ntest "b" { expect 4 }\n',
     'test "a" { expect 1 == 1 expect 2 == 2 expect [3] == [3] }\ntest "b" { expect 4 == 4 }\n', 4, False),
    ("no newline at the end", 'test "a" { expect 1 == 1234567 }', 'test "a" { expect 1 == 1 }', 1, False),
    ("carriage returns", 'test "a" {\r\n  expect "a\\nb"\r\n  expect 2\r\n}\r\n',
     'test "a" {\r\n  expect "a\\nb" == "a\\nb"\r\n  expect 2 == 2\r\n}\r\n', 2, False),
    ("text before it", '// \u00e9\u20ac\U0001f600\ntest "\u00e9\U0001f600" { let s = "\u20ac" expect s + s }\n',
     '// \u00e9\u20ac\U0001f600\ntest "\u00e9\U0001f600" { let s = "\u20ac" expect s + s == "\u20ac\u20ac" }\n', 1, False),
    ("escapes", 'test "a" { expect "q\\" b\\\\ n\\n t\\t" + "" }\n', 'test "a" { expect "q\\" b\\\\ n\\n t\\t" + "" == "q\\" b\\\\ n\\n t\\t" }\n', 1, False),
    ("a test that fails first", 'test "a" { let x = 1 / 0 expect 1 }\ntest "b" { expect 2 expect 1 < 0 expect 3 }\n',
     'test "a" { let x = 1 / 0 expect 1 }\ntest "b" { expect 2 == 2 expect 1 < 0 expect 3 }\n', 1, True),
    ("a loop", 'test "a" { for i in [1, 1] { expect i } for i in [1, 2] { expect i == 7 } for i in [1, 2] { expect i == 1 } }\n',
     'test "a" { for i in [1, 1] { expect i == 1 } for i in [1, 2] { expect i == 1 } for i in [1, 2] { expect i == 1 } }\n', 2, True),
    ("a function called twice", 'fn f(n: Int) -> Int { expect n * 2\n  n }\ntest "a" { f(1) f(1) }\ntest "b" { f(2) }\ntest "c" { f(1) }\n',
     'fn f(n: Int) -> Int { expect n * 2 == 2\n  n }\ntest "a" { f(1) f(1) }\ntest "b" { f(2) }\ntest "c" { f(1) }\n', 1, True),
    ("an update that fails", 'fn update(s: Int, a: Int) -> Int { expect s + a\n  1 / 0 }\ntest "a" { let a = start(1) a.send(2) a.expect_failure("zero") expect a.state }\n',
     'fn update(s: Int, a: Int) -> Int { expect s + a == 3\n  1 / 0 }\ntest "a" { let a = start(1) a.send(2) a.expect_failure("zero") expect a.state == 1 }\n', 2, False),
    ("inside another", 'test "a" { expect 1 == if true { expect 2\n  3 } else { 4 } }\n', 'test "a" { expect 1 == if true { expect 2 == 2\n  3 } else { 4 } }\n', 1, True),
    ("inside the left side", 'test "a" { expect { expect 2\n  3 } }\n', 'test "a" { expect { expect 2 == 2\n  3 } == 3 }\n', 2, False),
    ("values that wrap", 'type P { name: String, items: List<Int> }\ntest "a" {\n\t  expect [P { name: "long enough to wrap", items: range(0, 40) }, P { name: "", items: [] }]\n}\n',
     'type P { name: String, items: List<Int> }\ntest "a" {\n\t  expect [P { name: "long enough to wrap", items: range(0, 40) }, P { name: "", items: [] }] == [\n'
     '\t    P {\n\t      name: "long enough to wrap",\n\t      items: [\n' + "".join(f"\t        {n},\n" for n in range(40)) +
     '\t      ],\n\t    },\n\t    P { name: "", items: [] },\n\t  ]\n}\n', 1, False),
    ("values of the host", 'enum A { got(Int) }\ntest "a" { expect 1.then(http.get("/a", on: got)) expect http.post("/b", [none]) expect () }\n'.replace(" expect ()", ""),
     'enum A { got(Int) }\ntest "a" { expect 1.then(http.get("/a", on: got)) == 1.then(http.get("/a", on: got)) expect http.post("/b", [none]) == http.post("/b", [none]) }\n', 2, False),
    ("nothing to write", 'test "a" { expect 1 == 1 expect 1 != 2 }\ntest "b" { expect 1 > 2 }\n', 'test "a" { expect 1 == 1 expect 1 != 2 }\ntest "b" { expect 1 > 2 }\n', 0, True),
    ("a file with an error", 'test "a" { expect nope }\n', 'test "a" { expect nope }\n', 0, True),
]
# The width at which a value wraps: the last text that fits and the first that doesn't, with and without a
# carriage return and a newline in it, which count as one character.
WRAPPED = ['test "a" {{ let s = [97, {}].decode_utf8() + "{}"\n  expect [s]\n}}\n'.format(start, "x" * n) for start in ("98", "13, 10", "10, 13", "13") for n in range(48, 62)]
WRAPPED += ['test "a" {{ let s = "{}"\n  expect some([s]) == 1\n}}\n'.format("x" * n) for n in range(44, 56)]
