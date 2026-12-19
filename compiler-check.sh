#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
kite=.build/release/kite

usage_error() {
  local status=0
  "$kite" "$@" > "$work/out" 2> "$work/error" || status=$?
  test "$status" -eq 2
  test ! -s "$work/out"
  grep -q 'usage: kite' "$work/error"
}

for emitter in emit-c emit-header emit-swift emit-ts; do
  usage_error "$emitter"
  usage_error "$emitter" examples/rules.kite --json
  usage_error "$emitter" examples/rules.kite --bogus
done

reject() {
  echo "$1" > "$work/bad.kite"
  if "$kite" emit-c "$work/bad.kite" > "$work/out" 2> "$work/error"; then
    echo "unexpectedly compiled $1" >&2
    exit 1
  fi
  test ! -s "$work/out"
  grep -qE 'bad.kite:[0-9]+:[0-9]+: error:' "$work/error"
}

reject 'fn f(x: Wat) -> Int { 0 }'
reject 'fn f(x: Int, x: Int) -> Int { x }'
reject 'fn f(ok: Int) -> Int { ok }'
reject 'fn f() -> Int { if true { 1 } }'
reject 'fn f() -> Int { if true { 1 } else { false } }'
reject 'fn f() -> Int { if 1 { 1 } else { 2 } }'
reject 'fn f() -> Int {}'
reject 'fn f() -> Int { 1 2 }'
reject 'fn f() -> Bool { 1 }'
reject 'fn f() -> Bool { true == 1 }'
reject 'fn f() -> Bool { true < false }'
reject 'fn f() -> Int { f() }'
reject 'fn f() -> Int { g() } fn g() -> Int { f() }'
reject 'fn f(g: Int) -> Int { g() } fn g() -> Int { 1 }'
reject 'fn f() -> Int { g(1) } fn g() -> Int { 1 }'
reject 'fn f() -> Int { g(true) } fn g(x: Int) -> Int { x }'
reject 'fn f() -> Int { g(x: 1) } fn g(x: Int) -> Int { x }'
reject 'fn f(x: Bool) -> Int { match x { true -> 1 } }'
reject 'fn f(x: Bool) -> Int { match x { true -> 1 true -> 2 false -> 3 } }'
reject 'fn f(x: Bool) -> Int { match x { true -> 1 false -> false } }'
reject 'enum E { a, b } fn f(x: E) -> Int { match x { a -> 1 } }'
reject 'enum E { a, b } fn f(x: E) -> Int { match x { true -> 1 false -> 2 } }'
reject 'enum E { a, b } fn f(x: E) -> Int { match x { a -> 1 typo -> 2 } }'
reject 'enum E { a, b } enum F { c } fn f(x: E) -> Int { match x { c -> 1 _ -> 2 } }'
reject 'fn f() -> Int { true + 2 }'
grep -Fq '+ needs two Int operands' "$work/error"
reject 'fn f() -> Int { 1 - false }'
grep -Fq -- '- needs two Int operands' "$work/error"
reject 'fn f() -> Bool { 1 + 2 }'
grep -Fq 'expected Bool result, found Int' "$work/error"
reject 'fn f() -> Int { 1 * 2 }'
grep -Fq 'unsupported operator *' "$work/error"
reject 'fn f() -> Int { 1 } fn g() -> Int { false }'
reject 'type T { a: Int, a: Int } fn f() -> Int { 1 }'
reject 'type T { a: Int } enum T { one } fn f() -> Int { 1 }'
reject 'enum Bool { yes } fn f() -> Int { 1 }'
reject 'type Int { x: Bool } fn f() -> Int { 1 }'
reject 'enum E {} fn f() -> Int { 1 }'
reject 'type T {} fn f() -> Int { 1 }'
reject 'enum E<T> { a } fn f() -> Int { 1 }'
reject 'type T<X> { x: Int } fn f() -> Int { 1 }'
reject 'enum E { a(Int, Bool) } fn f() -> Int { 1 }'
reject 'enum E { a(E) } fn f() -> Int { 1 }'
reject 'enum E { a(F) } enum F { b(Int) } fn f() -> Int { 1 }'
reject 'type T { x: E } enum E { a(Int) } fn f() -> Int { 1 }'
reject 'enum E { a(Int), b } fn f(x: E) -> Bool { x == b }'
reject 'enum E { a(Int) } fn f() -> E { a }'
reject 'enum E { a(Int), b } fn f() -> E { b() }'
reject 'enum E { a(Int) } fn f() -> E { a(true) }'
reject 'enum E { a(Int) } fn f(x: E) -> Int { match x { a -> 1 } }'
reject 'enum E { a(Bool) } fn f(x: E) -> Int { match x { a(true) -> 1 _ -> 0 } }'
reject 'enum F { b } enum E { a(F) } fn f(x: E) -> Int { match x { a(b) -> 1 _ -> 0 } }'
reject 'enum E { a(Int) } fn g() -> Int { 1 } fn f(x: E) -> Int { match x { a(g) -> g() } }'
reject 'enum E { min } fn f() -> E { min }'
reject 'fn f() -> Int { none }'
reject 'fn f() -> Option<Int> { some }'
reject 'fn f() -> Option<Int> { some(false) }'
reject 'fn f() -> Result<Bool, Int> { err(true) }'
reject 'fn f() -> Option<Int> { ok(1) }'
reject 'fn f() -> Option<Int, Bool> { none }'
reject 'fn f() -> Option<Option<Int>> { none }'
reject 'fn f() -> Int { match some(1) { some(x) -> x none -> 0 } }'
reject 'fn f(o: Option<Int>) -> Int { match o { some -> 1 none -> 0 } }'
reject 'fn f(o: Option<Int>) -> Bool { match o { some(x) -> true } }'
reject 'fn f(o: Option<Bool>) -> Option<Int> { if true { o } else { none } }'
reject 'fn f(o: Option<Bool>) -> Int { g(o) } fn g(n: Option<Int>) -> Int { 0 }'
reject 'fn f(e: HttpError) -> Int { e.status }'
reject 'enum E { a } enum F { b } fn f() -> Bool { a == b }'
reject 'enum E { a, b } fn f() -> Bool { a < b }'
reject 'type T { a: Int } fn f(t: T) -> Int { t.b }'
reject 'type T { a: Int } fn f() -> T { T { a: 1, a: 2 } }'
reject 'type T { a: Int } fn f() -> T { T { a: true } }'
reject 'type T { a: Int } type U { a: Int } fn f(t: T) -> U { t }'
reject 'type T { a: Int } fn f(t: T) -> T { if true { t } else { 0 } }'
reject 'type T { a: Int } fn f(t: T) -> Bool { t == t }'
reject 'type T { a: Int } fn f(t: T) -> Int { if true { t } else { t } }'
reject 'type T { t: T } fn f() -> Int { 1 }'
grep -Fq 'nesting' "$work/error"
reject 'type T { u: U } type U { t: T } fn f() -> Int { 1 }'
reject 'type A { b: B } type B { c: C } type C { x: Int } fn f() -> Int { 1 }'
reject 'type A { x: Option<Int> } fn f(a: A) -> A { a }'
grep -Fq 'flat record' "$work/error"
reject 'type A { x: Option<Int> } fn f(a: List<A>) -> Int { 0 }'
grep -Fq 'flat records' "$work/error"
reject 'type B { t: T } type T { x: Int } fn f(a: List<B>) -> Int { 0 }'
reject 'type B { t: T } type T { x: Int } fn f(a: B) -> B { a }'
reject 'type T { x: Option<Int> } fn f() -> Int { T { x: none }.x }'
grep -Fq 'flat record' "$work/error"
reject 'type T { x: Option<Option<Int>> } fn f() -> Int { 0 }'

