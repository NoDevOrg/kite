"""Compares `<driver> check` with `kite check`, as text and with --json: stdout, stderr and exit status.
The driver is compiler/main.c with the compiled parts of the compiler. The time in the summary line is
the only thing that may differ.

usage: python3 tools/diagcheck.py <driver> ties|errors|json|limits|nesting
       python3 tools/diagcheck.py <driver> files <count> <joined.kite>
       python3 tools/diagcheck.py <driver> matches <count> <seed>
       python3 tools/diagcheck.py <driver> random|tokens <count> <seed>
       python3 tools/diagcheck.py <lexer.kite> interpreter <parser.kite> <checker.kite> <count>

`files` reads every .kite file that git tracks, and <count> is how many there should be. `matches` checks
every small set of patterns over a few types, and <count> random sets over larger ones. `random` edits
names, patterns, statements and declarations of the tracked files, and `tokens` uses the edits of
parsecheck.py that parse. The same count and seed give the same inputs for the same files. `interpreter`
takes the Kite sources instead, and runs them with `kite test`.
"""

import collections
import itertools
import json
import os
import random
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import parsecheck
import census
import pins
from lexcheck import KITE, MAX_ITEMS, REFERENCE, ROOT, calls_in_interpreter, expect_count, first_difference, is_utf8
from lexcheck import over_the_limit, read, reference, run, tracked

FLAGS = {"text": (), "json": ("--json",)}
SUMMARY = re.compile(rb"(\A|\n)(\d+) error\(s\) in \d+\.\d\d ms\n\Z")


def check(program, path, form):
    """stdout without the time, stderr and the exit status."""
    out, err, status = run(program, "check", path, *FLAGS[form])
    return SUMMARY.sub(rb"\1\2 error(s) in ? ms\n", out) if form == "text" else out, err, status


def as_text(found, summary):
    """What the text form prints for the objects of the JSON form."""
    lines = "".join(f"{d['file']}:{d['line']}:{d['col']}: error: {d['message']}\n" for d in found)
    return (lines + (f"{len(found)} error(s) in ? ms\n" if summary else "")).encode()


class Comparison:
    """Runs both checkers on many inputs side by side."""

    def __init__(self, driver, forms=("text", "json"), group=None, pinned=lambda name: not pins.is_compiler(name)):
        self.driver = driver
        self.forms = forms
        self.scratch = tempfile.TemporaryDirectory()
        self.pins = pins.of(group) if group else None
        self.pinned = pinned

    def write(self, i, data):
        path = os.path.join(self.scratch.name, f"{i}.kite")
        with open(path, "wb") as file:
            file.write(data)
        return path

    def one(self, job):
        path, forms = job
        found = []
        for form in forms:
            kite = check(self.driver, path, form)
            found.append((form, check(REFERENCE, path, form) if REFERENCE else kite, kite))
        return found

    def paths(self, named):
        """Compares both on (name, path) pairs. Returns the diagnostics of each, as dictionaries. With two
        forms, every input is checked in both. With "either", inputs take turns."""
        both = self.forms != "either"
        jobs = [(path, self.forms if both else (("text", "json")[i % 2],)) for i, (_, path) in enumerate(named)]
        with ThreadPoolExecutor(os.cpu_count()) as pool:
            results = list(pool.map(self.one, jobs))
        different, found = 0, []
        for (name, path), result in zip(named, results):
            problem = None
            for form, swift, kite in result:
                if self.pins:
                    self.pins.check(name, ["check", path, *FLAGS[form]], swift, pinned=self.pinned(name))
                if swift[1] or swift[2] not in (0, 1):
                    sys.exit(f"kite check {name} exited with {swift[2]}\n{swift[1].decode(errors='replace')[:2000]}")
                if swift != kite:
                    problem = (
                        f"{name} differs as {form}\n{first_difference(swift[0], kite[0])}\n"
                        f"  exit status: {swift[2]} and {kite[2]}\n{kite[1].decode(errors='replace')[:3000]}")
            outputs = {form: swift for form, swift, _ in result}
            if "json" in outputs:
                diagnostics = json.loads(outputs["json"][0])
                if "text" in outputs:
                    text = outputs["text"][0]
                    # Only an error in the lexer, the parser or the file comes without a summary.
                    if text != as_text(diagnostics, SUMMARY_LEFT.search(text)) or (len(diagnostics) != 1 and not SUMMARY_LEFT.search(text)):
                        sys.exit(f"the two forms of kite check {name} say different things")
            else:
                diagnostics = from_text(path, outputs["text"][0])
            if {status for _, (_, _, status), _ in result} != {1 if diagnostics else 0}:
                sys.exit(f"kite check {name} should exit with 1 when there are errors and with 0 when there are none")
            found.append(diagnostics)
            if problem:
                different += 1
                if different <= 5:
                    kept = os.path.join(tempfile.gettempdir(), f"check-{different}.kite")
                    if os.path.isfile(path):
                        with open(path, "rb") as source, open(kept, "wb") as copy:
                            copy.write(source.read())
                    print(f"{problem}\n  its input is in {kept}")
        if different:
            sys.exit(f"{different} of {len(named)} inputs differ")
        return found

    def data(self, named):
        """The same for (name, bytes) pairs."""
        return self.paths([(name, self.write(i, data)) for i, (name, data) in enumerate(named)])


SUMMARY_LEFT = re.compile(rb"(\A|\n)\d+ error\(s\) in \? ms\n\Z")


def from_text(path, text):
    """The diagnostics of the text form. A message can hold a newline only when it is the only one."""
    lines = re.split(rb"(?:\A|(?<=\n))" + re.escape(path.encode()) + rb":(\d+):(\d+): error: ", SUMMARY_LEFT.sub(rb"\1", text))[1:]
    return [
        {"line": int(line), "col": int(col), "message": message.decode()[:-1]}
        for line, col, message in zip(lines[::3], lines[1::3], lines[2::3])
    ]


def shown(diagnostics):
    return [f"{d['line']}:{d['col']} {d['message']}" for d in diagnostics]


# Sources whose names are as close to one candidate as to another, and the suggestion each one gets.
# Swift's sets and dictionaries have another order in every run, so each has to give it every time.
TIES = [
    ("a var to assign", 'test "" { var abd = 1 var abe = 2 var abb = 3 let aba = 4 abz = 5 }', "unknown name 'abz'; did you mean 'abb'?"),
    ("a name in scope", "fn f(abd: Int, abe: Int, abb: Int) -> Int { abz }", "unknown name 'abz'; did you mean 'abb'?"),
    ("a global", 'fn abd() -> Int { 1 } fn abe() -> Int { 1 } enum E { abb } test "" { abz }', "unknown name 'abz'; did you mean 'abb'?"),
    ("a name in scope before a global", 'fn abb() -> Int { 1 } test "" { let abd = 1 let abc = 1 abz }', "unknown name 'abz'; did you mean 'abc'?"),
    ("a closer global", 'fn qrz() -> Int { 1 } test "" { let qab = 1 let qba = 1 qrs }', "unknown name 'qrs'; did you mean 'qrz'?"),
    ("a built-in", 'test "" { maz }', "unknown name 'maz'; did you mean 'max'?"),
    ("a type", 'type Abd { } type Abe { } type Abb { } test "" { Abz { } }', "unknown type 'Abz'; did you mean 'Abb'?"),
    ("a case in a pattern", 'enum E { abd, abe } enum F { abb } test "" { if let abz(a) = 1 { } }', "unknown case 'abz'; did you mean 'abb'?"),
    ("a case for an arm", 'enum E { abd, abe } enum F { abb } test "" { match 1 { abz -> 1, _ -> 2 } }',
     "this arm matches everything, so the arms after it never run; did you mean 'abb'?"),
    ("a field, in declared order", 'type T { abd: Int, abb: Int } test "" { T { abd: 1, abb: 2, abz: 3 } }', "T has no field 'abz'; did you mean 'abd'?"),
]
RUNS = 20


def ties(driver):
    comparison = Comparison(driver, group="ties")
    found = comparison.data([(name, source.encode()) for name, source, _ in TIES])
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for i, ((name, _, message), diagnostics) in enumerate(zip(TIES, found)):
            if [d["message"] for d in diagnostics] != [message]:
                sys.exit(f"{name} should print {message!r}, not {shown(diagnostics)}")
            path = os.path.join(comparison.scratch.name, f"{i}.kite")
            seen = set(pool.map(lambda _: check(REFERENCE or driver, path, "text"), range(RUNS)))
            if len(seen) != 1:
                sys.exit(f"{name} should always print {message!r}, but {RUNS} runs of kite check gave {sorted(seen)}")
    return f"{len(TIES)} suggestions with a tie are the same, and the same in {RUNS} runs of kite check"


