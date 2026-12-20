"""Compares `emit-c`, `emit-header`, `emit-swift` and `emit-ts` of `<driver>` with those of `kite`: stdout,
stderr and exit status. The driver is compiler/main.c with the compiled parts of the compiler.

usage: python3 tools/typedcheck.py <driver> scripts|errors|runs|nesting|limits
       python3 tools/typedcheck.py <driver> files <count> <joined.kite>
       python3 tools/typedcheck.py <driver> programs|mutations|tokens <count> <seed>
       python3 tools/typedcheck.py <lexer.kite> interpreter <part.kite>...

`files` reads every .kite file that git tracks, and <count> is how many there should be. It also compiles each
function of those files by itself. `programs` writes random typed programs that compile, and `mutations` puts
one thing that is wrong into each. The same count and seed give the same inputs. `interpreter` takes the parts
of the compiler in their order, and runs them with `kite test`.
"""

import collections
import glob
import os
import random
import re
import shlex
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import parsecheck
import census
import pins
from lexcheck import KITE, MAX_ITEMS, REFERENCE, ROOT, calls_in_interpreter, expect_count, first_difference, is_utf8
from lexcheck import over_the_limit, read, run, tracked

COMMANDS = ("emit-c", "emit-header", "emit-swift", "emit-ts")


class Comparison:
    """Runs the four commands of both builds on many inputs side by side."""

    def __init__(self, driver, group=None, pinned=lambda name: not pins.is_compiler(name)):
        self.driver = driver
        self.scratch = tempfile.TemporaryDirectory()
        self.pins = pins.of(group) if group else None
        self.pinned = pinned

    def write(self, i, data):
        path = os.path.join(self.scratch.name, f"{i}.kite")
        with open(path, "wb") as file:
            file.write(data)
        return path

    def one(self, path, name=None):
        """The error without its path, or None, and the sizes of the four outputs. Then what differs, or None.
        Without a reference, the driver's result stands for it, and each is checked against its pin."""
        error, sizes, problems = None, [], []
        for command in COMMANDS:
            kite = run(self.driver, command, path)
            swift = run(REFERENCE, command, path) if REFERENCE else kite
            if self.pins and name is not None:
                self.pins.check(name, [command, path], swift, pinned=self.pinned(name))
            out, err, status = swift
            start = f"{path}:".encode()
            good = out.endswith(b"\n") and not err if status == 0 else (
                status == 1 and not out and err.startswith(start) and err.endswith(b"\n") and b": error: " in err)
            if not good:
                sys.exit(f"kite {command} {path} exited with {status}\n{out[:500]!r}\n{err[:2000]!r}")
            if command != COMMANDS[0] and error != (err[len(start):-1] if err else None):
                sys.exit(f"kite {command} {path} gives another error than kite {COMMANDS[0]}")
            error = err[len(start):-1] if err else None
            sizes.append(len(out))
            if swift != kite:
                problems.append(
                    f"{command} stdout:\n{first_difference(out, kite[0])}\nstderr:\n{first_difference(err, kite[1])}\nexit status: {status} and {kite[2]}")
        return (error, sizes), "\n".join(problems) or None

    def paths(self, named):
        """Compares both on (name, path) pairs. Returns the error and the sizes for each."""
        with ThreadPoolExecutor(os.cpu_count()) as pool:
            results = list(pool.map(lambda pair: self.one(pair[1], pair[0]), named))
        different = 0
        for (name, path), (_, problem) in zip(named, results):
            if problem:
                different += 1
                if different <= 5:
                    kept = os.path.join(tempfile.gettempdir(), f"typed-{different}.kite")
                    if os.path.isfile(path):
                        with open(path, "rb") as source, open(kept, "wb") as copy:
                            copy.write(source.read())
                    print(f"{name} differs (its input is in {kept})\n{problem}")
        if different:
            sys.exit(f"{different} of {len(named)} inputs differ")
        return [result for result, _ in results]

    def data(self, named):
        """The same for (name, bytes) pairs."""
        return self.paths([(name, self.write(i, data)) for i, (name, data) in enumerate(named)])