cat > "$work/test.kite" <<'KITE'
fn switch(int: Int, register: Bool, unused: Int) -> Bool {
  int == int && (int >= 9007199254740993 || !register)
}
type Keywords { int: Int, register: Bool }
fn keywords() -> Keywords { Keywords { register: true, int: 42 } }
fn zero() -> Int { 0 }
fn forward(x: Bool) -> Int { match choose(x) { cold -> 10 hot -> 20 } }
fn choose(x: Bool) -> Mode { match x { true -> hot false -> cold } }
fn check(x: Bool) -> Bool { x && match choose(x) { hot -> true _ -> false } }
enum Mode { cold, hot }
type Input { mode: Mode, count: Int }
fn pick(x: Input, y: Mode) -> Mode { if x.count > 1 && x.mode == hot { y } else { hot } }
KITE
"$kite" emit-c "$work/test.kite" > "$work/test.c"
cat >> "$work/test.c" <<'C'
int main(void) {
  return kiter_0_keywords() != 42 || !kiter_1_keywords()
    || kite_forward(1) != 20 || kite_forward(0) != 10 || !kite_check(1) || kite_check(0)
    || kite_pick(1, 2, 0) || kite_pick(0, 2, 0) != 1 || kite_zero() || kite_switch(9007199254740992LL, 1, 0)
    || !kite_switch(9007199254740993LL, 1, 0) || !kite_switch(0, 0, 0);
}
C
clang -std=c11 -Wall -Wextra -Werror -Wno-tautological-compare "$work/test.c" -o "$work/test"
"$work/test"