def files(driver, wanted, joined):
    names = tracked()
    expect_count(names, wanted)
    paths = [(name, os.path.join(ROOT, name)) for name in names] + [("the joined compiler", joined)]
    # These continue another file, so alone they have errors.
    parts = ["compiler/checker.kite", "compiler/emitter.kite", "compiler/interpreter.kite", "compiler/parser.kite", "compiler/typed.kite"] + [
        f"trials/2026-12-08-fresh-agent/cores/hidden/{name}_hidden.kite" for name in ("cart", "search")]
    total = 0
    for (name, _), diagnostics in zip(paths, Comparison(driver, group="files").paths(paths)):
        if bool(diagnostics) != (name in parts):
            sys.exit(f"{name} should have {'some' if name in parts else 'no'} errors, not {shown(diagnostics)[:5]}")
        total += len(diagnostics)
    return (
        f"{len(names) - len(parts)} files and the joined compiler have no errors, and {len(parts)} that continue another file have the same {total}")


CASE = " is a case name; pick another name for this variable"
IN_LAMBDA = " inside a lambda; a lambda can read outer vars but not change them"
NOT_VAR = " is not a var; declare it with var to assign it"
JUMP = "break and continue only work inside a for or while loop"
RETURN = "return only works inside a function"
PROPAGATE = "? only works inside a function, where it can return early"
NEVER = "this arm matches everything, so the arms after it never run"
ALWAYS = "this pattern always matches, so write let instead of if let"
GLOBAL = "; case names are global"
LET = " needs a pattern that always matches; use match for the others"
FOR = "for needs a pattern that always matches"
GAP = "match does not handle "
NINE = "enum Nine { n1, n2, n3, n4, n5, n6, n7, n8, n9 } "