# A source for each place in the Swift code that throws, by the function it is in and the message as written
# there, with the place and the message of the error. The places with the same message count up from the top.
# What is written out here keeps two compilers that are wrong in the same way from passing.
ERRORS = {
    "compile: issue.message": [
        ("fn f() -> Int { x }", "1:17", "unknown name 'x'; did you mean 'f'?"),
        # The checker's first error in the order of the file, whatever the typed compiler would say.
        ("fn f() -> String { 1 }\nfn g() -> Int { y }", "2:17", "unknown name 'y'; did you mean 'f'?"),
    ],
    "compile: expected a function": [
        ("", "1:1", "expected a function"), ("type T { x: Int }", "1:1", "expected a function"), ('test "a" { }', "1:1", "expected a function"),
    ],
    "visit: recursive call to \\(name)": [
        ("fn f() -> Int { f() }", "1:1", "recursive call to f"),
        ("fn f() -> Int { h() }\nfn g() -> Int { f() }\nfn h() -> Int { g() }", "1:1", "recursive call to f"),
        # The walk takes the callees by name, so `a` comes first.
        ("fn f() -> Int { z() + a() }\nfn z() -> Int { z() }\nfn a() -> Int { a() }", "3:1", "recursive call to a"),
        ("fn z() -> Int { 1 }\nfn f() -> Int { z() + b() }\nfn b() -> Int { z() - c() }\nfn c() -> Int { b() }", "3:1", "recursive call to b"),
        ("fn f() -> Int { if false { f() } else { 1 } }", "1:1", "recursive call to f"),
    ],
    "constructor: \\(name) needs a concrete Option or Result type": [
        ("fn f() -> Int { none }", "1:17", "none needs a concrete Option or Result type"),
        ("fn f() -> Option<Int> { some(some(1)) }", "1:34", "some needs a concrete Option or Result type"),
        ("fn f() -> Int { match some(1) { some(x) -> x, none -> 0 } }", "1:27", "some needs a concrete Option or Result type"),
        ("fn f(o: Option<Int>) -> Bool { o == none }", "1:37", "none needs a concrete Option or Result type"),
        ("enum E { a(Int) }\nfn f() -> E { a(none) }", "2:17", "none needs a concrete Option or Result type"),
        ("type T { x: Int }\nfn f() -> T { T { x: none } }", "2:22", "none needs a concrete Option or Result type"),
        ("fn f(xs: List<Int>) -> Int { xs.fold(none, (a, x) -> a) }", "1:38", "none needs a concrete Option or Result type"),
        ("fn f(xs: List<Int>) -> Int { xs.fold(0, (a, x) -> none) }", "1:51", "none needs a concrete Option or Result type"),
    ],
    "constructor: \\(name) is not a case of \\(type)": [
        ("fn f() -> Option<Int> { ok(1) }", "1:27", "ok is not a case of Option<Int>"),
        ("enum E { one(Int) }\nfn f() -> E { none }", "2:15", "none is not a case of E"),
        ("fn f() -> Result<Int, Bool> { some(1) }", "1:35", "some is not a case of Result<Int, Bool>"),
    ],
    "constructor: \\(name) needs one positional value": [
        ("fn f() -> Option<Int> { some }", "1:25", "some needs one positional value"),
        ("enum E { a(Int) }\nfn f() -> E { a }", "2:15", "a needs one positional value"),
        ("enum E { a(Int) }\nfn f() -> E { a(x: 1) }", "2:16", "a needs one positional value"),
        ("enum E { a(Int) }\nfn f() -> E { a(1 * 2, 3) }", "2:16", "a needs one positional value"),
    ],
    "constructor: \\(name) needs \\(payload.name)": [
        ("fn f() -> Option<Int> { some(false) }", "1:29", "some needs Int"), ("fn f() -> Result<Bool, Int> { err(true) }", "1:34", "err needs Int"),
        ("enum F { b }\nenum E { a(F) }\nfn f() -> E { a(1) }", "3:16", "a needs F"), ("fn f() -> Result<Bool, Int> { ok(1) }", "1:33", "ok needs Bool"),
    ],
    "constructor: \\(name) takes no value": [
        ("enum E { a(Int), b }\nfn f() -> E { b() }", "2:16", "b takes no value"), ("fn f() -> Option<Int> { none(1 * 2) }", "1:29", "none takes no value"),
    ],
    "emit: expected \\(result.name) result, found \\(body.type.name)": [
        ("fn f() -> Bool { 1 }", "1:1", "expected Bool result, found Int"),
        # The type of a result comes after its body, and before the next function.
        ("fn f() -> Int { 1 }\n\n  fn g() -> Int { false }\nfn h() -> Int { 1 * 1 }", "3:3", "expected Int result, found Bool"),
        ("type T { a: Int }\ntype U { a: Int }\nfn f(t: T) -> U { t }", "3:1", "expected U result, found T"),
        ("fn f(xs: List<Int>) -> Int { xs }", "1:1", "expected Int result, found List<Int>"),
        ("type T { o: Option<Bool>, x: Int }\nfn f(t: T) -> Option<Int> { t.o }", "2:1", "expected Option<Int> result, found Option<Bool>"),
    ],
    "match: match needs Bool or an enum": [
        ("fn f(x: Int) -> Int { match x { _ -> 1 } }", "1:23", "match needs Bool or an enum"),
        ("type T { a: Int }\nfn f(t: T) -> Int { match t { _ -> 1 } }", "2:21", "match needs Bool or an enum"),
        ("fn f(t: List<Int>) -> Int { match t { _ -> 1 } }", "1:29", "match needs Bool or an enum"),
    ],
    "match: expected one payload in \\(subject.type.name) pattern": [
        ("enum E { a(Int) }\nenum F { c(Int) }\nfn f(x: E) -> Int { match x { c(_) -> 1, _ -> 0 } }", "3:21", "expected one payload in E pattern"),
        ("fn f(x: Option<Int>) -> Int { match x { ok(_) -> 1, _ -> 0 } }", "1:31", "expected one payload in Option<Int> pattern"),
    ],
    "match: expected a binding or _": [
        ("enum E { a(Bool) }\nfn f(x: E) -> Int { match x { a(true) -> 1, _ -> 0 } }", "2:21", "expected a binding or _"),
        ("enum F { b }\nenum E { a(F) }\nfn f(x: E) -> Int { match x { a(b) -> 1, _ -> 0 } }", "3:21", "expected a binding or _"),
        ("enum E { a(Int), c }\nfn f(x: E) -> Int { match x { a(c) -> 1, _ -> 0 } }", "2:21", "expected a binding or _"),
        ("enum E { a(Int) }\nfn f(x: E) -> Int { match x { a(none) -> 1, _ -> 0 } }", "2:21", "expected a binding or _"),
    ],
    "match: expected a payload-free case of \\(subject.type.name)": [
        ("fn f(o: Option<Int>) -> Int { match o { x -> 1 } }", "1:31", "expected a payload-free case of Option<Int>"),
        ("enum E { a(Int), b }\nenum F { c }\nfn f(x: E) -> Int { match x { c -> 1, _ -> 0 } }", "3:21", "expected a payload-free case of E"),
    ],
    "match: expected a case of \\(subject.type.name), found \\(name)": [
        ("enum E { a, b }\nenum F { c }\nfn f(x: E) -> Int { match x { c -> 1, _ -> 2 } }", "3:21", "expected a case of E, found c"),
        ("enum E { a, b }\nfn f(x: E) -> Int { match x { a -> 1, other -> 2 } }", "2:21", "expected a case of E, found other"),
        ("fn f(x: Bool) -> Int { match x { y -> 1 } }", "1:24", "expected a case of Bool, found y"),
    ],
    "match: unsupported pattern for \\(subject.type.name)": [
        ("enum E { a, b }\nfn f(x: E) -> Int { match x { true -> 1, _ -> 2 } }", "2:21", "unsupported pattern for E"),
        ("fn f(x: Bool) -> Int { match x { 1 -> 1, _ -> 2 } }", "1:24", "unsupported pattern for Bool"),
        ("fn f(x: Bool) -> Int { match x { some(_) -> 1, _ -> 2 } }", "1:24", "unsupported pattern for Bool"),
        ('fn f(x: Option<Int>) -> Int { match x { "s" -> 1, _ -> 2 } }', "1:31", "unsupported pattern for Option<Int>"),
        ("fn f(x: Bool) -> Int { match x { (true, _) -> 1, _ -> 2 } }", "1:24", "unsupported pattern for Bool"),
        # The pattern of an arm comes after the body of the arm before it.
        ("fn f(x: Bool) -> Int { match x { true -> 1 * 1, 1 -> 1, _ -> 2 } }", "1:44", "unsupported operator *"),
    ],
    "match: duplicate match case": [
        ("fn f(x: Bool) -> Int { match x { true -> 1, true -> 1 * 2, false -> 3 } }", "1:24", "duplicate match case"),
        ("fn f(x: Option<Int>) -> Int { match x { some(a) -> 1, some(_) -> 2, none -> 3 } }", "1:31", "duplicate match case"),
    ],
    "match: unsupported list expression": [
        ("fn f(x: List<Int>) -> Int { match true { true -> x, false -> 1 * 2 } }", "1:29", "unsupported list expression"),
        ("fn f(x: List<Int>) -> Int { match true { true -> 1, false -> x } }", "1:29", "unsupported list expression"),
    ],
    "match: match arms have different types": [
        ("fn f(x: Bool) -> Int { match x { true -> 1, false -> false } }", "1:24", "match arms have different types"),
    ],
    "fold: fold needs a list": [
        ("fn f(x: Int) -> Int { x.fold(1) }", "1:29", "fold needs a list"),
    ],
    "fold: fold needs a seed and a two-parameter lambda": [
        ("fn f(x: List<Int>) -> Int { x.fold(1 * 1) }", "1:35", "fold needs a seed and a two-parameter lambda"),
        ("fn f(x: List<Int>) -> Int { x.fold() }", "1:35", "fold needs a seed and a two-parameter lambda"),
        ("fn f(x: List<Int>) -> Int { x.fold(0, (a, b, c) -> a) }", "1:35", "fold needs a seed and a two-parameter lambda"),
        ("fn f(x: List<Int>) -> Int { x.fold(0, a -> a) }", "1:35", "fold needs a seed and a two-parameter lambda"),
        ("fn f(x: List<Int>) -> Int { x.fold(by: 0, (a, b) -> a) }", "1:35", "fold needs a seed and a two-parameter lambda"),
        ("fn f(x: List<Int>) -> Int { x.fold((a, b) -> a, 0) }", "1:35", "fold needs a seed and a two-parameter lambda"),
        ("fn f(x: List<Int>) -> Int { x.fold(0, 1, (a, b) -> a) }", "1:35", "fold needs a seed and a two-parameter lambda"),
    ],
    "fold: expected distinct fold parameters": [
        ("fn f(x: List<Int>) -> Int { x.fold(1 * 1, (a, a) -> a) }", "1:35", "expected distinct fold parameters"),
    ],
    "fold: fold seed must be Int or a record": [
        ("fn f(x: List<Int>) -> Int { x.fold(true, (a, b) -> 1 * 1) }", "1:35", "fold seed must be Int or a record"),
        ("fn f(x: List<Int>) -> Int { x.fold(x, (a, b) -> a) }", "1:35", "fold seed must be Int or a record"),
    ],
    "fold: fold body must match seed type \\(seed.type.name)": [
        ("fn f(x: List<Int>) -> Int { x.fold(0, (a, b) -> a == b) }", "1:35", "fold body must match seed type Int"),
        ("type T { a: Int }\nfn f(x: List<T>) -> T { x.fold(T { a: 1 }, (a, b) -> b.a) }", "2:31", "fold body must match seed type T"),
    ],
    "lower: expected a parameter or case, found \\(name)": [
        ("fn f() -> Int { f }", "1:17", "expected a parameter or case, found f"), ("fn f() -> Int { abs }", "1:17", "expected a parameter or case, found abs"),
        # A name from an arm is gone after it.
        ("fn v() -> Int { 1 }\nfn f(o: Option<Int>) -> Int { match o { some(v) -> v, none -> v } }", "2:63", "expected a parameter or case, found v"),
        ("fn v() -> Int { 1 }\nfn f(xs: List<Int>) -> Int { xs.fold(0, (v, x) -> v) + v }", "2:56", "expected a parameter or case, found v"),
    ],
    "lower: unknown field \\(value.type.name).\\(field)": [
        ("type T { a: Int }\nfn f(t: T) -> Int { t.b }", "2:22", "unknown field T.b"), ("fn f(t: Int) -> Int { t.b }", "1:24", "unknown field Int.b"),
        ("fn f(t: List<Int>) -> Int { t.count }", "1:30", "unknown field List<Int>.count"),
        ("fn f(t: Option<Int>) -> Int { t.x }", "1:32", "unknown field Option<Int>.x"),
    ],
    "lower: only flat record literals are supported": [
        ("type T { o: Option<Int> }\nfn f() -> Int { T { o: none }.o }", "2:17", "only flat record literals are supported"),
        ("fn f() -> Int { HttpError { status: 1, message: 2 }.status }", "1:17", "only flat record literals are supported"),
    ],
    "lower: unsupported record or duplicate fields in \\(name)": [
        ("type T { a: Int }\nfn f() -> T { T { a: 1 * 1, a: 2 } }", "2:15", "unsupported record or duplicate fields in T"),
    ],
    "lower: \\(name).\\(field.name) needs \\(field.type.name)": [
        ("type T { a: Int }\nfn f() -> T { T { a: true } }", "2:15", "T.a needs Int"),
        # The fields come in the order of the declaration.
        ("type T { a: Int, b: Int }\nfn f() -> T { T { b: 2 * 1, a: false } }", "2:15", "T.a needs Int"),
    ],
    "lower: expected one expression per block": [
        ("fn f() -> Int { }", "1:1", "expected one expression per block"), ("fn f() -> Int { let x = 1 x }", "1:1", "expected one expression per block"),
        ("fn f() -> Int { return 1 }", "1:1", "expected one expression per block"),
        ("fn f() -> Int {\n  if true { 1 2 } else { 2 } }", "2:3", "expected one expression per block"),
        ("fn f() -> Int {\n  match true { _ -> { let x = 1 x } } }", "2:3", "expected one expression per block"),
    ],
    "lower: ! needs Bool": [("fn f() -> Bool { !1 }", "1:18", "! needs Bool"), ("fn f() -> Bool { !(1 + true) }", "1:22", "+ needs two Int operands")],
    "lower: cannot compare records or payload enums": [
        ("type T { a: Int }\nfn f(t: T) -> Bool { t == t }", "2:24", "cannot compare records or payload enums"),
        ("enum E { a(Int), b }\nfn f(x: E) -> Bool { x != b }", "2:24", "cannot compare records or payload enums"),
        ("fn f(x: List<Int>) -> Bool { x == 1 }", "1:32", "cannot compare records or payload enums"),
        # After both sides.
        ("fn f(x: List<Int>) -> Bool { x == (1 * 1) }", "1:38", "unsupported operator *"),
    ],
    "lower: unsupported operator \\(op)": [
        ("fn f() -> Int { 1 * 2 }", "1:19", "unsupported operator *"), ("fn f() -> Int { 1 / 2 }", "1:19", "unsupported operator /"),
        ("fn f() -> Int { true % 2 }", "1:22", "unsupported operator %"), ("fn f() -> Int { 1 * (2 / 3) }", "1:24", "unsupported operator /"),
    ],
    "lower: \\(op) needs two \\(required.name) operands": [
        ("fn f() -> Int { 1 + true }", "1:19", "+ needs two Int operands"), ("fn f() -> Int { -true }", "1:17", "- needs two Int operands"),
        ("fn f() -> Bool { 1 == true }", "1:20", "== needs two Int operands"), ("fn f() -> Bool { true != 1 }", "1:23", "!= needs two Bool operands"),
        ("enum E { a }\nenum F { b }\nfn f() -> Bool { a == b }", "3:20", "== needs two E operands"),
        ("fn f() -> Bool { 1 && true }", "1:20", "&& needs two Bool operands"), ("fn f() -> Bool { true || 1 }", "1:23", "|| needs two Bool operands"),
        ("fn f() -> Bool { true <= 1 }", "1:23", "<= needs two Int operands"), ("fn f(x: List<Int>) -> Bool { 1 == x }", "1:32", "== needs two Int operands"),
    ],
    "lower: expected else": [("fn f() -> Int { if 1 * 1 { 1 } }", "1:17", "expected else")],
    "lower: if needs Bool": [("fn f() -> Int { if 1 { 1 * 1 } else { 2 } }", "1:17", "if needs Bool")],
    "lower: unsupported list expression": [
        ("fn f(x: List<Int>) -> Int { if true { x } else { x } }", "1:29", "unsupported list expression"),
        ("fn f(x: List<Int>) -> Int { if true { x } else { 1 } }", "1:29", "unsupported list expression"),
        # After both branches, unlike a match.
        ("fn f(x: List<Int>) -> Int { if true { x } else { 1 * 2 } }", "1:52", "unsupported operator *"),
    ],
    "lower: branches have different types": [
        ("fn f() -> Int { if true { 1 } else { false } }", "1:17", "branches have different types"),
        ("fn f(x: List<Int>) -> Int { if true { 1 } else { x } }", "1:29", "branches have different types"),
        ("fn f() -> Int { if true { 1 } else if false { true } else { 2 } }", "1:36", "branches have different types"),
    ],
    "lower: expected a direct function call": [
        ("fn f(g: Int) -> Int { g() }\nfn g() -> Int { 1 }", "1:24", "expected a direct function call"),
        ("fn f(o: Option<Int>) -> Int { match o { some(g) -> g(), none -> 1 } }\nfn g() -> Int { 1 }", "1:53", "expected a direct function call"),
        ("fn f() -> Int { f()() }", "1:20", "expected a direct function call"), ("fn f(x: Int) -> Int { x.max(1 * 1) }", "1:28", "expected a direct function call"),
    ],
    "lower: expected a direct function call 2": [
        ("enum E { a }\nfn f() -> E { a() }", "2:16", "expected a direct function call"), ("fn f() -> Int { max(1, 2) }", "1:20", "expected a direct function call"),
    ],
    "lower: \\(name) needs \\(target.fn.params.count) positional arguments": [
        ("fn f() -> Int { g(1 * 1) }\nfn g() -> Int { 1 }", "1:18", "g needs 0 positional arguments"),
        ("fn f() -> Int { g(x: 1) }\nfn g(x: Int) -> Int { x }", "1:18", "g needs 1 positional arguments"),
    ],
    "lower: \\(name) expected \\(expected.name), found \\(value.type.name)": [
        ("fn f() -> Int { g(false, 1 * 2) }\nfn g(a: Int, b: Int) -> Int { a }", "1:18", "g expected Int, found Bool"),
        ("fn f(o: Option<Bool>) -> Int { g(o) }\nfn g(n: Option<Int>) -> Int { 0 }", "1:33", "g expected Option<Int>, found Option<Bool>"),
        ("type T { a: Int }\nfn f(x: List<T>) -> Int { g(x) }\nfn g(x: List<Int>) -> Int { 0 }", "2:28", "g expected List<Int>, found List<T>"),
    ],
    "lower: unsupported expression in \\(fn.name)": [
        ('fn f() -> Int { "s" }', "1:1", "unsupported expression in f"), ("fn f() -> Int { x -> x }", "1:1", "unsupported expression in f"),
        ("fn f() -> Int {\n 1 + [1] }", "2:4", "unsupported expression in f"), ("fn f() -> Int { (1, 2) }", "1:1", "unsupported expression in f"),
        ("fn f(x: List<Int>) -> Int {\n !x[0] }", "2:2", "unsupported expression in f"), ("fn f(x: Option<Int>) -> Int { x? }", "1:1", "unsupported expression in f"),
        ("fn f(x: Option<Int>) -> Int { if let some(y) = x { y } else { 0 } }", "1:1", "unsupported expression in f"),
    ],
    "validate: type '\\(name)' is reserved or already declared": [
        ("enum Bool { yes }\nfn f() -> Int { 1 }", "1:1", "type 'Bool' is reserved or already declared"),
        ("type Int { }\nfn f() -> Int { 1 }", "1:1", "type 'Int' is reserved or already declared"),
        ("type List { x: Int }\nfn f() -> Int { 1 }", "1:1", "type 'List' is reserved or already declared"),
    ],
    "validate: cannot compile generic type '\\(name)'": [
        ("enum E<T> { }\nfn f() -> Int { 1 }", "1:1", "cannot compile generic type 'E'"), ("type T<X> { x: X }\nfn f() -> Int { 1 }", "1:1", "cannot compile generic type 'T'"),
    ],
    "validate: cannot compile empty type '\\(name)'": [
        ("enum E { }\nfn f() -> Int { 1 }", "1:1", "cannot compile empty type 'E'"), ("type T { }\nfn f() -> Int { 1 }", "1:1", "cannot compile empty type 'T'"),
        # The enums come before the records.
        ("type T { }\nenum E { }\nfn f() -> Int { 1 }", "2:1", "cannot compile empty type 'E'"),
    ],
    "validate: cannot compile case '\\(item.name)' with multiple payloads": [
        ("enum E { a(String), min(Int, Int) }\nfn f() -> Int { 1 }", "1:12", "expected Int, Bool or enum, found String"),
        ("enum E { b, min(Int, Int) }\nfn f() -> Int { 1 }", "1:13", "cannot compile case 'min' with multiple payloads"),
    ],
    "validate: case '\\(item.name)' conflicts with a builtin": [
        (f"enum E {{ a, {name}{value} }}\nfn f() -> Int {{ 1 }}", "1:13", f"case '{name}' conflicts with a builtin")
        for name, value in (("http", ""), ("start", "(Wat)"), ("range", ""), ("dict", ""), ("set", "(Int)"), ("min", ""), ("max", ""), ("abs", ""))
    ],
    "validate: duplicate field '\\(decl.name).\\(name)'": [
        ("type T { a: Int, a: String }\nfn f() -> Int { 1 }", "1:21", "duplicate field 'T.a'"),
    ],
    "validate: record nesting limited to one level": [
        ("type A { x: Int }\ntype B { b: B }\nfn f() -> Int { 1 }", "2:1", "record nesting limited to one level"),
        ("type T { u: U }\ntype U { t: T }\nfn f() -> Int { 1 }", "1:1", "record nesting limited to one level"),
        ("type C { x: Int }\ntype B { c: C }\ntype A { b: B }\nfn f() -> Int { 1 }", "3:1", "record nesting limited to one level"),
    ],
    "scalar: expected Int, Bool or enum, found \\(annotation.spelling)": [
        ("enum E { a(E) }\nfn f() -> Int { 1 }", "1:12", "expected Int, Bool or enum, found E"),
        ("type T { x: Option<Option<Int>> }\nfn f() -> Int { 1 }", "1:20", "expected Int, Bool or enum, found Option<Int>"),
        ("type T { x: Option }\nfn f() -> Int { 1 }", "1:13", "expected Int, Bool or enum, found Option"),
        ("fn f() -> Option<Int, Bool> { 1 }", "1:11", "expected Int, Bool or enum, found Option<Int, Bool>"),
        ("type T { x: Result<Int, Bool> }\nfn f() -> Int { 1 }", "1:13", "expected Int, Bool or enum, found Result<Int, Bool>"),
        ("fn f(x: Dict<List<Int>, Option<Dict<A, B>>>) -> Int { 1 }", "1:9", "expected Int, Bool or enum, found Dict<List<Int>, Option<Dict<A, B>>>"),
        ("fn f(x: (Int,  Bool)) -> Int { 1 }", "1:9", "expected Int, Bool or enum, found (Int,  Bool)"),
        ("fn f(x: (Int, // é e\u0301\n Bool)) -> Int { 1 }", "1:9", "expected Int, Bool or enum, found (Int, // é e\u0301\n Bool)"),
        ("fn f(x: A<Int>) -> Int { 1 }\nenum A { b }", "1:9", "expected Int, Bool or enum, found A<Int>"),
        # An Option in any signature comes before a parameter that is there twice.
        ("fn f(x: Int, x: Int) -> Int { 1 }\nfn g() -> Option<String> { 1 }", "2:18", "expected Int, Bool or enum, found String"),
        ("type T { x: Option<A> }\nfn g(x: Result<Int, B>) -> Result<C, Int> { 1 }", "2:21", "expected Int, Bool or enum, found B"),
    ],
    "init: duplicate parameter": [("fn f(x: Int, x: Wat) -> List<Int> { x }", "1:1", "duplicate parameter")],
    "init: cannot return a list": [("fn f(x: Wat) -> List<Int> { x }", "1:17", "cannot return a list")],
    "init: result must be a flat record": [
        ("type A { x: Option<Int> }\nfn f(a: Wat) -> A { a }", "2:17", "result must be a flat record"),
        ("type T { x: Int }\ntype B { t: T }\nfn f(a: B) -> B { a }", "3:15", "result must be a flat record"),
    ],
    "init: list elements must be Int or flat records": [
        ("fn f(a: List<Bool>) -> Int { 0 }", "1:9", "list elements must be Int or flat records"), ("fn f(a: List) -> Int { 0 }", "1:9", "list elements must be Int or flat records"),
        ("fn f(a: List<Int, Int>) -> Int { 0 }", "1:9", "list elements must be Int or flat records"),
        ("type A { x: Option<Int> }\nfn f(a: List<A>) -> Int { 0 }", "2:9", "list elements must be Int or flat records"),
    ],
    "init: expected only one list parameter": [
        ("fn f(a: List<Int>, o: Option<Int>, b: List<Int>) -> Option<Int> { o }", "1:1", "expected only one list parameter"),
    ],
    "init: list functions support only scalar companions": [
        ("fn f(a: List<Int>, o: Option<Int>) -> Option<Int> { o }", "1:1", "list functions support only scalar companions"),
        ("type T { a: Int }\nfn f(t: T, a: List<Int>) -> Int { 1 }", "2:1", "list functions support only scalar companions"),
    ],
    "init: list functions cannot return payload enums": [
        ("fn f(a: List<Int>) -> Option<Int> { none }", "1:1", "list functions cannot return payload enums"),
    ],
}
# The places that no source reaches, and why.
UNREACHABLE = {
    "lower: missing field \\(name).\\(field.name)": "the checker reports a missing or an unknown field first",
    "match: incomplete match": "every pattern that gets this far fits the type of the subject, and the checker has made sure that they cover it",
    "match: wildcard must be last": "the checker reports an arm that matches everything and isn't the last",
}
# Errors from before the typed compiler, with the bytes of the source.
EARLIER = [
    (b"fn", "1:3", "expected a name but found end of file"), (b'fn f() -> Int { "a }', "1:17", "unterminated string"),
    (b"fn f(x: (\xff, // \xc3\nInt)) -> Int { 1 }", "1:10", "unexpected character '\u00ff'"),
]


