#!/usr/bin/env bash
# What `expect` accepts, what a failure says, and when the source file is written.
set -euo pipefail
cd "$(dirname "$0")"
# Put the tools pinned in mise.toml on PATH. The script changes directory later.
eval "$(mise env -s bash)"
kite="$PWD/.build/release/kite"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cd "$work"

report() { "$kite" test "$1" --json "${@:2}" > report.json || true; }
counts() { jq -e --argjson p "$1" --argjson f "$2" --argjson w "$3" \
  '.passed == $p and .failed == $f and .snapshots_written == $w' report.json >/dev/null; }

# Comparisons and logical operations assert a Bool without parentheses.
cat > asserts.kite <<'KITE'
fn big(n: Int) -> Bool { n > 10 }
test "and" { expect big(11) && big(12) }
test "or" { expect big(1) || big(12) }
test "not equal" { expect 1 != 2 }
test "not" { expect !big(1) }
test "less" { expect 1 + 1 < 3 }
test "old parenthesized forms" {
  expect (big(11) && big(12)) == true
  expect (1 != 2) == true
  expect 1 != 2 == true
}
test "equality still splits at the last ==" {
  expect [1, 2].map(x -> x == 1) == [true, false]
  expect if 1 == 1 { 2 } else { 3 } == 2
  expect (1 == 1)
}
KITE
cp asserts.kite before.kite
report asserts.kite
counts 7 0 0
cmp asserts.kite before.kite

# A false assertion fails and names both sides of a comparison.
cat > false.kite <<'KITE'
test "and" { expect 1 < 2 && 2 < 1 }
test "less" { expect 2 + 3 < 4 }
test "not equal" { expect [1] != [1] }
test "not" { expect !true }
test "not a bool" { expect 1 < 2 && 3 }
KITE
cp false.kite before.kite
report false.kite
counts 0 5 0
cmp false.kite before.kite
jq -e '[.failures[].message] | (.[0] | contains("it is false"))
  and (.[1] | contains("left:  5") and contains("right: 4"))
  and (.[2] | contains("left:  [1]"))
  and (.[3] | contains("it is false"))
  and (.[4] | contains("Bool"))' report.json >/dev/null

# A bare expect fails without --record, shows the value and leaves the file alone.
cat > bare.kite <<'KITE'
test "sum" { expect 1 + 1 }
test "list" {
  expect [1, 2].map(x -> x + 1)
}
test "wrong" { expect 1 + 1 == 3 }
KITE
cp bare.kite before.kite
report bare.kite
counts 0 3 0
cmp bare.kite before.kite
jq -e '.failures[0].message | contains("nothing to compare with") and contains("--record") and contains("2")' report.json >/dev/null
"$kite" test bare.kite > plain.txt || true
cmp bare.kite before.kite
! grep -q 'wrote' plain.txt

# --record writes new values and replaces wrong ones, and the file then passes without it.
report bare.kite --record
counts 3 0 3
grep -Fq 'expect 1 + 1 == 2' bare.kite
grep -Fq 'expect [1, 2].map(x -> x + 1) == [2, 3]' bare.kite
! grep -Fq '== 3' bare.kite
cp bare.kite recorded.kite
report bare.kite
counts 3 0 0
cmp bare.kite recorded.kite

# --record never writes for an assertion.
cp false.kite before.kite
report false.kite --record
counts 0 5 0
cmp false.kite before.kite

# An `==` inside the right side isn't where the comparison splits, so --record keeps what follows it.
cat > inner.kite <<'KITE'
test "if" { let x = 1 expect 5 == if x == 1 { 3 } else { 4 } }
test "match" { expect 5 == match 1 == 1 { true -> 3, false -> 4 } }
test "chain" { expect 1 == 1 == if 1 == 2 { true } else { false } }
KITE
report inner.kite
counts 0 3 0
jq -e '[.failures[].message | split("\n")[0]] ==
  ["expect 5 failed", "expect 5 failed", "expect 1 == 1 failed"]' report.json >/dev/null
report inner.kite --record
counts 3 0 3
cat > recorded.kite <<'KITE'
test "if" { let x = 1 expect 5 == 5 }
test "match" { expect 5 == 5 }
test "chain" { expect 1 == 1 == true }
KITE
cmp inner.kite recorded.kite

# A pattern's number has to fit in an Int, as a literal's does.
cat > large.kite <<'KITE'
fn f(n: Int) -> Int {
  match n { 9223372036854775807 -> 1, -9223372036854775807 -> 2, -9223372036854775808 -> 3, _ -> 4 }
}
KITE
status=0
"$kite" check large.kite > large.txt || status=$?
[ "$status" = 1 ]
[ "$(cat large.txt)" = "large.kite:2:67: error: integer literal 9223372036854775808 is too large" ]

# The largest --max-steps is no limit. Its sum with the steps before a test isn't an Int.
printf 'test "a" { expect 1 == 1 }\ntest "b" { expect 2 == 2 }\n' > steps.kite
report steps.kite --max-steps 9223372036854775807
counts 2 0 0