reject "type List { a: Int } fn f() -> Int { 1 }"
grep -Fq "type 'List' is reserved" "$work/error"
reject 'fn f(x: List<Int>) -> List<Int> { x }'
grep -Fq 'cannot return a list' "$work/error"
reject 'fn f(x: List<Bool>) -> Int { 0 }'
grep -Fq 'list elements must be Int or flat records' "$work/error"
reject 'fn f(x: List<Int>, y: List<Int>) -> Int { 0 }'
grep -Fq 'one list' "$work/error"
reject 'type T { a: Int } fn f(x: List<Int>, y: T) -> Int { 0 }'
grep -Fq 'only scalar' "$work/error"
reject 'fn f(x: List<Int>, y: Option<Int>) -> Int { 0 }'
grep -Fq 'only scalar' "$work/error"
reject 'fn f(x: List<Int>) -> Int { x.fold(false, (a,b) -> b) }'
grep -Fq 'fold seed must be Int' "$work/error"
reject 'fn f(x: List<Int>) -> Int { x.fold(0, (a,b) -> true) }'
grep -Fq 'fold body must match' "$work/error"
reject 'fn f(x: List<Int>) -> Int { x.fold(0, (_,_) -> 0) }'
grep -Fq 'distinct fold parameters' "$work/error"
reject 'fn f(x: List<Int>) -> Int { x.fold(0, (a) -> a) }'
grep -Fq 'two-parameter lambda' "$work/error"
reject 'fn f(x: List<Int>) -> Int { x.fold(0, (a,b) -> f(x)) }'
grep -Fq 'recursive call' "$work/error"
reject 'fn f(x: List<Int>) -> Int { x.fold(0, (f,b) -> f(x)) }'
grep -Fq 'direct function call' "$work/error"
reject 'fn f(x: List<Int>) -> Int { if true { x } else { x } }'
grep -Fq 'list expression' "$work/error"
reject 'fn f(x: List<Int>) -> Int { match true { true -> x false -> x } }'
grep -Fq 'list expression' "$work/error"
reject 'fn f(xs: List<Int>) -> Int { xs[0] }'
grep -Fq 'unsupported expression' "$work/error"
reject 'fn f() -> Int { [1].fold(0, (a,x) -> x) }'
grep -Fq 'unsupported expression' "$work/error"
reject 'fn f(xs: List<Int>) -> Int { xs.fold(0, max) }'
grep -Fq 'two-parameter lambda' "$work/error"
reject 'fn f(xs: List<Int>) -> Int { xs.fold(0, (xs,x) -> xs.fold(0, (a,b) -> a)) }'
grep -Fq 'fold needs a list' "$work/error"

reject 'enum E { a, b } fn f(xs: List<Int>) -> E { xs.fold(a, (acc,x) -> b) }'
grep -Fq 'fold seed must be Int or a record' "$work/error"
reject 'enum E { a(Int) } fn f(xs: List<E>) -> Int { 0 }'
grep -Fq 'list elements must be Int or flat records' "$work/error"
reject 'type A { n: Int } type B { n: Int } fn f(xs: List<A>) -> A { xs.fold(A { n: 0 }, (acc,x) -> B { n: x.n }) }'
grep -Fq 'fold body must match' "$work/error"
reject 'type A { n: Int } type B { n: Int } fn g(xs: List<B>) -> Int { 0 } fn f(xs: List<A>) -> Int { g(xs) }'
grep -Fq 'expected List<B>, found List<A>' "$work/error"