def thrown():
    """Every place in the Swift code of the typed compiler that throws, as the keys of ERRORS."""
    seen, places = collections.Counter(), []
    for name in ("Compiler", "Layout", "Bindings"):
        function, text = "", read(f"Sources/kite/{name}.swift").decode()
        for line in text.splitlines():
            if at := re.match(r"\s*(?:private |static )*(?:func (\w+)|(init)\()", line):
                function = at[1] or at[2]
            for message in re.findall(r"throw KiteError\(message: (.*?), loc: ", line):
                key = f"{function}: {message.strip(chr(34))}"
                seen[key] += 1
                places.append(key if seen[key] == 1 else f"{key} {seen[key]}")
        if name != "Bindings" and text.count("KiteError(") != sum(line.count("throw KiteError(message: ") for line in text.splitlines()):
            sys.exit(f"{name}.swift makes a KiteError in a way that typedcheck.py doesn't read")
    return places


def message_kinds():
    """For each message of the typed compiler, what it looks like. The checker's own aren't here."""
    kinds = {}
    for key in ERRORS:
        message = re.sub(r" \d$", "", key.split(": ", 1)[1])
        if message != "issue.message":
            # These two are always one word, which tells `some needs Int` from the checker's `for needs a pattern that`.
            holes = {"\\(name)": r"\w+", "\\(payload.name)": r"\w+"}
            kinds[message] = "".join(holes.get(part, ".+") if i % 2 else re.escape(part) for i, part in enumerate(re.split(r"(\\\(.*?\))", message)))
    return kinds