# Each place in Checker.swift that reports, as its function, the call and which one it is there, with
# sources that reach it and everything they print. A `$` marks the place of the next message, and a
# message that starts with `&` is at the place of the one before it. A source that starts with `|` is the
# body of a function, and one that starts with `!` is the body of a test. The tool checks that every place
# has a source. It can't see which of two places with one message reported, so check that by hand for a
# new source.
ERRORS = [
    ("check report 1", {
        "type A { } $type A { b: Int } fn wrapper() -> A { A { b: 1 } }": ["type 'A' is declared twice"],
        "type A { } $type A { } $type A { }": ["type 'A' is declared twice", "type 'A' is declared twice"],
        "$type HttpError { code: Int } fn wrapper() -> HttpError { HttpError { code: 1 } }": ["type 'HttpError' is declared twice"],
        "type A { } enum A { one } enum B { two } type B { }": [],
    }),
    ("check report 2", {
        "enum A { one } $enum A { two }": ["enum 'A' is declared twice"],
        # The second declaration has the values, and the first one has the case.
        "$enum Option { zero } fn wrapper() -> Int { $match 1 { some(x) -> x, none -> 1 } match 1 { zero -> 1 } }":
            ["enum 'Option' is declared twice", GAP + "zero"],
        "$enum Option { $some(Int, Int), zero } fn wrapper() -> Int { $match 1 { some(x) -> x } }":
            ["enum 'Option' is declared twice", "case 'some' is already declared in Option" + GLOBAL, GAP + "zero"],
        "$enum Result { }": ["enum 'Result' is declared twice"],
    }),
    ("check report 3", {
        "enum A { one, two } enum B { $two, three, $one(Int) }":
            ["case 'two' is already declared in A" + GLOBAL, "case 'one' is already declared in A" + GLOBAL],
        "enum A { one, $one(Int), $one } fn wrapper() -> Int { match 1 { one -> 1 } }":
            ["case 'one' is already declared in A" + GLOBAL] * 2,
        "enum A { $ok, $err, $some, $none }": [
            "case 'ok' is already declared in Result" + GLOBAL, "case 'err' is already declared in Result" + GLOBAL,
            "case 'some' is already declared in Option" + GLOBAL, "case 'none' is already declared in Option" + GLOBAL],
        "enum A { range, http }": [],
    }),
    ("check report 4", {
        "fn one() -> Int { 1 } $fn one() -> Int { 2 }": ["'one' is already declared"],
        "enum A { one } $fn one() -> Int { 2 } $fn none() -> Int { 1 }": ["'one' is already declared", "'none' is already declared"],
        " ".join(f"$fn {name}() -> Int {{ 1 }}" for name in ("http", "start", "range", "dict", "set", "min", "max", "abs")):
            [f"'{name}' is already declared" for name in ("http", "start", "range", "dict", "set", "min", "max", "abs")],
        "type Http { } fn other() -> Int { 1 }": [],
    }),
    ("check checkBinding 1", {
        "$fn wrapper(ok: Int) -> Int { ok }": ["'ok'" + CASE],
        "$fn wrapper(none: Int, one: Int, err: Int) -> Int { one }": ["'none'" + CASE, "&'err'" + CASE],
        "$fn max(some: Int) -> Int { 1 }": ["'max' is already declared", "&'some'" + CASE],
        "fn wrapper(max: Int, wrapper: Int) -> Int { max }": [],
    }),
    ("checkBlock checkBinding 1", {
        "|$let ok = 1 $var none = 2": ["'ok'" + CASE, "'none'" + CASE],
        "enum A { one } fn wrapper() -> Int { $let one = $first }": ["'one'" + CASE, "unknown name 'first'"],
        "|let max = 1 let wrapper = max wrapper": [],
    }),
    ("checkBlock report 1", {
        "|$let some(one) = 1 one": ["let" + LET],
        "|$var some(one) = 1 one = 2": ["var" + LET],
        "|$let 1 = 1 $let \"a\" = 1 $var true = 1 $var -1 = 1": ["let" + LET, "let" + LET, "var" + LET, "var" + LET],
        "|$let (one, (_, none)) = 1 one": ["let" + LET],
        "|$let $sone(one) = 1 one": ["let" + LET, "unknown case 'sone'; did you mean 'none'?"],
        "|let (one, (_, two)) = 1 let _ = one var (three, _) = two three = 1": [],
    }),
    ("checkBlock report 2", {
        "|var total = 1 x -> { $total = 2 }": ["can't assign to 'total'" + IN_LAMBDA],
        "|var total = 1 x -> y -> { $total[x] = y total }": ["can't assign to 'total'" + IN_LAMBDA],
        "|var total = 1 x -> { if x { while x, max 1 { $total = 2 } } }": ["can't assign to 'total'" + IN_LAMBDA],
        "|x -> { var total = 1 total = 2 y -> { $total = 3 } total = 4 }": ["can't assign to 'total'" + IN_LAMBDA],
        "|var total = 1 x -> { var total = 2 total = 3 } total = 4": [],
        "!var total = 1 x -> { $total = 2 }": ["can't assign to 'total'" + IN_LAMBDA],
    }),
    ("checkBlock report 3", {
        "|let total = 1 $total = 2 $total[0] = 3": ["'total'" + NOT_VAR] * 2,
        "fn wrapper(total: Int) -> Int { $total = 1 }": ["'total'" + NOT_VAR],
        "|for total in [1] { $total = 2 }": ["'total'" + NOT_VAR],
        "|match 1 { total -> { $total = 2 } }": ["'total'" + NOT_VAR],
        "|if let some(total) = 1 { $total = 2 }": ["'total'" + NOT_VAR],
        "|$wrapper = 1 $max = 2 $none = 3 $http = 4": [f"'{name}'" + NOT_VAR for name in ("wrapper", "max", "none", "http")],
        "|var total = 1 let total = 2 $total = 3": ["'total'" + NOT_VAR],
        "|var total = 1 total -> { $total = 2 }": ["'total'" + NOT_VAR],
        "|var total = 1 x -> { let total = 1 $total = 2 }": ["'total'" + NOT_VAR],
        "|let total = 1 var total = 2 total = 3": [],
        "|var max = 1 max = 2": [],
    }),
    ("checkBlock report 4", {
        "|$total = 1": ["unknown name 'total'"],
        "|var total = 1 let tote = 2 $totl = 3": ["unknown name 'totl'; did you mean 'total'?"],
        "|let total = 1 $totl = 2": ["unknown name 'totl'"],
        "|var total = 1 x -> { $totl = 2 }": ["unknown name 'totl'"],
        "|if true { var total = 1 } $total = 2": ["unknown name 'total'"],
        "|$total = $other": ["unknown name 'total'", "unknown name 'other'"],
        "|$total[$other][0] = 1": ["unknown name 'total'", "unknown name 'other'"],
    }),
    ("checkBlock report 5", {
        "|$for some(one) in [] { one }": [FOR],
        "|$for 1 in [] { } $for true in [] { } $for (one, \"a\") in [] { one }": [FOR] * 3,
        # A bare case name binds nothing, so `checkBinding` never sees it.
        "|$for none in [] { none }": [FOR],
        "|for (one, _) in [] { one } for _ in [] { }": [],
    }),
    ("checkBlock report 6", {
        "|$break $continue": [JUMP] * 2,
        "|for x in [] { break continue if x { break } { continue } }": [],
        "|while true, max 1 { break continue } $break": [JUMP],
        "|for x in [] { y -> { $break while y, max 1 { continue } $continue } }": [JUMP] * 2,
        "!$break": [JUMP],
    }),
    ("checkBlock report 7", {
        "!$return 1": [RETURN],
        "!if true { $return $first }": [RETURN, "unknown name 'first'"],
        "!x -> { return x }": [],
        "!x -> { return 1 } $return 1": [RETURN],
        "|return 1": [],
    }),
    ("checkExpr report 1", {
        "|$first": ["unknown name 'first'"],
        "fn wrapper() -> Int { let total = 1 $totl } fn other(tote: Int) -> Int { $tole }":
            ["unknown name 'totl'; did you mean 'total'?", "unknown name 'tole'; did you mean 'tote'?"],
        "|$wraper() + $rang(1, 2) + $nonee + $htttp.get(1)":
            [f"unknown name '{a}'; did you mean '{b}'?" for a, b in (("wraper", "wrapper"), ("rang", "range"), ("nonee", "none"), ("htttp", "http"))],
        "|$first let first = 1 first": ["unknown name 'first'"],
        "|let first = $first first": ["unknown name 'first'"],
        "|var first = x -> $first first": ["unknown name 'first'"],
        "|{ let first = 1 first } $first": ["unknown name 'first'"],
        "|if true { let first = 1 } else { $first } $first": ["unknown name 'first'"] * 2,
        "|for first in $first { first } $first": ["unknown name 'first'"] * 2,
        "|while $first, max $second { let first = 1 first } $first": ["unknown name 'first'", "unknown name 'second'", "unknown name 'first'"],
        "|let g = (first, second) -> first g($first, $second)": ["unknown name 'first'", "unknown name 'second'"],
        "|match $first { first -> first } $first": ["unknown name 'first'"] * 2,
        "|match 1 { some(first) -> first, _ -> $first }": ["unknown name 'first'"],
        "|if let some(first) = $first { first } else { $first } $first": ["unknown name 'first'"] * 3,
        "|if let some(first) = 1 { first } else if let ok(second) = $first { $first second } else { $second }":
            ["unknown name 'first'", "unknown name 'first'", "unknown name 'second'"],
        "test \"\" { let first = 1 } test \"\" { $first }": ["unknown name 'first'"],
        "fn wrapper(first: Int) -> Int { first } fn other() -> Int { $first }": ["unknown name 'first'"],
        "|[$first, ($second, 1)]": ["unknown name 'first'", "unknown name 'second'"],
        "|$first.b($second, c: $third)[$fourth]? + -$fifth": [f"unknown name '{name}'" for name in ("first", "second", "third", "fourth", "fifth")],
        "|!$first && $second == $third": [f"unknown name '{name}'" for name in ("first", "second", "third")],
        "!expect $first == $second expect $first < $second expect !$first expect $first": [
            f"unknown name '{name}'" for name in ("first", "second", "first", "second", "first", "first")],
        "|return $first": ["unknown name 'first'"],
        "|{ $first { $second } } x -> { $third }": [f"unknown name '{name}'" for name in ("first", "second", "third")],
        "|$_ let _ = 1 $_ { _ -> _ }": ["unknown name '_'; did you mean 'ok'?"] * 2,
        "fn later() -> Int { wrapper() } fn wrapper() -> Int { later() zero } enum Z { zero }": [],
    }),
    ("checkExpr report 2", {
        "type T { one: Int, two: Int, three: Int } fn wrapper() -> T { $T { two: 2 } }": ["T is missing field 'one'", "&T is missing field 'three'"],
        "|$HttpError { status: 1 }": ["HttpError is missing field 'message'"],
        "|$HttpError { }": ["HttpError is missing field 'status'", "&HttpError is missing field 'message'"],
        "type T { one: Int, one: Int } fn wrapper() -> T { $T { } }": ["T is missing field 'one'", "&T is missing field 'one'"],
        "type T { } fn wrapper() -> T { T { } }": [],
    }),
    ("checkExpr report 3", {
        "type T { one: Int } fn wrapper() -> T { $T { one: 1, third: $first, oen: 2, third: 3 } }": [
            "T has no field 'third'", "&T has no field 'oen'; did you mean 'one'?", "&T has no field 'third'", "unknown name 'first'"],
        "|$HttpError { mesage: 1, statu: 2 }": [
            "HttpError is missing field 'status'", "&HttpError is missing field 'message'",
            "&HttpError has no field 'mesage'; did you mean 'message'?", "&HttpError has no field 'statu'; did you mean 'status'?"],
        "|HttpError { status: 1, message: 2, status: 3 }": [],
        "|$HttpError { status: $HttpError { }, message: 1, other: 2 }": [
            "HttpError has no field 'other'", "HttpError is missing field 'status'", "&HttpError is missing field 'message'"],
    }),
    ("checkExpr report 4", {
        "|$Missing { one: $first }": ["unknown type 'Missing'", "unknown name 'first'"],
        "|$HtpError { }": ["unknown type 'HtpError'; did you mean 'HttpError'?"],
        "enum Shape { one } fn wrapper() -> Int { $Shape { } }": ["unknown type 'Shape'"],
        "|$Option { } $Result { }": ["unknown type 'Option'", "unknown type 'Result'"],
    }),
    ("checkExpr report 5", {
        "|match 1 { $first -> 1, _ -> 2 }": [NEVER],
        "|match 1 { $nonne -> 1, some(x) -> x }": [NEVER + "; did you mean 'none'?"],
        "|$match 1 { _ -> 1, 2 -> 2, _ -> 3 }": [NEVER],
        "|$match 1 { _ -> 1, _ -> 2, $(a, b) -> 3, $(_, (_, c)) -> 4, $first -> 5, _ -> 6 }": [NEVER, "&" + NEVER, NEVER, NEVER, NEVER],
        "|match 1 { (_, none) -> 1, some(_) -> 2, _ -> 3 }": [],
    }),
    ("checkExpr report 6", {
        "|$match $first { }": [GAP + "_", "unknown name 'first'"],
        "|$match 1 { 1 -> 1, -1 -> 2 } $match 1 { \"a\" -> 1 } $match 1 { false -> 1 }": [GAP + "_", GAP + "_", GAP + "true"],
        "|$match 1 { some(ok((true, _))) -> 1, none -> 2, some(err(1)) -> 3 }": [GAP + "some(ok((false, _))), some(err(_))"],
        NINE + "fn wrapper() -> Int { $match 1 { n2 -> 1 } $match 1 { } $match 1 { n9 -> 1 } }": [
            GAP + "n1, n3, n4, n5, n6, n7, n8, n9", GAP + "_", GAP + "n1, n2, n3, n4, n5, n6, n7, n8"],
        NINE + "fn wrapper() -> Int { $match 1 { (_, n9) -> 1 } $match 1 { (n1, n1) -> 1 } $match 1 { some(n9) -> 1 } }": [
            GAP + ", ".join(f"(_, n{i})" for i in range(1, 9)), GAP + ", ".join(f"(n1, n{i})" for i in range(2, 10)),
            GAP + ", ".join(f"some(n{i})" for i in range(1, 9))],
        "|$match 1 { $sone(x) -> x, some(x) -> x, none -> 1 }": [GAP + "_", "unknown case 'sone'; did you mean 'none'?"],
        "|match 1 { some -> 1, none -> 2 }": [],
    }),
    ("checkExpr report 7", {
        "|$if let first = 1 { first }": [ALWAYS],
        "|$if let _ = 1 { } else { $first }": [ALWAYS, "unknown name 'first'"],
        "|$if let (first, (_, second)) = 1 { first second } else $if let third = 2 { third }": [ALWAYS, ALWAYS],
        "|if let none = 1 { } if let (_, 1) = 1 { }": [],
    }),
    ("checkExpr checkBinding 1", {
        "|$ok -> 1": ["'ok'" + CASE],
        "|$(none, x, err) -> x": ["'none'" + CASE, "&'err'" + CASE],
        "|[].fold(0, $(some, x) -> $first)": ["'some'" + CASE, "unknown name 'first'"],
    }),
    ("checkExpr report 8", {
        "!some(1)$?": [PROPAGATE],
        "!$first$?.b$?": ["unknown name 'first'", PROPAGATE, PROPAGATE],
        "!x -> x? some(1)$?": [PROPAGATE],
        "|some(1)?": [],
    }),
    ("bindings report 1", {
        "|if let $some(first, second) = 1 { first second }": ["some carries 1 value(s) but the pattern has 2"],
        "|if let $some() = 1 { }": ["some carries 1 value(s) but the pattern has 0"],
        "|if let $none(first) = 1 { first }": ["none carries 0 value(s) but the pattern has 1"],
        "enum E { pair(Int, (Int, Int)) } fn wrapper() -> Int { match 1 { $pair(x) -> x } if let pair(x, (y, z)) = 1 { x } }":
            ["pair carries 2 value(s) but the pattern has 1"],
        "|$for (first, $ok(_, _)) in [] { first }": [FOR, "ok carries 1 value(s) but the pattern has 2"],
    }),
    ("bindings report 2", {
        "|if let $missing(first) = 1 { first }": ["unknown case 'missing'"],
        "|if let some((_, $someone($sum(first), $er()))) = 1 { first }":
            ["unknown case 'someone'", "unknown case 'sum'; did you mean 'some'?", "unknown case 'er'; did you mean 'err'?"],
        "|$let $wrapper(first) = 1 first": ["let" + LET, "unknown case 'wrapper'"],
        "|match 1 { some(x) -> x, $sone(x) -> x, none -> 1 }": ["unknown case 'sone'; did you mean 'none'?"],
        "|$match 1 { $missing() -> 1 }": [GAP + "_", "unknown case 'missing'"],
    }),
    # The errors of the lexer and the parser, which come alone and without a summary.
    ("the lexer", {
        "fn wrapper() -> Int { first $; }": ["unexpected character ';'"],
        "first \"a$\\q\"": ["unknown escape \\q"],
        "fn wrapper() -> Int { $\"a }": ["unterminated string"],
    }),
    ("the parser", {
        "type A { } type A { } fn $": ["expected a name but found end of file"],
        "|first = $)": ["expected an expression but found ')'"],
        "$]": ["expected 'type', 'enum', 'fn' or 'test' but found ']'"],
    }),
    # Errors that aren't found in the order of the file.
    ("the order", {
        "test \"\" { $return $first }\nfn one() -> Int { $second }\n$fn one() -> Int { $break }\nenum A { $ok }\n$type HttpError { }": [
            RETURN, "unknown name 'first'", "unknown name 'second'", "'one' is already declared", JUMP,
            "case 'ok' is already declared in Result" + GLOBAL, "type 'HttpError' is declared twice"],
        "|$first\n$second $third\n  $fourth": [f"unknown name '{name}'" for name in ("first", "second", "third", "fourth")],
        "|$let $some($missing(_), 1) = $(ok, err) -> { $break $first }": [
            "let" + LET, "some carries 1 value(s) but the pattern has 2", "unknown case 'missing'", "'ok'" + CASE, "&'err'" + CASE, JUMP, "unknown name 'first'"],
        "!" + " ".join(f"$name{i}" for i in range(12)): [f"unknown name 'name{i}'" for i in range(12)],
    }),
]
# This can't report, because the names that a pattern binds are never cases.
CANNOT_REPORT = {"checkBlock checkBinding 2"}
# This raises the errors of the calls of checkBinding that are listed.
HELPERS = {"checkBinding report 1"}
OTHERS = {"the lexer", "the parser", "the order"}


