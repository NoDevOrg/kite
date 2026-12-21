#!/bin/sh
# Writes small sources that program-check.sh and seed-check.sh both compile and run.
set -eu
[ "$#" = 1 ] || { echo "usage: tools/small-programs.sh <folder>" >&2; exit 2; }
cd "$1"
# Failures that print a NUL. These files are made here because git would call them binary.
printf 'test "diff" { expect "a\0b" == "c" }\ntest "bare" { expect "a\0b" }\n' > nul.kite
printf 'fn update(s: Int, a: String) -> Int { if a == "x\0y" { 1 / 0 } else { s.then(http.get(a)) } }
test "action" { start(1).send("x\0y") }
test "effect" {
  let app = start(1)
  app.send("a\0b")
  app.expect_effect(http.get("a\0c"))
}
test "failure" {
  let app = start(1)
  app.send("x\0y")
  app.expect_failure("x\0y")
  app.expect_failure("\0z")
}\n' > app-nul.kite
# A carriage return and a newline are two characters, and print as they are.
printf 'fn update(s: Int, a: String) -> Int { if a == "go" { s.then(http.get("/a\r\\nb")) } else { 1 / 0 } }
test "action" { start(1).send("x\r\\ny") }
test "search" {
  let app = start(1)
  app.send("x\r\\ny")
  app.expect_failure("\\\\n")
}
test "effect" { start(1).send("go") }
test "diff" { expect "a\r\\nb" == "c" }
test "value" { expect ["\r\\n", "\r", "\\n\r"] }\n' > crlf.kite
# app.send uses whatever the global name `update` means.
printf 'fn update(s: Int) -> Int { s }\ntest "function" { start(1).send(2) }\n' > update-arity.kite
printf 'enum A { update(Int) }\ntest "case" { start(1).send(2) }\n' > update-case.kite
printf 'enum A { update }\ntest "plain case" { start(1).send(2) }\n' > update-plain.kite
printf 'enum A { update(Int, Int) }\ntest "pair" {\n  let app = start(1)\n  app.send(2)\n  expect app.state\n}\n' > update-pair.kite
# What the runtime keeps in one block or takes from a block that was given back. All of it passes.
cat > blocks.kite <<'END'
type Pair { left: Int, right: List<Int> }
fn upto(n: Int) -> List<Int> {
  var xs = []
  for i in range(0, n) { xs = xs.append(i) }
  xs
}
test "lists that grow past the room in their block" {
  var five = [0, 1, 2, 3, 4]
  var eight = [0, 1, 2, 3, 4, 5, 6, 7]
  var nine = [0, 1, 2, 3, 4, 5, 6, 7, 8]
  let shared = [five, eight, nine]
  five = five.append(5)
  eight = eight.append(8)
  nine = nine.append(9)
  expect five == range(0, 6)
  expect eight == range(0, 9)
  expect nine == range(0, 10)
  expect shared == [range(0, 5), range(0, 8), range(0, 9)]
  for i in range(6, 40) { five = five.append(i) }
  expect five == range(0, 40)
}
test "a list that grows by one item at a time" {
  var xs = [0]
  while xs.count < 10, max 10 { xs = xs.append(xs.count) }
  expect xs == range(0, 10)
}
test "two variables with one list that has room" {
  var xs = [0]
  for i in range(1, 8) { xs = xs.append(i) }
  let longer = xs
  xs = xs.append(8)
  let shorter = xs
  xs = xs.drop_last()
  expect xs == range(0, 8)
  expect longer == range(0, 8)
  expect shorter == range(0, 9)
}
test "lists that shrink and grow again" {
  for size in range(0, 24) {
    var xs = range(0, size)
    let before = xs
    for _ in range(0, size) { xs = xs.drop_last() }
    expect xs == []
    for i in range(0, 24) { xs = xs.append(2 * i) }
    expect xs == range(0, 24).map(i -> 2 * i)
    expect before == range(0, size)
  }
}
test "blocks that go from one kind of value to another" {
  for i in range(0, 200) {
    let text = "n" + i.to_string()
    let pair = Pair { left: i, right: upto(i % 11) }
    let add = n -> n + pair.left + pair.right.count
    let kept = (text, pair, some(add(1)), [text, text + "!"])
    expect kept == ("n" + i.to_string(), Pair { left: i, right: range(0, i % 11) }, some(1 + i + i % 11), [text, text + "!"])
  }
}
test "more blocks at once than the runtime keeps" {
  for _ in range(0, 3) {
    let pairs = range(0, 10000).map(i -> Pair { left: i, right: [i, i + 1] })
    expect pairs.fold(0, (sum, pair) -> sum + pair.right[1] - pair.left) == 10000
  }
}
END
# A constructor in front of `.then` is a value, and the call isn't one of the constructor.
printf 'test "case" { some.then(0) }\n' > case-then.kite
# A list that has room in its block still stops at the limit of 1,000,000 items.
printf 'test "append" {\n  var xs = range(0, 999990)\n  for i in range(0, 12) { xs = xs.append(i) }\n}\n' > full-list.kite