KINDS = message_kinds()
# The kinds that come from the layout and the signatures, so before any body.
BEFORE_BODIES = {re.sub(r" \d$", "", key.split(": ", 1)[1]) for key in ERRORS if key.split(":")[0] in ("validate", "scalar", "init", "compile")}


def kind_of(error):
    """The message of the typed compiler that an error is, or None for one of the lexer, the parser or the checker."""
    message = error.decode(errors="replace").split(": error: ", 1)[1]
    found = [kind for kind, shape in KINDS.items() if re.fullmatch(shape, message, re.S)]
    # `expected (` from the parser looks like none of these, and the longest one is the closest.
    return max(found, key=lambda kind: len(re.sub(r"\\\(.*?\)", "", kind)), default=None)


def pinned():
    """(source, place, message) for each error."""
    cases = [(source.encode(), place, message) for sources in ERRORS.values() for source, place, message in sources]
    return cases + EARLIER


def errors(driver):
    places = thrown()
    wrong = set(places) ^ {*ERRORS, *UNREACHABLE} | {*ERRORS} & {*UNREACHABLE}
    if wrong or not all(ERRORS.values()):
        sys.exit(f"typedcheck.py should have a source or a reason for each place that throws, and has not for {sorted(wrong)}")
    cases = pinned()
    kite_places = census.calls("typed", ["check_report", "typed_fail"], 1) + census.calls("typed", ["ty_fail", "err"], 0)
    missing, _ = census.missing(kite_places, [message for _, _, message in cases])
    if missing:
        sys.exit(f"no case in ERRORS has the message of {missing} in compiler/typed.kite")
    for (source, place, message), (error, _) in zip(cases, Comparison(driver, "errors").data([(repr(source), source) for source, _, _ in cases])):
        if error != f"{place}: error: {message}".encode():
            sys.exit(f"{source.decode(errors='replace')}\nshould have the error {place}: {message}\nbut has {error}")
    missing = Comparison(driver, "errors").paths([("a file that isn't there", "/nowhere/a.kite"), ("a directory", ROOT)])
    if missing[0][0] != b"1:1: error: can't read /nowhere/a.kite":
        sys.exit("the commands should say that they can't read a missing file")
    return (
        f"{len(cases)} sources give the pinned errors, from {len(ERRORS)} of the {len(places)} places that throw, and the other "
        f"{len(UNREACHABLE)} can't be reached. 2 paths that can't be read give the same error. They have the messages of "
        f"{census.summary(kite_places, 'typed')}")