def reporting_places(source=None):
    """The label of every place in Checker.swift that reports, with its line number."""
    found, function, seen = {}, "", collections.Counter()
    for number, line in enumerate((source or read("Sources/kite/Checker.swift").decode()).split("\n"), 1):
        function = (re.findall(r"func (\w+)", line) or [function])[-1]
        if line.strip().startswith("//"):
            continue
        for name in re.findall(r"(?<!func )\b(report|checkBinding)\(", line):
            seen[function, name] += 1
            found[f"{function} {name} {seen[function, name]}"] = number
    return found


def error_cases():
    """(label, source, everything it prints) for every source in ERRORS."""
    cases = []
    for label, sources in ERRORS:
        for text, messages in sources.items():
            text = "fn wrapper() -> Int { " + text[1:] + " }" if text[:1] == "|" else 'test "" { ' + text[1:] + " }" if text[:1] == "!" else text
            places, source = [], ""
            for piece in text.split("$"):
                source += piece
                places.append(f"{source.count(chr(10)) + 1}:{len(source) - source.rfind(chr(10))}")
            wanted, next_place = [], iter(places[:-1])
            place = ""
            for message in messages:
                place = place if message.startswith("&") else next(next_place, "no place")
                wanted.append(f"{place} {message.removeprefix('&')}")
            cases.append((label, source.encode(), wanted, len(places) - 1 - sum(not m.startswith("&") for m in messages)))
    return cases


def errors(driver):
    places, labels = set(reporting_places()), {label for label, _ in ERRORS}
    if places != (labels - OTHERS) | CANNOT_REPORT | HELPERS:
        sys.exit(f"Checker.swift reports in other places than ERRORS lists: {sorted(places ^ ((labels - OTHERS) | CANNOT_REPORT | HELPERS))}")
    cases = error_cases()
    kite_places = census.calls("checker", ["check_report"], 1)
    missing, _ = census.missing(kite_places, [message.split(" ", 1)[1] for _, _, wanted, _ in cases for message in wanted])
    if missing:
        sys.exit(f"no case in ERRORS has the message of {missing} in compiler/checker.kite")
    comparison = Comparison(driver, group="errors")
    found = comparison.data([(repr(source.decode()), source) for _, source, _, _ in cases])
    wrong = []
    for (label, source, wanted, spare), diagnostics in zip(cases, found):
        if shown(diagnostics) != wanted or spare:
            wrong.append(f"{label}: {source.decode()!r} should print\n  " + "\n  ".join(wanted) + "\nbut printed\n  " + "\n  ".join(shown(diagnostics)))
    if wrong:
        sys.exit("\n".join(wrong[:20]) + f"\n{len(wrong)} of {len(cases)} sources are wrong")
    unreadable = comparison.paths([("a file that isn't there", "/nowhere/a.kite"), ("a directory", ROOT), ("a path to escape", '/nowhere/"\\é\n')])
    if [shown(d) for d in unreadable] != [[f"1:1 can't read {path}"] for path in ("/nowhere/a.kite", ROOT, '/nowhere/"\\é\n')]:
        sys.exit("kite check should say that it can't read a missing file or a directory")
    count = sum(len(wanted) for _, _, wanted, _ in cases)
    return (
        f"{len(cases)} sources with {count} errors give the same text and JSON, from all {len(labels - OTHERS)} places in Checker.swift "
        f"that can report, and so do 3 unreadable paths. They have the messages of {census.summary(kite_places, 'checker')}")


# Every byte in a string, and characters of each length in UTF-8. The parser's error shows the string.
def json_cases():
    texts = [bytes([byte]) for byte in range(256) if byte not in b'"\\\n'] + [b"\\n", b"\\t", b'\\"', b"\\\\"]
    texts += [c.encode() for c in "/é€😀\u0080\u009f\u2028\u2029\ufeff\uffff\ud7ff\ue000\U0010ffff"]
    texts += ["e\u0301 \\\"\u0301 \\\\\u0301 \\n\u0301 \r\u0301".encode(), b"\xe2\x82", b"\xf0\x9f\x98", b"\xed\xa0\x80", b"\xc0\x80", b""]
    return [b'"' + text + b'"' for text in texts + [b"".join(texts)]]


JSON_SAMPLE = b"""[
  {
    "col" : 10,
    "file" : "PATH",
    "line" : 1,
    "message" : "'ok' is already declared"
  },
  {
    "col" : 3,
    "file" : "PATH",
    "line" : 2,
    "message" : "unknown name 'first'"
  }
]
"""


