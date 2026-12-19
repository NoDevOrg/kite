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
# Swift reads a carriage return and a newline as one character, which prints as it is.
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