def script_sources():
    """(name, source) for what the scripts of the typed compiler compile, and for what they expect to be rejected."""
    good = [(name, read(name)) for name in tracked() if name.startswith("fixtures/typed/")] + [("examples/rules.kite", read("examples/rules.kite"))]
    bad = []
    for path in sorted(glob.glob(os.path.join(ROOT, "*-check.sh"))):
        with open(path) as file:
            for line in file:
                if line.startswith("reject "):
                    bad.append((os.path.basename(path), shlex.split(line)[1].encode() + b"\n"))
    return good, bad


def scripts(driver):
    good, bad = script_sources()
    results = Comparison(driver, "scripts").data(good + bad)
    for (name, source), (error, _) in zip(good + bad, results):
        if bool(error) != ((name, source) in bad):
            sys.exit(f"{name}: {source.decode()[:300]} gives {error}")
    if len(good) != 5 or len(bad) < 80:
        sys.exit(f"the scripts should have 5 sources that compile and at least 80 that don't, not {len(good)} and {len(bad)}")
    return f"{len(good)} sources that the scripts compile give the same {sum(sum(sizes) for _, sizes in results)} bytes, and {len(bad)} that they reject the same error"


# Sources whose output would show an order that differs from run to run.
ORDER = [
    b"fn f() -> Int { z() + a() }\nfn z() -> Int { z() }\nfn a() -> Int { a() }\n",
    b"fn f(x: Int, y: Int, x: Int, y: Int) -> Int { x }\n",
    b"enum A { a1, a2 }\nenum B { b1(A), b2 }\nenum C { c1(Bool), c2 }\ntype T { o: Option<A>, p: Option<Int>, u: U }\ntype U { x: Option<Bool>, y: Int }\n"
    b"type V { a: A, b: Bool, c: Int }\nfn h(v: B, w: C) -> Result<Int, A> { match v { b1(a) -> err(a), b2 -> ok(1) } }\n"
    b"fn g(t: T, n: A) -> V { V { c: t.u.y, b: match t.u.x { some(x) -> x, none -> false }, a: match t.o { none -> n, some(a) -> a } } }\n",
]
RUNS = 20


def runs(driver):
    """Swift's sets and dictionaries have another order in every process, so output that depends on one varies."""
    comparison = Comparison(driver, "runs")
    sources = ORDER + [read("examples/rules.kite")] + [Programs(random.Random(seed)).program().encode() for seed in range(4)]
    comparison.data([(f"input {i}", source) for i, source in enumerate(sources)])
    jobs = [(command, comparison.write(i, source)) for i, source in enumerate(sources) for command in COMMANDS]
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for command, path in jobs:
            if len(set(pool.map(lambda _: run(REFERENCE or driver, command, path), range(RUNS)))) != 1:
                sys.exit(f"{RUNS} runs of kite {command} on one source gave different results")
    return f"{len(sources)} inputs give the same, also in {RUNS} runs of kite with each of the {len(COMMANDS)} commands"


def functions(source, path):
    """Each function of the file with what it needs: its types, its enums and the functions it calls."""
    names, needs, order = {}, {}, []
    for pieces in parsecheck.declarations(source, path):
        words = [token for _, token in pieces]
        if words[0] == b"test":
            continue
        order.append((words[0], words[1], pieces))
        names.setdefault(words[1], []).append(len(order) - 1)
        if words[0] == b"enum":
            depth = 0
            for word in words[2:]:
                depth += (word in (b"(", b"{")) - (word in (b")", b"}"))
                if depth == 1 and re.fullmatch(rb"[a-z_]\w*", word):
                    names.setdefault(word, []).append(len(order) - 1)
    for i, (_, _, pieces) in enumerate(order):
        needs[i] = {j for _, token in pieces for j in names.get(token, [])}
    for i, (what, name, _) in enumerate(order):
        if what == b"fn":
            found, waiting = {i}, [i]
            while waiting:
                more = needs[waiting.pop()] - found
                found |= more
                waiting += more
            yield name.decode(), b"\n".join(parsecheck.joined(order[j][2]).strip() for j in sorted(found, key=lambda j: (j != i, j)))


def files(driver, wanted, joined):
    names = tracked()
    expect_count(names, wanted)
    paths = [(name, os.path.join(ROOT, name)) for name in names] + [("the joined compiler", joined)]
    comparison = Comparison(driver, "files")
    compiled = [name for (name, _), (error, _) in zip(paths, comparison.paths(paths)) if not error]
    good = [name for name in names if name.startswith("fixtures/typed/") or name == "examples/rules.kite"]
    if compiled != sorted(good):
        sys.exit(f"the files that compile should be {sorted(good)}, not {compiled}")
    # The parts of the compiler need the parts before them, so the joined compiler stands for them.
    cases = []
    for name, path in paths:
        if not name.startswith("compiler/"):
            with open(path, "rb") as file:
                source = file.read()
            cases += [(f"{function} of {name}", text) for function, text in functions(source, path)]
    good, seen = tally(driver, cases, "files")
    bodies = good + sum(count for kind, count in seen.items() if kind and kind not in BEFORE_BODIES)
    if good < 20 or bodies < 100 or seen[None]:
        sys.exit(f"of {len(cases)} functions {good} compile, {bodies} get to the bodies and {seen[None]} don't pass the checker")
    return (
        f"{len(names)} files and the joined compiler give the same result, and {len(compiled)} of them compile. So do their {len(cases)} functions, "
        f"each by itself. {good} of those compile, {bodies - good} have an error in a body, and {len(cases) - bodies} in a signature or a type")


def tally(driver, cases, group=None):
    """Compares the cases. Returns how many compile and the number of errors of each kind."""
    results = Comparison(driver, group).data(cases)
    return sum(not error for error, _ in results), collections.Counter(kind_of(error) for error, _ in results if error)


# An expression around `@`, what is in the middle, and the parameters of the function around it all.
NESTED = {
    "not": ("!@", "x", "x: Bool", "Bool"),
    "minus": ("-@", "x", "x: Int", "Int"),
    "if in a condition": ("if @ { x } else { true }", "x", "x: Bool", "Bool"),
    "if in a branch": ("if x { @ } else { true }", "x", "x: Bool", "Bool"),
    "else if": ("if x { true } else @", "{ x }", "x: Bool", "Bool"),
    "match on a match": ("match @ { true -> x, false -> true }", "x", "x: Bool", "Bool"),
    "match in an arm": ("match x { true -> @, false -> { true } }", "x", "x: Bool", "Bool"),
    "match that binds": ("match o { some(x) -> @, none -> x }", "x", "x: Int, o: Option<Int>", "Int"),
    "call": ("g(@)", "x", "x: Int", "Int"),
    "the right of a minus": ("1 - (@)", "x", "x: Int", "Int"),
    "record": ("T { a: @ }.a", "x", "x: Int", "Int"),
    "fold in a seed": ("xs.fold(@, (a, x) -> a)", "0", "xs: List<Int>", "Int"),
    "fold in a body": ("xs.fold(0, (a, x) -> @)", "0", "xs: List<Int>", "Int"),
}
DEPTH, CHAIN = 2000, 8000