def json_texts(driver):
    comparison = Comparison(driver, group="json")
    sources = json_cases()
    for source, diagnostics in zip(sources, comparison.data([(repr(source), source) for source in sources])):
        if len(diagnostics) != 1 or not diagnostics[0]["message"].startswith("expected 'type', "):
            sys.exit(f"{source!r} should have one error from the parser")
    paths = []
    for i, name in enumerate(["a b.kite", "é😀.kite", 'q"u\\o.kite', "t\ta\nb\r\x01\x7f.kite", "1:1: error: x.kite"]):
        path = os.path.join(comparison.scratch.name, name)
        with open(path, "w") as file:
            file.write(["", "fn"][i % 2] + " test \"\" { missing }")
        paths.append((repr(name), path))
    comparison.paths(paths)
    # The bytes themselves, so that the two can't be wrong in the same way.
    path = comparison.write("sample", b'         fn ok() -> Int { 1 } test "" {\n  first }')
    wanted = JSON_SAMPLE.replace(b"PATH", path.encode())
    comparison.paths([("the sample", path)])
    if check(driver, path, "json") != (wanted, b"", 1):
        sys.exit(f"the JSON of the sample changed:\n{first_difference(check(driver, path, 'json')[0], wanted)}")
    empty = comparison.write("empty", b"")
    if check(driver, empty, "json") != (b"[\n\n]\n", b"", 0) or check(driver, empty, "text") != (b"0 error(s) in ? ms\n", b"", 0):
        sys.exit("an empty file should print an empty array, and a summary without errors")
    return f"{len(sources)} texts and {len(paths)} paths with every kind of character, and an empty array, print the same"


def limits(driver):
    """JSON below the driver's limit, and over it."""
    def source(fields, literals):
        declared = ", ".join(f"f{i}: Int" for i in range(fields))
        return f"type T {{ {declared} }} test \"\" {{ {'T { } ' * literals}}}".encode()

    comparison = Comparison(driver, ("json",), "limits")
    found = comparison.data([("a long list of errors", source(300, 300))])[0]
    path = comparison.write("over", source(500, 500))
    if len(found) != 90_000:
        sys.exit("kite check should find 90,000 errors")
    if pins.SWIFT_REFERENCE:
        out, _, status = check(REFERENCE, path, "json")
        if status != 1 or len(out) <= MAX_ITEMS:
            sys.exit("Swift should print more than the driver's limit")
    problem = over_the_limit("JSON over the limit", run(driver, "check", path, "--json"), "this String")
    if problem:
        sys.exit(problem)
    return f"{len(found)} errors give the same JSON, and JSON over {MAX_ITEMS} bytes traps with a message and exits with 3"


# Input that nests `n` deep, or that is `n` long, and what it prints. Everything but the deepest name is
# declared, so a walk that stops early prints something else.
def body(shape):
    return lambda n: b"type P { a: Int } enum E { node(E), leaf, two(Int, E) } fn a(b: Int) -> Int { " + shape(n) + b" }"