def nesting(driver):
    cases = []
    for name, (around, middle, parameters, result) in NESTED.items():
        before, after = around.split("@")
        head = f"type T {{ a: Int }}\nfn g(x: Int) -> Int {{ x }}\nfn f({parameters}) -> {result} {{ "
        for what, inside in ((name, middle), (f"{name} around an error", middle + ".nope" if middle != "{ x }" else "{ x.nope }")):
            cases.append((what, (head + before * DEPTH + inside + after * DEPTH + " }").encode()))
    cases += [
        (f"a chain of {op}", f"fn f(x: {kind}) -> {kind} {{ {f' {op} '.join(['x'] * CHAIN)} }}".encode())
        for op, kind in (("+", "Int"), ("-", "Int"), ("&&", "Bool"), ("==", "Bool"))]
    cases += [
        ("many functions", b"\n".join(b"fn f%d(x: Int) -> Int { x }" % i for i in range(CHAIN))),
        ("a long chain of calls", b"\n".join(b"fn f%d(x: Int) -> Int { f%d(x) }" % (i, i + 1) for i in range(CHAIN)) + b"\nfn f%d(x: Int) -> Int { x }" % CHAIN),
        ("a long circle", b"\n".join(b"fn f%d(x: Int) -> Int { f%d(x) }" % (i, (i + 1) % CHAIN) for i in range(CHAIN))),
        ("many calls in one function", b"\n".join(b"fn f%d() -> Int { 1 }" % i for i in range(1000)) + b"\nfn f() -> Int { " + b" + ".join(b"f%d()" % i for i in range(1000)) + b" }"),
        ("many cases", b"enum E { " + b", ".join(b"c%d" % i for i in range(1000)) + b" }\nfn f(e: E) -> Int { match e { " + b", ".join(b"c%d -> %d" % (i, i) for i in range(999)) + b", _ -> 0 } }"),
        ("a deep annotation", b"fn f(x: " + b"Option<" * DEPTH + b"Int" + b">" * DEPTH + b") -> Int { 1 }"),
        ("a deep annotation of another type", b"fn f(x: A) -> " + b"Dict<A, " * DEPTH + b"Int" + b">" * DEPTH + b" { 1 }\nenum A { b }"),
    ]
    results = Comparison(driver, "nesting").data(cases)
    wanted = len(NESTED) + 4 + 4
    good = sum(not error for error, _ in results)
    unknown = sum(bool(error) and b"unknown field" in error for error, _ in results)
    if (good, unknown) != (wanted, len(NESTED)):
        shown = [(name, error[:100]) for (name, _), (error, _) in zip(cases, results) if error]
        sys.exit(f"{wanted} of the deep sources should compile and {len(NESTED)} have an unknown field, not {good} and {unknown}: {shown}")
    return (
        f"{len(NESTED)} constructs nested {DEPTH} deep, alone and around an error, chains of {CHAIN} operators and functions, "
        f"and {len(cases) - 2 * len(NESTED)} long sources in all give the same result")


# 1.5 KB whose C has 24 MB and whose header has 17 MB.
HUGE = ("type A { " + " ".join(f"x{i}: Int" for i in range(100)) + " }\nfn f(" + ", ".join(f"p{i}: A" for i in range(100)) + ") -> A { p0 }\n").encode()


def limits(driver):
    """An error in a later function comes before the size of the output. Only the C of the large function is over
    the limit: the driver traps on it, and Swift compiles it."""
    comparison = Comparison(driver, "limits")
    results = comparison.data([("a wrong type", HUGE + b"fn g() -> Int { false }"), ("a call that comes back", HUGE + b"fn g() -> Int { g() }")])
    wanted = [b"3:1: error: expected Int result, found Bool", b"3:1: error: recursive call to g"]
    if [error for error, _ in results] != wanted:
        sys.exit(f"the errors after a large function should be {wanted}, not {results}")
    path = comparison.write(0, HUGE)
    sizes = []
    for command in COMMANDS:
        kite = run(driver, command, path)
        swift = run(REFERENCE, command, path) if pins.SWIFT_REFERENCE else None
        if swift and swift[2] != 0:
            sys.exit(f"Swift's {command} should compile the large function")
        if command == COMMANDS[0]:
            if swift and len(swift[0]) <= MAX_ITEMS:
                sys.exit(f"Swift's C of the large function should be over the limit, not {len(swift[0])} bytes")
            problem = over_the_limit(command, kite, "this String")
            sizes.append(len(swift[0]) if swift else None)
        else:
            problem = None if kite[2] == 0 and swift in (None, kite) else f"{command} differs on the large function"
            comparison.pins.check(f"the large function, {command}", [command, path], swift or kite)
            sizes.append(len(kite[0]))
        if problem:
            sys.exit(problem)
    if not MAX_ITEMS > max(sizes[1:]):
        sys.exit(f"only the C of the large function should be over the limit, but the sizes are {sizes}")
    c = f"{sizes[0]} bytes of C" if sizes[0] else f"more than {MAX_ITEMS} bytes of C"
    return f"an error after a function with {c} is the same. That C traps with a message and exits with 3, and the other three outputs, up to {max(sizes[1:])} bytes, are the same"


# Names that another language would stumble over.
FIELDS = "_ self init default class int x0 f0 value tag count data Self p0 in_ let_ some_ type_ while1".split()
FIELDS = [name for name in FIELDS if re.fullmatch(r"[a-z_]\w*", name)]
VARIABLES = "a x acc item subject0 s0 v0 _a row items raw".split()
FUNCTIONS = "main f printf kite_f summary call impl list".split()
SCALARS = ("Int", "Bool")


class Programs:
    """Random programs that compile. The types come first, so every expression is of the type that its place needs.

    An expression that `wrong` counts down to is replaced, see `mistake`."""

    def __init__(self, rng, wrong=None):
        self.rng = rng
        self.wrong = wrong
        self.used = collections.Counter()

    def pick(self, items):
        return self.rng.choice(sorted(items) if isinstance(items, (set, dict)) else items)

    def program(self):
        rng = self.rng
        self.plain, self.sums, self.flat, self.parents, self.functions = {}, {}, {}, {}, {}
        case = iter(rng.sample([f"c{i}" for i in range(20)] + "red blue default int signed static struct".split(), 24))
        for i in range(rng.randint(1, 3)):
            self.plain[f"E{i}"] = [next(case) for _ in range(rng.randint(1, 4))]
        self.scalars = [*SCALARS, *self.plain]
        for i in range(rng.randint(0, 2)):
            payloads = [self.pick(self.scalars)] + [rng.choice((None, self.pick(self.scalars))) for _ in range(rng.randint(0, 3))]
            rng.shuffle(payloads)
            self.sums[f"S{i}"] = [(next(case), payload) for payload in payloads]
        for i in range(rng.randint(1, 3)):
            self.flat[f"R{i}"] = {name: self.pick(self.scalars) for name in rng.sample(FIELDS, rng.randint(1, 4))}
        for i in range(rng.randint(0, 2)):
            kinds = lambda: rng.choice((self.pick(self.scalars), f"Option<{self.pick(self.scalars)}>", self.pick(self.flat)))
            fields = {name: kinds() for name in rng.sample(FIELDS, rng.randint(1, 4))}
            fields[rng.choice(FIELDS)] = rng.choice((f"Option<{self.pick(self.scalars)}>", self.pick(self.flat)))
            self.parents[f"N{i}"] = fields
        text = [f"enum {name} {{ {', '.join(cases)} }}" for name, cases in self.plain.items()]
        text += [f"enum {name} {{ {', '.join(c + (f'({p})' if p else '') for c, p in cases)} }}" for name, cases in self.sums.items()]
        text += [f"type {name} {{ {', '.join(f'{f}: {k}' for f, k in fields.items())} }}" for name, fields in (self.flat | self.parents).items()]
        # A function calls only those that are here before it, and the text has them in any order.
        for name in rng.sample(FUNCTIONS, rng.randint(1, 5)):
            text.append(self.function(name))
        rng.shuffle(text)
        return "\n".join(text) + "\n"

    def prelude_sum(self):
        return f"Option<{self.pick(self.scalars)}>" if self.rng.random() < 0.6 else f"Result<{self.pick(self.scalars)}, {self.pick(self.scalars)}>"

    def function(self, name):
        rng = self.rng
        result = rng.choice((self.pick(self.scalars), self.pick(self.scalars), self.pick(self.flat)))
        names = rng.sample(VARIABLES, rng.randint(0, 4))
        if rng.random() < 0.4 and names:
            parameters = {v: self.pick(self.scalars) for v in names}
            parameters[rng.choice(names)] = f"List<{rng.choice(('Int', self.pick(self.flat)))}>"
        else:
            kinds = lambda: rng.choice((
                self.pick(self.scalars), self.pick(self.flat), self.pick(self.parents or self.flat), self.prelude_sum(), self.pick(self.sums or self.scalars)))
            parameters = {v: kinds() for v in names}
            if rng.random() < 0.3:
                result = rng.choice((self.prelude_sum(), self.pick(self.sums or self.scalars)))
        self.left = rng.choice((5, 20, 60))
        body = self.expr(result, parameters, True)
        self.functions[name] = (list(parameters.values()), result)
        return f"fn {name}({', '.join(f'{v}: {k}' for v, k in parameters.items())}) -> {result} {{ {body} }}"

    def cases(self, kind):
        """The cases of a type with the type of each value, if it is one that a match can take apart."""
        if kind == "Bool":
            return [("true", None), ("false", None)]
        if kind in self.plain:
            return [(case, None) for case in self.plain[kind]]
        if kind in self.sums:
            return self.sums[kind]
        if at := re.fullmatch(r"Option<(\w+)>", kind):
            return [("some", at[1]), ("none", None)]
        at = re.fullmatch(r"Result<(\w+), (\w+)>", kind)
        return at and [("ok", at[1]), ("err", at[2])]

    def fields(self, kind):
        return self.flat.get(kind) or self.parents.get(kind) or {}

    def direct(self, kind, scope):
        """Names, fields and calls without arguments of this type."""
        found = [name for name, has in scope.items() if has == kind]
        for name, has in scope.items():
            for field, inner in self.fields(has).items():
                found += [f"{name}.{field}"] * (inner == kind) + [f"{name}.{field}.{f}" for f, k in self.fields(inner).items() if k == kind]
        return found + [f"{name}()" for name, (parameters, result) in self.functions.items() if result == kind and not parameters and name not in scope]

    def can(self, kind, scope, context):
        """Whether an expression of this type can be written here. A case of Option and Result needs `context`."""
        return bool(context and kind.startswith(("Option<", "Result<")) or kind in self.scalars or kind in self.flat or kind in self.sums or self.direct(kind, scope))

    def expr(self, kind, scope, context=False):
        if self.wrong is not None:
            self.wrong -= 1
            if self.wrong == 0:
                return self.mistake(kind, scope)
        rng, ways = self.rng, []
        self.left -= 1
        direct = self.direct(kind, scope)
        if direct:
            ways += [("name", lambda: rng.choice(direct))] * 3
        cases = self.cases(kind)
        prelude = kind.startswith(("Option<", "Result<"))
        if kind == "Int":
            ways.append(("number", lambda: str(rng.choice((0, 1, 7, 9223372036854775807)))))
        elif cases and (context or not prelude):
            def case():
                name, payload = rng.choice(cases)
                return name + (f"({self.expr(payload, scope)})" if payload else "")
            ways.append(("case", case))
        elif kind in self.flat:
            def record():
                fields = list(self.flat[kind].items())
                rng.shuffle(fields)
                return f"{kind} {{ " + ", ".join(f"{name}: {self.expr(inner, scope)}" for name, inner in fields) + " }"
            ways.append(("record", record))
        if self.left > 0:
            e = lambda kind: self.expr(kind, scope)
            same = lambda: self.expr(kind, scope, context)
            block = lambda: "{ " + same() + " }"
            if kind == "Int":
                ways += [("operator", lambda: f"({e('Int')} {rng.choice('+-')} {e('Int')})")] * 3 + [("minus", lambda: f"(-{e('Int')})")]
            if kind == "Bool":
                def compare():
                    other = self.pick(self.scalars)
                    return f"({e(other)} {rng.choice(('==', '!='))} {e(other)})"
                ways += [
                    ("comparison", lambda: f"({e('Int')} {rng.choice(('<', '>', '<=', '>='))} {e('Int')})"), ("equality", compare),
                    ("logic", lambda: f"({e('Bool')} {rng.choice(('&&', '||'))} {e('Bool')})"), ("not", lambda: f"(!{e('Bool')})")]
            if kind not in self.parents and not kind.startswith("List<"):
                ways += [("if", lambda: f"(if {e('Bool')} {block()} else {block()})"), ("else if", lambda: f"(if {e('Bool')} {block()} else if {e('Bool')} {block()} else {block()})")]
                ways += [("match", lambda: self.match(kind, scope, context))] * 3
                lists = [name for name, has in scope.items() if has.startswith("List<")]
                if lists and (kind == "Int" or kind in self.flat):
                    ways += [("fold", lambda: self.fold(kind, scope, rng.choice(lists)))] * 6
                # A parameter hides a function.
                calls = [
                    name for name, (parameters, result) in self.functions.items()
                    if result == kind and name not in scope and all(self.can(p, scope, True) for p in parameters)]
                if calls:
                    def call():
                        name = rng.choice(calls)
                        return f"{name}({', '.join(self.expr(p, scope, True) for p in self.functions[name][0])})"
                    ways += [("call", call)] * 4
        name, way = rng.choice(ways)
        self.used[name] += 1
        return way()

    def match(self, kind, scope, context):
        rng = self.rng
        subjects = ["Bool", *self.plain, *self.sums] + [has for has in scope.values() if self.cases(has)] * 3
        subjects += [inner for has in scope.values() for inner in self.fields(has).values() if self.cases(inner)]
        on = rng.choice(subjects)
        cases = list(self.cases(on))
        rng.shuffle(cases)
        # A name in front of a block would look like a record, and a match needs no parentheses for the others.
        subject = f"({self.expr(on, scope)})"
        rest = rng.random() < 0.4
        arms = []
        for name, payload in cases[:rng.randrange(len(cases) + 1)] if rest else cases:
            inner, pattern = scope, name
            if payload:
                bound = rng.choice(["_", *VARIABLES])
                # The name can hide the only value of the type that the arm needs.
                if bound != "_" and self.can(kind, {**scope, bound: payload}, context):
                    inner = {**scope, bound: payload}
                else:
                    bound = "_"
                pattern = f"{name}({bound})"
            arms.append((pattern, inner))
        arms += [("_", scope)] * rest
        self.used["match on a value" if any("(" in pattern for pattern, _ in arms) else "match on a case"] += 1
        bodies = [self.expr(kind, inner, context) for _, inner in arms]
        return f"(match {subject} {{ " + ", ".join(
            f"{pattern} -> " + (f"{{ {body} }}" if rng.random() < 0.5 else body) for (pattern, _), body in zip(arms, bodies)) + " })"

    def fold(self, kind, scope, items):
        total, item = self.rng.sample(VARIABLES, 2)
        seed = self.expr(kind, scope)
        body = self.expr(kind, {**scope, total: kind, item: scope[items][5:-1]})
        return f"{items}.fold({seed}, ({total}, {item}) -> {body})"

    def mistake(self, kind, scope):
        """An expression that is wrong here, or may be."""
        rng = self.rng
        self.wrong = None
        others = [other for other in [*self.scalars, *self.flat, *self.sums] if other != kind]
        e = lambda kind="Int": self.expr(kind, scope)
        name = self.pick(scope or {"none": 0})
        function = self.pick(self.functions or {"max": 0})
        flat = self.pick(self.flat)
        case = self.pick([c for cases in self.plain.values() for c in cases])
        return rng.choice((
            *[lambda: e(rng.choice(others))] * 4, lambda: f"({e()} {rng.choice('*/%')} {e()})", lambda: '"s"', lambda: "[1]", lambda: f"({e()}, {e()})",
            lambda: "some", lambda: f"some({e('Bool')})", lambda: "none", lambda: f"err({e()})", lambda: name, lambda: f"{name}.nope", lambda: f"{name}()",
            lambda: function, lambda: f"{function}({e()}, x: {e()})", lambda: f"{function}({e('Bool')})", lambda: f"({name} == {name})", lambda: f"({e('Int')} == {e('Bool')})",
            lambda: f"({e('Bool')} + {e()})", lambda: f"({e()} && {e('Bool')})", lambda: "(!1)", lambda: f"(if {e('Bool')} {{ {e()} }})", lambda: f"(if {e()} {{ 1 }} else {{ 2 }})",
            lambda: f"(if {e('Bool')} {{ 1 }} else {{ false }})", lambda: f"(if {e('Bool')} {{ {name} }} else {{ {name} }})",
            lambda: f"(if true {{ let q = 1 q }} else {{ {e()} }})", lambda: f"(match {e()} {{ _ -> 1 }})", lambda: f"(match {e('Bool')} {{ other -> 1 }})",
            lambda: f"(match {e('Bool')} {{ true -> 1, true -> 2, _ -> 3 }})", lambda: f"(match {e('Bool')} {{ true -> 1, _ -> false }})",
            lambda: f"(match {e('Bool')} {{ {case} -> 1, _ -> 2 }})", lambda: f"(match {name} {{ some({case}) -> 1, _ -> 2 }})", lambda: f"(match {name} {{ some(_, _) -> 1, _ -> 2 }})",
            lambda: f"(match {name} {{ q -> 1 }})", lambda: f"(match {e('Bool')} {{ 1 -> 1, _ -> 2 }})", lambda: f"(match true {{ _ -> {name} }})", lambda: f"{case}(1)", lambda: f"{case}()",
            lambda: f"{name}.fold(0, (a, b) -> a)", lambda: f"{name}.fold(0, (a, a) -> a)", lambda: f"{name}.fold(0)", lambda: f"{name}.fold(true, (a, b) -> a)",
            lambda: f"{name}.fold(0, (a, b) -> b)", lambda: f"{name}.fold(0, (a, b) -> true)", lambda: f"{flat} {{ {', '.join(f'{f}: {name}' for f in self.flat[flat])} }}",
            lambda: f"{flat} {{ {', '.join(f'{f}: 1' for f in [*self.flat[flat]] * 2)} }}", lambda: f"{flat} {{ {', '.join(f'{f}: 1' for f in self.flat[flat])} }}",
        ))()