DEEP = {
    "parentheses": body(lambda n: b"(" * n + b"deepest" + b")" * n),
    "lists": body(lambda n: b"[" * n + b"deepest" + b"]" * n),
    "tuples": body(lambda n: b"(" * n + b"deepest" + b", b)" * n),
    "blocks": body(lambda n: b"{ " * n + b"deepest " + b"}" * n),
    "if": body(lambda n: b"if a { " * n + b"deepest " + b"}" * n),
    "else if": body(lambda n: b"if a { } else " * n + b"{ deepest }"),
    "if let": body(lambda n: b"if let some(b) = b { " * n + b"deepest " + b"}" * n),
    "match": body(lambda n: b"match a { b -> " * n + b"deepest" + b" }" * n),
    "lambdas": body(lambda n: b"b -> " * n + b"deepest"),
    "arguments": body(lambda n: b"a(" * n + b"deepest" + b")" * n),
    "indexes": body(lambda n: b"a[" * n + b"deepest" + b"]" * n),
    "records": body(lambda n: b"P { a: " * n + b"deepest" + b" }" * n),
    "for": body(lambda n: b"for b in b { " * n + b"deepest " + b"}" * n),
    "while": body(lambda n: b"while a, max 1 { " * n + b"deepest " + b"}" * n),
    "case patterns": body(lambda n: b"if let " + b"node(" * n + b"deepest(_)" + b")" * n + b" = 1 { }"),
    "tuple patterns": body(lambda n: b"let " + b"(_, " * n + b"deepest(_)" + b")" * n + b" = 1"),
    "a missing case": body(lambda n: b"match a { " + b"node(" * n + b"leaf" + b")" * n + b" -> 1 }"),
}
LONG = {
    "operators": body(lambda n: b"deepest" + b" + a" * n),
    "minus signs": body(lambda n: b"-" * n + b"deepest"),
    "not": body(lambda n: b"!" * n + b"deepest"),
    "fields": body(lambda n: b"deepest" + b".b" * n),
    "calls": body(lambda n: b"deepest" + b"()" * n),
    "index after index": body(lambda n: b"deepest" + b"[0]" * n),
    "question marks": body(lambda n: b"deepest" + b"?" * n),
    "assignment": body(lambda n: b"var b = 1 b" + b"[0]" * n + b"[deepest] = 1"),
    "a list": body(lambda n: b"[" + b"a, " * n + b"deepest]"),
    "statements": body(lambda n: b"a\n" * n + b"deepest"),
    "signs in statements": body(lambda n: b"-a\n{}\n" * (n // 2) + b"deepest"),
}
WIDE = {
    "a wide tuple pattern": (b'test "" { match 1 { (' + b"_, " * 3000 + b"1) -> 1 } }", "(" + "_, " * 3000 + "_)"),
    "a case with many values": (b"enum E { e0(" + b"Int, " * 3000 + b'Int), e1 } test "" { match 1 { e1 -> 1 } }', "e0(" + "_, " * 3000 + "_)"),
    "an enum with many cases": (b"enum E { " + b" ".join(b"e%d" % i for i in range(3000)) + b' } test "" { match 1 { '
                                + b", ".join(b"e%d -> 1" % i for i in range(2999)) + b" } }", "e2999"),
    "many variables": (b"fn f() -> Int { " + b"".join(b"let a%d = 1 " % i for i in range(3000)) + b"match 1 { 1 -> a2999 } }", "_"),
}


def nesting(driver):
    comparison = Comparison(driver, group="nesting")
    sources = [(name, make(10_000)) for name, make in DEEP.items()] + [(name, make(100_000)) for name, make in LONG.items()]
    found = comparison.data(sources + [(name, source) for name, (source, _) in WIDE.items()])
    for (name, _), diagnostics in zip(sources, found):
        kinds = [d["message"].split("'")[0] + d["message"].split("'")[1] for d in diagnostics if "deepest" in d["message"]]
        if name == "a missing case":
            values = diagnostics[0]["message"].removeprefix(GAP).split(", ")
            # The deepest eight, which are two for each of four levels.
            kinds = ["unknown name deepest"] if len(values) >= 8 and values[0] == "node(" * 10_001 + "_" + ")" * 10_001 else []
        if len(kinds) != 1 or len(diagnostics) != {"tuple patterns": 2}.get(name, 1):
            sys.exit(f"nested or long {name} should have one error, at the deepest name, not {str(shown(diagnostics))[:500]}")
    for (name, (_, value)), diagnostics in zip(WIDE.items(), found[len(sources):]):
        if [d["message"] for d in diagnostics] != [GAP + value]:
            sys.exit(f"{name} should miss one value, not {str(shown(diagnostics))[:500]}")
    return (
        f"{len(DEEP)} constructs nested 10000 deep, {len(LONG)} chains of 100000 and {len(WIDE)} wide ones print the same, with the error at "
        "the deepest name")


# Types for `matches`: the enums, as cases with the types of their values. A type is a name, or a tuple
# whose first item is `()`, Option or Result.
ENUMS = {
    "One": {"o1": []}, "Two": {"t1": [], "t2": []},
    "Seven": {f"s{i}": [] for i in range(1, 8)}, "Eight": {f"g{i}": [] for i in range(1, 9)},
    "Nine": {f"n{i}": [] for i in range(1, 10)}, "Twenty": {f"w{i}": [] for i in range(1, 21)},
    "Shape": {"dot": [], "line": ["Int"], "box": ["Bool", "Two"], "label": ["String"]},
    "Tree": {"leaf": [], "fork": ["Tree", "Bool", "Tree"]},
    "Wrap": {"wrap": [("()", "Bool", "Two")]},
    "Deep": {"deep": [("Option", ("Result", "Bool", "Two"))], "flat": []},
}
SMALL = [
    ("Bool", 4), ("Two", 4), ("One", 3), ("Int", 3), ("String", 3), (("()", "Bool", "Bool"), 3), (("()", "Two", "Int"), 3), (("Option", "Bool"), 4),
    (("Result", "Bool", "One"), 3), (("Option", ("Option", "Two")), 3), ("Wrap", 3),
]
LARGE = [
    "Seven", "Eight", "Nine", "Twenty", "Shape", "Tree", "Wrap", "Deep", "Int", "String", ("Option", "Nine"), ("Option", "Shape"),
    ("()", "Bool", "Bool", "Bool"), ("()", "Eight", "Two"), ("()", "Two", "Nine"), ("()", "Shape", "Shape"), ("()", "Int", "String", "Bool"),
    ("Result", ("Option", "Two"), ("Option", ("()", "Bool", "Int"))), ("Option", ("Result", ("Option", "Bool"), "Shape")),
    ("()", ("Option", "Bool"), ("Result", "Two", "Bool")), ("()", "Tree", "Bool"), ("Result", "Deep", "Wrap"),
]
WRONG = ["sone(_)", "missing(1)", "missing()", "some", "ok", "some()", "some(_, _)", "none(_)", "fork", "line(1, 2)", "box(true)", "(_, _)", "(1, _, _)",
         "true", "1", '"a"', "t1", "n1", "o1", "leaf", "e0", "e0()", "e1(_)", "e1(_, _)", "zero", "twice", "twice(_)", "_", "other"]


def constructors(kind):
    """The constructors of a type with the types of their values, or None if there is no list of them."""
    if kind == "Bool":
        return {"false": [], "true": []}
    if kind in ("Int", "String"):
        return None
    if kind[0] == "()":
        return {"()": list(kind[1:])}
    if kind[0] == "Option":
        return {"some": [kind[1]], "none": []}
    if kind[0] == "Result":
        return {"ok": [kind[1]], "err": [kind[2]]}
    return ENUMS[kind]


# A pattern or a value is `_`, a name in quotes for a variable, a literal, or a tuple of a constructor and
# what is inside.
def written(pattern):
    if isinstance(pattern, str):
        return pattern
    name, *inside = pattern
    if name == "()":
        return "(" + ", ".join(map(written, inside)) + ")"
    return name + ("(" + ", ".join(map(written, inside)) + ")" if inside else "")


LITERALS = {"Int": ["1", "2", "-1"], "String": ['"a"', '""']}


def all_patterns(kind, depth):
    """Every pattern of a type with constructors down to `depth`. A name stands for `_` often enough in the
    random ones."""
    out = ["_"]
    if depth:
        known = constructors(kind)
        if known is None:
            return out + LITERALS[kind][:2]
        for name, inside in known.items():
            out += [(name, *items) for items in itertools.product(*(all_patterns(k, depth - 1) for k in inside))]
    return out


def random_pattern(kind, depth, rng):
    if not depth or rng.random() < 0.25:
        return rng.choice(("_", "_", "other"))
    known = constructors(kind)
    if known is None:
        return rng.choice(LITERALS[kind])
    name = rng.choice(list(known))
    return (name, *(random_pattern(k, depth - 1, rng) for k in known[name]))


def cover(kind, depth, rng):
    """Patterns that match every value of the type between them, each value once."""
    known = constructors(kind)
    if not depth or rng.random() < 0.3:
        return ["_"]
    if known is None:
        return rng.sample(LITERALS[kind], rng.randint(0, 2)) + ["_"]
    out = []
    for name, inside in known.items():
        rows = [(name,)]
        for k in inside:
            rows = [row + (item,) for row in rows for item in cover(k, depth - 1, rng)]
        out += rows
    return out


def values(kind, depth):
    """The values of a type down to `depth`, and `?` for everything below that. A number or a string that
    no pattern names is `?` too."""
    known = constructors(kind)
    if not depth or known is None:
        return ["?"]
    return [(name, *items) for name, inside in known.items() for items in itertools.product(*(values(k, depth - 1) for k in inside))]


def matches_value(pattern, value):
    if isinstance(pattern, str):
        return pattern[0].isalpha() or pattern == "_"
    return pattern[0] == value[0] and all(map(matches_value, pattern[1:], value[1:]))


def depth_of(pattern):
    return 0 if isinstance(pattern, str) else 1 + max(map(depth_of, pattern[1:]), default=0)


def read_values(text):
    """The patterns in `a, b(c, _)`."""
    tokens = re.findall(r"\w+|[(),]", text)

    def one(i):
        name = tokens[i] if tokens[i] != "(" else "()"
        i += name != "()"
        inside = []
        if i < len(tokens) and tokens[i] == "(":
            while tokens[i] != ")":
                item, i = one(i + 1)
                inside.append(item)
            i += 1
        return ("_" if name == "_" else (name, *inside)), i

    out, i = [], 0
    while i < len(tokens):
        item, i = one(i)
        out.append(item)
        i += 1
    return out


def wrong_answer(kind, patterns, message):
    """What is wrong with the message for a match, or None. The check doesn't use the checkers' method: it
    lists the type's values and looks for an arm for each."""
    reported = read_values(message.removeprefix(GAP)) if message else []
    if len(reported) > 8:
        return "more than eight values"
    depth = max(map(depth_of, patterns + reported), default=0) + 1
    unmatched = [value for value in values(kind, depth) if not any(matches_value(p, value) for p in patterns)]
    if bool(unmatched) != bool(reported):
        return f"but {written(unmatched[0])} has no arm" if unmatched else "but every value has an arm"
    covered = [value for value in values(kind, depth) if any(matches_value(r, value) for r in reported)]
    if not set(covered) <= set(unmatched):
        return "but an arm matches one of those values"
    if len(reported) < 8 and len(covered) < len(unmatched):
        return "but that leaves out a value"
    return None


def match_sets(count, rng):
    """(type or None, patterns) for each match. None stands for patterns of more than one type."""
    sets = []
    for kind, most in SMALL:
        patterns = all_patterns(kind, 2)
        sets += [(kind, list(chosen)) for size in range(most + 1) for chosen in itertools.product(patterns, repeat=size)]
    small = len(sets)
    while len(sets) < small + count:
        kind = rng.choice(LARGE)
        depth = rng.randint(1, 2 if "Tree" in str(kind) else 4)
        if rng.random() < 0.3:
            patterns = [random_pattern(kind, depth, rng) for _ in range(rng.randint(1, 10))]
        else:
            patterns = cover(kind, depth, rng)
            if len(patterns) > 60:
                continue
            for _ in range(rng.choice((0, 1, 1, 2))):
                if rng.random() < 0.7:
                    del patterns[rng.randrange(len(patterns))]
                elif patterns:
                    patterns[rng.randrange(len(patterns))] = random_pattern(kind, depth, rng)
                if not patterns:
                    break
            rng.shuffle(patterns)
        if rng.random() < 0.3:
            # A wrong pattern as a whole arm, or in place of something inside one.
            at = rng.randrange(len(patterns) + 1)
            text = [written(p) for p in patterns]
            if rng.random() < 0.5 or at == len(text):
                text[at:at] = [rng.choice(WRONG)]
            else:
                spots = list(re.finditer(r"-?\w+(?=[,)]|$)", text[at]))
                if spots:
                    spot = rng.choice(spots)
                    text[at] = text[at][:spot.start()] + rng.choice(WRONG) + text[at][spot.end():]
            sets.append((None, text))
        else:
            sets.append((kind, patterns))
    return sets, small


def matches(driver, count, seed):
    rng = random.Random(int(seed))
    sets, small = match_sets(int(count), rng)

    def declared(enums):
        def name(kind):
            return kind if isinstance(kind, str) else f"({', '.join(map(name, kind[1:]))})" if kind[0] == "()" else f"{kind[0]}<{', '.join(map(name, kind[1:]))}>"
        return " ".join(
            f"enum {enum} {{ " + ", ".join(case + (f"({', '.join(map(name, inside))})" if inside else "") for case, inside in cases.items()) + " }"
            for enum, cases in enums.items())

    # The second program declares a case twice, and Option again with other cases.
    usual = declared(ENUMS) + " enum Extra { e0, e1(Int) } enum Last { zero, twice }\n"
    odd = declared(ENUMS) + " enum Extra { e0(Int), e0, e1(Int, Int), e1 } enum Option { zero, some(Bool, Bool) } enum Last { twice, twice(Bool) }\n"
    size = 100
    programs = []
    for start in range(0, len(sets), size):
        lines = "".join('test "" { match 0 { ' + "".join(f"{p if isinstance(p, str) else written(p)} -> 0, " for p in patterns) + "} }\n"
                        for _, patterns in sets[start:start + size])
        programs += [(f"matches {start} to {start + size}", (usual + lines).encode())]
        if start >= small:
            programs += [(f"matches {start} to {start + size} with odd enums", (odd + lines).encode())]
    results = Comparison(driver, "either", f"matches-{seed}").data(programs)
    missed = complete = untyped = 0
    for (name, _), diagnostics in zip(programs, results):
        broken = [d for d in diagnostics if not diagnostic_kind(d["message"])]
        if broken:
            sys.exit(f"{name} should parse: {shown(broken)}")
        if name.endswith("odd enums"):
            continue
        start = int(name.split()[1])
        gaps = {d["line"] - 2: d["message"] for d in diagnostics if d["message"].startswith(GAP)}
        for i, (kind, patterns) in enumerate(sets[start:start + size]):
            if kind is None:
                untyped += 1
                continue
            missed, complete = missed + (i in gaps), complete + (i not in gaps)
            problem = wrong_answer(kind, patterns, gaps.get(i))
            if problem:
                sys.exit(f"match {{ {', '.join(map(written, patterns))} }} gives {gaps.get(i)!r}, {problem}")
    if not (missed > 1000 and complete > 1000 and (untyped > 100 or int(count) < 1000)):
        sys.exit(f"seed {seed}: too few matches of one kind: {missed} miss a value, {complete} don't and {untyped} mix types")
    return (
        f"seed {seed}: all {small} small sets of patterns and {count} random ones give the same result. {missed} miss a value and {complete} don't, "
        f"which a list of the values confirms. {untyped} more mix types")


# The message of each diagnostic, for counting which ones random edits reach.
MESSAGES = {
    "type twice": "type '.*' is declared twice", "enum twice": "enum '.*' is declared twice", "case twice": "case '.*' is already declared in",
    "function twice": "'.*' is already declared$", "case as a variable": ".*is a case name; pick", "let pattern": "let needs a", "var pattern": "var needs a",
    "outer var": "can't assign to", "not a var": ".*is not a var;", "unknown name": "unknown name .*'$", "unknown name with a suggestion": "unknown name .*\\?$",
    "for pattern": "for needs a", "break": "break and continue", "return": "return only", "missing field": ".* is missing field", "extra field": ".* has no field .*'$",
    "extra field with a suggestion": ".* has no field .*\\?$", "unknown type": "unknown type .*'$", "unknown type with a suggestion": "unknown type .*\\?$",
    "arm for everything": "this arm .*run$", "arm for everything with a suggestion": "this arm .*\\?$", "missing case": "match does not",
    "if let that always matches": "this pattern always", "?": r"\? only works", "number of values": ".* carries ", "unknown case": "unknown case .*'$",
    "unknown case with a suggestion": "unknown case .*\\?$",
}


def diagnostic_kind(message):
    """The kind of a diagnostic, or None for an error of the lexer or the parser."""
    for kind, start in MESSAGES.items():
        if re.match(start, message, re.S) and not message.startswith("expected "):
            return kind
    return None


def tally(driver, cases, seed, what):
    """Compares the cases and counts them by diagnostic. From 2,000 cases on, each has to come up."""
    seen = collections.Counter()
    # In parts, so that a long run doesn't hold every result at once.
    for start in range(0, len(cases), 1000):
        for diagnostics in Comparison(driver, "either").data(cases[start:start + 1000]):
            kinds = {diagnostic_kind(d["message"]) or "broken" for d in diagnostics}
            seen.update(kinds or {"no errors"})
            seen["several errors"] += len(diagnostics) > 1
    counts = ", ".join(f"{seen[kind]} {kind}" for kind in MESSAGES)
    missing = {"no errors", *MESSAGES} - set(seen)
    if missing and len(cases) >= 2000:
        sys.exit(f"seed {seed}: the {what} never reached {sorted(missing)}")
    return (
        f"seed {seed}: {len(cases)} {what} give the same result. {seen['no errors']} have no errors, {seen['broken']} don't parse and "
        f"{seen['several errors']} have several errors. How many have each: {counts}")


class Source:
    """A file's tokens, and where its tree has names and patterns."""

    def __init__(self, name):
        path = os.path.join(ROOT, name)
        self.name, self.text = name, read(name).decode()
        data = read(name)
        self.tokens = []
        at = {}
        for line in reference(path, "dump-tokens")[0].splitlines()[:-1]:
            place, span, kind = line.split(b" ")[:3]
            start, end = map(int, span.split(b".."))
            at[place.decode()] = len(self.tokens)
            self.tokens.append((start, end, kind.decode(), data[start:end]))
        self.data = data
        self.nodes = collections.defaultdict(list)
        for line in reference(path, "dump-ast")[0].decode().splitlines():
            _, kind, *fields = line.split(" ")
            if fields and re.fullmatch(r"\d+:\d+", fields[0]) and kind not in ("ex_string", "pat_string", "source"):
                self.nodes[kind].append(at[fields[0]])
        self.lines = data.split(b"\n")
        self.words = sorted({t[3] for t in self.tokens if t[2] == "ident"} - KEYWORDS)
        self.cases = [self.tokens[i][3] for i in self.nodes["case"]] + [b"ok", b"err", b"some", b"none"]

    def is_word(self, i, text):
        return 0 <= i < len(self.tokens) and self.tokens[i][2] != "string" and self.tokens[i][3] == text

    def closing(self, i):
        """The token that closes the bracket at token `i`."""
        depth = 0
        for k in range(i, len(self.tokens)):
            if self.tokens[k][2] == "symbol":
                depth += (self.tokens[k][3] in b"([{") - (self.tokens[k][3] in b")]}")
                if not depth:
                    return k
        return i

    def pattern(self, i):
        """The bytes of the pattern that starts at token `i`."""
        last = i
        if self.is_word(i, b"("):
            last = self.closing(i)
        elif self.is_word(i + 1, b"("):
            last = self.closing(i + 1)
        return self.tokens[i][0], self.tokens[last][1]

    def chunk(self, i):
        """The line after the statement, the arm or the declaration that starts on line `i`, going by how
        the files are indented."""
        def indent(line):
            return len(line) - len(line.lstrip())
        end = i + 1
        while end < len(self.lines):
            line = self.lines[end]
            if line.strip() and indent(line) <= indent(self.lines[i]):
                if indent(line) < indent(self.lines[i]) or not line.lstrip().startswith((b"}", b")", b"]", b".")):
                    break
            end += 1
        while end > i + 1 and not self.lines[end - 1].strip():
            end -= 1
        return end


KEYWORDS = {
    b"type", b"enum", b"fn", b"test", b"let", b"var", b"match", b"if", b"else", b"true", b"false", b"expect", b"for", b"in", b"while", b"break", b"continue",
    b"return",
}
STATEMENT = re.compile(rb"\s+(?:(?:let|var|for|while|if|return|expect|match)\b|\w+ = )")
ASSIGNMENT = re.compile(rb"\s+\w+ = .*[^{]")
DECLARATION = re.compile(rb"(type|enum|fn|test) ")
ARM = re.compile(rb"\s+\S.* -> .*[^{]$|\s+\S.* -> \{$")
PATTERNS = [b"_", b"other", b"true", b"1", b'"s"', b"none", b"some(_)", b"some(some(x))", b"ok(_, _)", b"(a, b)", b"(1, _)", b"missing(x)", b"sone(x)", b"okk(_)"]
INSERTED = [
    b"break", b"continue", b"return 1", b"some(1)?", b"let none = 1", b"var some(x) = 1", b"let (a, 1) = 1", b"for ok in [] { }", b"if let x = 1 { x }", b"if let _ = 1 { } else { }", b"expect some(1)?", b"Missing { a: 1 }",
    b"HttpErrr { }", b"HttpError { stats: 1 }", b"(err, x) -> x", b"match 1 { }", b"match 1 { true -> 1 }", b"var counted = 1 x -> { counted = x }", b"let fixed = 1 fixed = 2",
    b"match 1 { nonee -> 1, _ -> 2 }", b"match 1 { _ -> 1, _ -> 2 }",
]


def typo(word, rng):
    """`word` after one or two edits of a letter."""
    letters = bytearray(word)
    for _ in range(rng.choice((1, 1, 2))):
        at, letter = rng.randrange(len(letters) + 1), rng.choice(b"abcdefghijklmnopqrstuvwxyz_")
        kind = rng.randrange(3)
        if kind == 0 and len(letters) > 1:
            del letters[at:at + 1]
        elif kind == 1:
            letters[at:at + 1] = bytes([letter])
        else:
            letters[at:at] = bytes([letter])
    return bytes(letters)


def replaced(source, i, text):
    start, end = source.tokens[i][:2]
    return source.data[:start] + text + source.data[end:]


def edit(source, rng):
    """The file after one edit that keeps it close to a program, or None if the file has no place for it."""
    def node(*kinds):
        found = [i for kind in kinds for i in source.nodes[kind]]
        return rng.choice(found) if found else None

    def chunk(start):
        found = [i for i, line in enumerate(source.lines) if start.match(line)]
        if not found:
            return None
        i = rng.choice(found)
        return i, source.chunk(i)

    def moved(cut, paste, lines):
        """The file without the lines of `cut`, if it isn't None, and with `lines` before line `paste`."""
        before, after = source.lines[:paste], source.lines[paste:]
        if cut:
            before = source.lines[:min(cut[0], paste)] + source.lines[cut[1]:paste]
            after = source.lines[paste:cut[0]] + source.lines[max(cut[1], paste):] if paste <= cut[0] else after
        return b"\n".join(before + lines + after)

    kind = rng.randrange(16)
    if kind in (0, 1):  # misspell a name, or use another one
        i = node("ex_name", "ex_name", "ex_name", "st_assign")
        if i is not None:
            return replaced(source, i, typo(source.tokens[i][3], rng) if kind == 0 else rng.choice(source.words))
    elif kind in (2, 3):  # delete a statement, an arm or a declaration
        found = chunk(rng.choice((STATEMENT, ARM, ARM, DECLARATION)))
        if found:
            return moved(found, found[0], [])
    elif kind == 4:  # write one twice
        found = chunk(rng.choice((STATEMENT, ARM, DECLARATION, DECLARATION)))
        if found:
            return moved(None, found[1], source.lines[found[0]:found[1]])
    elif kind in (5, 6):  # move one before or after another, often out of its block
        start = rng.choice((STATEMENT, STATEMENT, ARM))
        found, other = chunk(start), chunk(start)
        if found and not found[0] < other[0] < found[1]:
            paste = rng.choice(other)
            if not found[0] < paste < found[1]:
                return moved(found, paste, source.lines[found[0]:found[1]])
    elif kind == 7:  # let against var
        i = node("st_let", "st_var")
        if i is not None:
            return replaced(source, i, b"var" if source.is_word(i, b"let") else b"let")
    elif kind == 8:  # an assignment instead of a declaration, and the other way round
        i = node("st_let", "st_var", "st_assign")
        if i is not None and source.is_word(i + 1, b"="):
            return replaced(source, i, b"let " + source.tokens[i][3])
        if i is not None and source.is_word(i + 2, b"="):
            return replaced(source, i, b"")
    elif kind in (9, 10):  # another pattern, from the file or not
        i = node("pat_bind", "pat_variant", "pat_tuple")
        if i is not None:
            start, end = source.pattern(i)
            other = node("pat_variant", "pat_tuple", "pat_bind")
            text = rng.choice(PATTERNS) if rng.random() < 0.6 else source.data[slice(*source.pattern(other))]
            return source.data[:start] + text + source.data[end:]
    elif kind == 11:  # misspell a case in a pattern, or change the number of its values
        i = node("pat_variant")
        if i is not None:
            if rng.random() < 0.5:
                return replaced(source, i, typo(source.tokens[i][3], rng))
            return replaced(source, i + 1, b"(_, " if rng.random() < 0.7 else b"() -> 0 (")
    elif kind == 12:  # a case name for a variable
        i = node("pat_bind", "ex_lambda", "fn")
        if i is not None:
            if source.is_word(i, b"fn"):
                i += 3
            elif source.is_word(i, b"("):
                i += 1
            if source.tokens[i][2] == "ident":
                return replaced(source, i, rng.choice(source.cases))
    elif kind == 13:  # a field or the type of a record
        i = node("ex_record")
        if i is not None:
            fields = [k for k in range(i + 2, source.closing(i + 1)) if source.tokens[k][2] == "ident" and source.is_word(k + 1, b":")]
            k = rng.choice(fields + [i])
            if k != i and rng.random() < 0.3:
                return replaced(source, k, rng.choice(source.words))
            return replaced(source, k, typo(source.tokens[k][3], rng).capitalize() if k == i else typo(source.tokens[k][3], rng))
    elif kind == 14:  # a name that is declared already
        i = node("type", "enum", "fn", "case")
        other = node("type", "enum", "fn", "case")
        if i is not None:
            i += source.tokens[i][3] in KEYWORDS
            other += source.tokens[other][3] in KEYWORDS
            if source.tokens[i][2] == source.tokens[other][2]:
                return replaced(source, i, source.tokens[other][3])
    else:  # a statement that is wrong in most places, or an assignment inside a lambda
        assigned = [i for i, line in enumerate(source.lines) if ASSIGNMENT.fullmatch(line)]
        if assigned and rng.random() < 0.3:
            i = rng.choice(assigned)
            return moved((i, i + 1), i, [b"  input -> {" + source.lines[i] + b" }"])
        found = chunk(STATEMENT)
        if found:
            paste = rng.choice(found)
            return moved(None, paste, [b"  " + rng.choice(INSERTED)])
    return None


def edited_again(job):
    """The source with another edit if there is a seed for one, which needs the places of its tokens again."""
    data, seed = job
    if seed is None:
        return data
    with tempfile.TemporaryDirectory() as scratch:
        path = os.path.join(scratch, "again.kite")
        with open(path, "wb") as file:
            file.write(data)
        if reference(path, "dump-ast")[2] != 0:
            return data
        source = Source(path)
        changed = edit(source, random.Random(seed))
        return changed if changed is not None else data


def program_edits(count, seed):
    """(name, source) for each random edit of a program."""
    count, rng = int(count), random.Random(int(seed))
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        sources = list(pool.map(Source, tracked()))
        # A large file takes many times as long to check as a small one, so the small ones come up more often.
        weights = [1 / (len(source.data) + 2000) for source in sources]
        names, jobs = [], []
        while len(jobs) < count:
            [source] = rng.choices(sources, weights)
            changed = edit(source, rng)
            if changed is not None and changed != source.data:
                names.append(f"edit {len(jobs)} of seed {seed}, of {source.name}")
                jobs.append((changed, rng.randrange(1 << 32) if rng.random() < 0.2 else None))
        return list(zip(names, pool.map(edited_again, jobs)))


def random_edits(driver, count, seed):
    return tally(driver, program_edits(count, seed), seed, "random edits of names, patterns, statements and declarations")


def token_edits(driver, count, seed):
    """The edits of `parsecheck.py random` with this count and seed that parse."""
    cases = parsecheck.edits(int(count), int(seed))
    comparison = Comparison(driver)

    def parses(case):
        i, (_, data) = case
        return run(driver, "dump-ast", comparison.write(i, data))[2] == 0

    with ThreadPoolExecutor(os.cpu_count()) as pool:
        parsed = [case for case, good in zip(cases, pool.map(parses, enumerate(cases))) if good]
    found = [kind for diagnostics in Comparison(driver).data(parsed) for kind in {diagnostic_kind(d["message"]) for d in diagnostics}]
    if None in found or len(parsed) * 20 < len(cases):
        sys.exit(f"seed {seed}: {len(parsed)} of {len(cases)} edits parse, and some of those may not")
    return f"seed {seed}: {len(parsed)} of {count} random edits of tokens parse and give the same result, with {len(set(found))} of {len(MESSAGES)} kinds of error"


LARGE_BUDGET = ("--max-steps", "100000000")


def interpreter(lexer, parser, checker, wanted):
    """The text of each file, of the joined parts and of each pinned source, in both forms, under the default
    budgets. The joined parts take between 7,000,000 and 8,000,000 of the 10,000,000 steps. Only interpreter.kite
    gets more. Alone it has an unknown name on many lines, and each is compared with every name in scope."""
    names = tracked()
    expect_count(names, wanted)
    parts = [lexer, parser, checker]
    joined = b"".join(read(part) for part in parts)
    pinned = [source for _, source, _, _ in error_cases()] + [source for source in json_cases() if is_utf8(source)]
    largest = read("compiler/interpreter.kite")
    cases, large = [], []
    with tempfile.TemporaryDirectory() as scratch:
        path = os.path.join(scratch, "case.kite")
        for data in [read(name) for name in names] + [joined] + pinned:
            with open(path, "wb") as file:
                file.write(data)
            for form, function in (("text", "dump_diagnostics"), ("json", "dump_diagnostics_json")):
                out, _, status = check(KITE, path, form)
                case = (function, [path.encode(), data], status, out.removesuffix(b"? ms\n") if form == "text" else out)
                (large if data == largest else cases).append(case)
    calls_in_interpreter(parts, cases)
    calls_in_interpreter(parts, large, LARGE_BUDGET)
    return (
        f"in the interpreter, {len(names)} files, the joined compiler and {len(pinned)} sources with errors give the same text and JSON "
        f"under its default budgets, and interpreter.kite with {' '.join(LARGE_BUDGET)}")


GROUPS = {
    "ties": ties, "files": files, "errors": errors, "json": json_texts, "limits": limits, "nesting": nesting, "matches": matches,
    "random": random_edits, "tokens": token_edits, "interpreter": interpreter,
}


def main():
    if len(sys.argv) < 3 or sys.argv[2] not in GROUPS:
        sys.exit(__doc__)
    line = GROUPS[sys.argv[2]](os.path.abspath(sys.argv[1]), *sys.argv[3:])
    print(line + pins.finish())


if __name__ == "__main__":
    main()