CONSTRUCTS = {
    "name", "number", "case", "record", "operator", "minus", "comparison", "equality", "logic", "not", "if", "else if", "match", "match on a value", "match on a case",
    "fold", "call"}


def programs(driver, count, seed):
    """Each of these has to compile."""
    count, seed = int(count), int(seed)
    cases, used = [], collections.Counter()
    for s in range(seed, seed + count):
        source = Programs(random.Random(s))
        cases.append((f"program {s}", source.program().encode()))
        used += source.used
    results = Comparison(driver, f"programs-{seed}").data(cases)
    for (name, source), (error, _) in zip(cases, results):
        if error:
            sys.exit(f"{name} should compile, but has the error {error}\n{source.decode()}")
    if not results or CONSTRUCTS - {*used}:
        sys.exit(f"the programs never have {sorted(CONSTRUCTS - {*used})}")
    sizes = [sum(sizes[i] for _, sizes in results) for i in range(len(COMMANDS))]
    return f"seeds {seed} to {seed + count - 1}: {count} random programs with {sum(used.values())} expressions compile to the same {sizes[0]} bytes of C, {sizes[1]} of headers, {sizes[2]} of Swift and {sizes[3]} of TypeScript"


def declared_wrong(source, rng):
    """The program after a change to a type, a signature or a declaration."""
    lines = source.splitlines()
    functions = [i for i, line in enumerate(lines) if line.startswith("fn ")]
    others = [i for i, line in enumerate(lines) if not line.startswith("fn ")]
    kinds = ["String", "List<Int>", "List<Bool>", "List", "Option<Option<Int>>", "Option<Int>", "Result<Int, Bool>", "(Int, Bool)", "Int", "Bool", "R0", "N0", "S0", "E0"]
    change = rng.randrange(8)
    if change < 4:
        at = rng.choice(functions if change < 3 else others)
        places = list(re.finditer(r"(?<=: )[A-Z]\w*(<[\w, ]+>)?|(?<=-> )[A-Z]\w*(<[\w, ]+>)?", lines[at].split(" { ")[0] if change < 3 else lines[at]))
        if places:
            place = rng.choice(places)
            lines[at] = lines[at][:place.start()] + rng.choice(kinds) + lines[at][place.end():]
    elif change == 4:  # a type twice, or without anything in it, or with a parameter
        at = rng.choice(others)
        lines.append(rng.choice((lines[at], "type T { }", "enum U { }", "enum V<A> { v1 }", "type Option { q: Int }", "enum W { w1, abs }", "enum W { w1(Int, Int) }")))
    elif change == 5:  # a field twice, or a record deep in others
        lines.append(rng.choice(("type T { q: Int, q: Int }", "type T { q: T2 }\ntype T2 { q: T3 }\ntype T3 { q: Int }", "type T { q: Result<Int, Int> }")))
    elif change == 6:  # a parameter twice
        lines.append(rng.choice(("fn extra(q: Int, q: Int) -> Int { q }", "fn extra(q: List<Int>, r: List<Int>) -> Int { 1 }", "fn extra(q: List<Int>, r: Option<Int>) -> Int { 1 }")))
    else:  # a circle
        lines.append("fn extra() -> Int { extra2() }\nfn extra2() -> Int { extra() }")
        rng.shuffle(lines)
    return "\n".join(lines) + "\n"


def mutations(driver, count, seed):
    """Programs with one thing that is wrong in most places."""
    count, seed = int(count), int(seed)
    cases = []
    while len(cases) < count:
        s = seed + len(cases)
        rng = random.Random(s)
        if rng.random() < 0.25:
            source = declared_wrong(Programs(rng).program(), rng)
        else:
            source = Programs(rng, rng.choice((1, 2, 3, 5, 8, 13, 21, 34))).program()
        cases.append((f"mutation {s}", source.encode()))
    good, seen = tally(driver, cases, f"mutations-{seed}")
    typed = sum(number for kind, number in seen.items() if kind)
    if typed * 3 < count or count >= 1000 and len(seen) - 1 < len(KINDS) - 12:
        sys.exit(f"seed {seed}: only {typed} of {count} mutations get an error of the typed compiler, and without {sorted(set(KINDS) - set(seen))}")
    return f"seeds {seed} to {seed + count - 1}: {count} programs with a mistake give the same result. {good} compile, {typed} have {len(seen) - bool(seen[None])} of the {len(KINDS)} errors of the typed compiler and {seen[None]} one of the checker"


def tokens(driver, count, seed):
    """Random edits of tokens in the sources that compile."""
    count, rng = int(count), random.Random(int(seed))
    with tempfile.TemporaryDirectory() as scratch:
        pool = []
        for i, (name, source) in enumerate(script_sources()[0] + [(f"input {i}", source) for i, source in enumerate(ORDER[2:])]):
            path = os.path.join(scratch, f"{i}.kite")
            with open(path, "wb") as file:
                file.write(source)
            found = [d for d in parsecheck.declarations(source, path) if d[0][1] != b"test"]
            pool.append((name, found))
    cases = []
    while len(cases) < count:
        name, found = rng.choice(pool)
        at = rng.randrange(len(found))
        changed = parsecheck.edited(found[at], found, rng)
        if changed != parsecheck.joined(found[at]):
            cases.append((f"edit {len(cases)} of seed {seed}, of {name}", b"\n".join(changed if i == at else parsecheck.joined(d) for i, d in enumerate(found))))
    good, seen = tally(driver, cases, f"tokens-{seed}")
    typed = sum(number for kind, number in seen.items() if kind)
    if good * 50 < count or typed * 100 < count:
        sys.exit(f"seed {seed}: only {good} of {count} edits compile and {typed} have an error of the typed compiler")
    return f"seed {seed}: {count} random edits of tokens give the same result. {good} compile, {typed} have an error of the typed compiler and {seen[None]} one from before it"


# For one test of the interpreter, which stands for one call of the compiler.
BUDGETS = ("--max-steps", "100000000", "--max-memory", "2000", "--max-items", str(MAX_ITEMS))


def interpreter(*parts):
    """The four outputs, or the error, for each pinned source that is valid UTF-8."""
    good, _ = script_sources()
    sources = [source for _, source in good] + ORDER + [source for source, _, _ in pinned() if is_utf8(source)]
    cases = []
    with tempfile.TemporaryDirectory() as scratch:
        path = os.path.join(scratch, "case.kite")
        for source in sources:
            with open(path, "wb") as file:
                file.write(source)
            for command in COMMANDS:
                out, err, status = run(KITE, command, path)
                cases.append((command.replace("emit-", "dump_"), [path.encode(), source], status, err if status else out))
    calls_in_interpreter(parts, cases, BUDGETS)
    return f"in the interpreter, {len(sources)} pinned sources give the same four results with {' '.join(BUDGETS)}"


GROUPS = {
    "files": files, "scripts": scripts, "errors": errors, "runs": runs, "nesting": nesting, "limits": limits, "programs": programs, "mutations": mutations,
    "tokens": tokens, "interpreter": interpreter,
}


def main():
    if len(sys.argv) < 3 or sys.argv[2] not in GROUPS:
        sys.exit(__doc__)
    line = GROUPS[sys.argv[2]](os.path.abspath(sys.argv[1]), *sys.argv[3:])
    print(line + pins.finish())


if __name__ == "__main__":
    main()
