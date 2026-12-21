"""Compares `<driver> dump-ast` with `kite dump-ast`: stdout, stderr and exit status. The driver is
compiler/main.c with the compiled parts of the compiler.

usage: python3 tools/parsecheck.py <driver> files <count> <joined.kite>
       python3 tools/parsecheck.py <driver> errors|edges|nesting|limits
       python3 tools/parsecheck.py <driver> random <count> <seed>
       python3 tools/parsecheck.py <lexer.kite> interpreter <parser.kite> <count>

`files` reads every .kite file that git tracks, and <count> is how many there should be. `random`
edits the tokens of declarations from those files. The same count and seed give the same edits of the
same files. `interpreter` takes the Kite sources instead, and runs them with `kite test`.
"""

import collections
import os
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor

import census
import pins
from lexcheck import MAX_ITEMS, REFERENCE, ROOT, Comparison, expect_count, first_difference, in_interpreter, is_utf8
from lexcheck import over_the_limit, read, reference, run, tracked

COMMAND = "dump-ast"


def files(driver, wanted, joined):
    names = tracked()
    expect_count(names, wanted)
    paths = [(name, os.path.join(ROOT, name)) for name in names] + [("the joined compiler", joined)]
    lines = 0
    for (name, _), (out, _, status) in zip(paths, Comparison(driver, COMMAND, "files").paths(paths)):
        if status != 0 or not out.startswith(b"0 program "):
            sys.exit(f"kite dump-ast {name} should print a program and exit with 0")
        lines += out.count(b"\n")
    return f"{len(names)} files and the joined compiler give the same dump, {lines} lines"


# Each place in Parser.swift that can fail, as its function, the call and which one it is there, with
# sources that fail at it. A source is the whole file, and one that starts with `|` is the body of
# `test "" { ... }`, whose first byte is 1:11. `$` is where the error is. The tool checks that every place
# has a source, and the error's message and position. It can't see which of two places with one message
# failed, so check that by hand for a new source.
ERRORS = [
    ("parseProgram throw 1", "expected 'type', 'enum', 'fn' or 'test' but found ", {
        "$1": "'1'", "$\"fn\" f": '"fn"', "fn f() -> Int {}\n  $}": "'}'", "$let x = 1": "'let'", "test \"\" {} $Type": "'Type'"}),
    ("annotation expect ) 1", "expected ')' but found ", {"type T { a: (Int, B$}": "'}'", "type T { a: (Int$": "end of file"}),
    ("annotation typeName 1", "expected a type name but found ", {
        "type T { a: $int }": "'int'", "type T { a: ($) }": "')'", "type T { a: List<$> }": "'>'",
        "type T { a: (Int, $) }": "')'", "enum E { a(Int, b: $\"x\") }": '"x"', "enum E { a($1) }": "'1'",
        "fn f() -> ${}": "'{'", "fn f(a: $": "end of file", "enum E { a($b c: Int) }": "'b'"}),
    ("annotation expect > 1", "expected '>' but found ", {"type T { a: List<Int$}": "'}'", "fn f(a: A<B, C$": "end of file", "fn f(a: A<B$>= 1": "'>='"}),
    ("skipGenerics typeName 1", "expected a type name but found ", {"type T<$> {}": "'>'", "enum E<A, $b> {}": "'b'", "type T<$": "end of file"}),
    ("skipGenerics expect > 1", "expected '>' but found ", {"type T<A ${}": "'{'", "enum E<A, B$": "end of file"}),
    ("parseTypeDecl typeName 1", "expected a type name but found ", {"type $t {}": "'t'", "type $\"T\" {}": '"T"', "type$": "end of file"}),
    ("parseTypeDecl expect { 1", "expected '{' but found ", {"type T $a": "'a'", "type T$": "end of file", "type T<A>$(": "'('"}),
    ("parseTypeDecl ident 1", "expected a name but found ", {
        "type T { $A: Int }": "'A'", "type T { $if: Int }": "'if'", "type T { a: Int,$, }": "','", "type T { $\"a\": Int }": '"a"', "type T {$": "end of file"}),
    ("parseTypeDecl expect : 1", "expected ':' but found ", {"type T { a $Int }": "'Int'", "type T { a$": "end of file", "type T { a $\":\" Int }": '":"'}),
    ("parseEnumDecl typeName 1", "expected a type name but found ", {"enum $e {}": "'e'", "enum$": "end of file"}),
    ("parseEnumDecl expect { 1", "expected '{' but found ", {"enum E $= a": "'='", "enum E$": "end of file"}),
    ("parseEnumDecl ident 1", "expected a name but found ", {"enum E { $A }": "'A'", "enum E { $true }": "'true'", "enum E { a,$, }": "','", "enum E { a$": "end of file"}),
    ("parseEnumDecl expect ) 1", "expected ')' but found ", {"enum E { a(Int $b) }": "'b'", "enum E { a(Int$": "end of file"}),
    ("parseFn ident 1", "expected a name but found ", {"fn $F() -> Int {}": "'F'", "fn $test() -> Int {}": "'test'", "fn$": "end of file"}),
    ("parseFn expect ( 1", "expected '(' but found ", {"fn f $-> Int {}": "'->'", "fn f$": "end of file"}),
    ("parseFn ident 2", "expected a name but found ", {"fn f($1: Int) -> Int {}": "'1'", "fn f(a: Int,$, b: Int) -> Int {}": "','", "fn f($in: Int) -> Int {}": "'in'", "fn f($": "end of file"}),
    ("parseFn expect : 1", "expected ':' but found ", {"fn f(a$) -> Int {}": "')'", "fn f(a$": "end of file"}),
    ("parseFn expect ) 1", "expected ')' but found ", {"fn f(a: Int $b: Int) -> Int {}": "'b'", "fn f(a: Int$": "end of file"}),
    ("parseFn expect -> 1", "expected '->' but found ", {"fn f() ${}": "'{'", "fn f()$": "end of file", "fn f() $- > Int {}": "'-'"}),
    ("parseTest throw 1", "expected the test's name as a string", {"test $t {}": "", "test ${}": "", "test$": ""}),
    ("parseBlock expect { 1", "expected '{' but found ", {
        "fn f() -> Int $1": "'1'", "fn f() -> Int$": "end of file", "test \"t\" $= 1": "'='", "|for x in xs $1": "'1'", "|while a, max 1 $1": "'1'",
        "|if a $b": "'b'", "|if a {} else $b": "'b'", "|if let a = b $c": "'c'", "test \"\" { if a {} else$}": "'}'", "test \"\" $\"{\"": '"{"'}),
    ("parseBlock throw 1", "expected '}' but found end of file", {"test \"\" {$": "", "test \"\" { a\n  $": "", "test \"\" { if a {} // }$": "", "fn f() -> Int { { }$": ""}),
    ("parseStmt expect = 1", "expected '=' but found ", {"|let a $1": "'1'", "|let a $== 1": "'=='", "test \"\" { let a$": "end of file", "|let a$: Int = 1": "':'"}),
    ("parseStmt expect = 2", "expected '=' but found ", {"|var (a, b) $+= 1": "'+='", "test \"\" { var a$": "end of file"}),
    ("parseStmt expect in 1", "expected 'in' but found ", {"|for x $= 1": "'='", "|for x $\"in\" y {}": '"in"', "test \"\" { for x$": "end of file"}),
    ("parseStmt throw 1", "a while loop needs a cap on its iterations: while condition, max 1000 { ... }", {
        "|while a ${}": "", "|while a, $3 {}": "", "|while a, $\"max\" 3 {}": "", "test \"\" { while a$": "", "test \"\" { while a,$": "", "|while a $max 3 {}": ""}),
    ("parseStmt throw 2", "kite has no '", {
        "|x $+= 1": "+='; write x = x + value", "|x $-= 1": "-='; write x = x - value", "|x $*= 1": "*='; write x = x * value",
        "|a.b[f(1)] $+= 1": "+='; write a.b[f(1)] = a.b[f(1)] + value", "|f(\n  1) // c\n $-= 1": "-='; write f(\n  1) = f(\n  1) - value",
        "|1 + (2) $*= 1": "*='; write 1 + (2) = 1 + (2) * value", "|x[\"\udcff\udce2\udc82\"] $+=": "+='; write x[\"\ufffd\ufffd\"] = x[\"\ufffd\ufffd\"] + value"}),
    ("parseStmt throw 3", "fields can't be assigned; build a new record with ", {
        "|p.x $= 1": "p = p.with(x: value)", "|p.q.x $= 1": "x = x.with(x: value)", "|p.x[0][1] $= 1": "p = p.with(x: value)",
        "|f(1).x $= 1": "x = x.with(x: value)", "|t.0 $= 1": "t = t.with(0: value)", "|p.if $=": "p = p.with(if: value)"}),
    ("parseStmt throw 4", "only a var, or an index of one like xs[i], can be assigned", {
        "|1 $= 1": "", "|f() $= 1": "", "|f()[0] $= 1": "", "|a + b $= 1": "", "|(a, b) $= 1": "", "|\"a\" $=": "", "|{} $= 1": "", "|-a $= 1": "", "|a? $= 1": "", "|x -> x $= 1": ""}),
    ("parsePostfix throw 1", "expected a field or method name after '.'", {"|a.$B": "", "|a.$\"b\"": "", "|a.$(b)": "", "test \"\" { a.$": "", "|a.$.b": ""}),
    ("parsePostfix expect ] 1", "expected ']' but found ", {"|a[1$, 2]": "','", "test \"\" { a[1$": "end of file"}),
    ("parseArgs expect ) 1", "expected ')' but found ", {"|f(1 $2)": "'2'", "test \"\" { f(a: 1$": "end of file", "|f(a $\":\" 1)": '":"'}),
    ("parsePrimary integer 1", "integer literal ", {
        "|$9223372036854775808": "9223372036854775808 is too large", "|-$9223372036854775808": "9223372036854775808 is too large",
        "|$" + "0" * 30 + "99999999999999999999": "0" * 30 + "99999999999999999999 is too large"}),
    ("parsePrimary throw 1", "'", {"|$T": "T' is a type; build a value with T { field: value }", "|$T(1)": "T' is a type; build a value with T { field: value }", "|$T\"{\"": "T' is a type; build a value with T { field: value }", "test \"\" { $Ab": "Ab' is a type; build a value with Ab { field: value }"}),
    ("parsePrimary ident 1", "expected a name but found ", {"|a + $let": "'let'", "|$else {}": "'else'", "|f($for)": "'for'", "|let a = $return 1": "'return'", "|(a, $type) + 1": "'type'", "|$in -> 1": "'in'"}),
    ("parsePrimary ident 2", "expected a name but found ", {"|($let) -> 1": "'let'", "|(a, $if) -> 1": "'if'"}),
    ("parsePrimary expect ) 2", "expected ')' but found ", {"|(1 $2)": "'2'", "test \"\" { (a$": "end of file", "|(a -> b $c)": "'c'"}),
    ("parsePrimary expect ) 3", "expected ')' but found ", {"|(1, 2 $3)": "'3'", "test \"\" { (a, b$": "end of file"}),
    ("parsePrimary expect ] 1", "expected ']' but found ", {"|[1 $2]": "'2'", "test \"\" { [a$": "end of file", "|[1, 2$)": "')'"}),
    ("parsePrimary throw 2", "expected an expression but found ", {
        "|a + $)": "')'", "|($)": "')'", "|(1, $)": "')'", "|[$,]": "','", "|a +$}": "'}'", "|x +$+": "'+'", "|let a = $= 1": "'='",
        "|f($*)": "'*'", "|a[$]": "']'", "|match a { b -> $}": "'}'", "|return$}": "'}'", "|T { a: $}": "'}'", "|expect $}": "'}'", "|a = $}": "'}'", "|$.b": "'.'", "|$-> 1": "'->'"}),
    ("parsePrimary throw 3", "expected an expression but found end of file", {
        "test \"\" { a +$": "", "test \"\" { let a =$": "", "test \"\" { f($": "", "test \"\" { [$": "", "test \"\" { !$": "", "test \"\" { return$": "", "test \"\" { expect$": "", "test \"\" { if$": "", "test \"\" { x ->$": "", "test \"\" { a =$": "", "test \"\" { match$": "", "test \"\" { while$": ""}),
    ("parseRecord ident 1", "expected a name but found ", {"|T { $1 }": "'1'", "|T { $match: 1 }": "'match'", "|T { a: 1,$, }": "','", "test \"\" { T {$": "end of file"}),
    ("parseRecord expect : 1", "expected ':' but found ", {"|T { a $= 1 }": "'='", "|T { a $}": "'}'", "test \"\" { T { a$": "end of file"}),
    ("parseMatch expect { 1", "expected '{' but found ", {"|match a $b -> 1": "'b'", "test \"\" { match a$": "end of file"}),
    ("parseMatch expect -> 1", "expected '->' but found ", {"|match a { b $= 1 }": "'='", "|match a { b $}": "'}'", "test \"\" { match a { b$": "end of file"}),
    ("parseIf expect = 1", "expected '=' but found ", {"|if let a ${}": "'{'", "test \"\" { if let a$": "end of file"}),
    ("parsePattern integer 1", "integer literal ", {"|match a { $9223372036854775808 -> 1 }": "9223372036854775808 is too large"}),
    ("parsePattern integer 2", "integer literal ", {"|match a { -$9223372036854775808 -> 1 }": "9223372036854775808 is too large"}),
    ("parsePattern expect ) 1", "expected ')' but found ", {"|let (a $b) = 1": "'b'", "test \"\" { let (a, b$": "end of file"}),
    ("parsePattern ident 1", "expected a name but found ", {"|let $if = 1": "'if'", "|for $in xs {}": "'in'", "|match a { $fn(b) -> 1 }": "'fn'"}),
    ("parsePattern expect ) 2", "expected ')' but found ", {"|match a { b(c $d) -> 1 }": "'d'", "test \"\" { match a { b(c$": "end of file"}),
    ("parsePattern throw 1", "expected a pattern but found ", {
        "|let $= 1": "'='", "|let $-a = 1": "'-'", "|let ($) = 1": "')'", "|let (a, $) = 1": "')'", "|match a { $T -> 1 }": "'T'", "|match a { b -> 1,$, }": "','",
        "|match a { b($,) -> 1 }": "','", "test \"\" { let$": "end of file", "test \"\" { match a {$": "end of file", "|for $[a] in b {}": "'['"}),
]

# These can't fail, because the code just before each has looked at the same token.
CANNOT_FAIL = {
    "parseTypeDecl expect } 1", "parseEnumDecl expect } 1", "parseRecord expect } 1", "parseMatch expect } 1",
    "parseArgs expect ( 1", "parseRecord expect { 1", "parsePrimary expect ) 1", "parsePrimary expect -> 1",
}
# These raise the errors of the calls that are listed.
HELPERS = {"expect throw 1", "ident throw 1", "typeName throw 1", "integer throw 1"}


def failing_places():
    """The label of every place in Parser.swift that can fail, in order."""
    found, function, seen = [], "", collections.Counter()
    for line in read("Sources/kite/Parser.swift").decode().split("\n"):
        function = (re.findall(r"func (\w+)", line) or [function])[-1]
        if line.strip().startswith("//"):
            continue
        for text, name, throw in re.findall(r'try (?:self\.)?expect\("([^"]+)"\)|try (ident|typeName|integer)\(|(throw )', line):
            call = f"{function} " + (f"expect {text}" if text else name or throw.strip())
            seen[call] += 1
            found.append(f"{call} {seen[call]}")
    return found


def error_cases():
    """(label, source, place, message) for every source in ERRORS."""
    cases = []
    for label, start, sources in ERRORS:
        for shown, rest in sources.items():
            source = ('test "" { ' + shown[1:] + " }" if shown.startswith("|") else shown).encode(errors="surrogateescape")
            at = source.index(b"$")
            line_start = source.rfind(b"\n", 0, at) + 1
            place = f"{source.count(10, 0, at) + 1}:{at - line_start + 1}"
            cases.append((label, source[:at] + source[at + 1:], place, (start + rest).encode()))
    return cases


def errors(driver):
    places = set(failing_places())
    labels = {label for label, _, _ in ERRORS}
    if places != labels | CANNOT_FAIL | HELPERS:
        sys.exit(f"Parser.swift can fail in other places than ERRORS lists: {sorted(places ^ (labels | CANNOT_FAIL | HELPERS))}")
    cases = error_cases()
    kite_places = kite_census()
    missing, _ = census.missing(kite_places, [message for _, _, _, message in cases])
    if missing:
        sys.exit(f"no case in ERRORS has the message of {missing} in compiler/parser.kite")
    comparison = Comparison(driver, COMMAND, "errors")
    results = comparison.data([(repr(source), source) for _, source, _, _ in cases])
    wrong = []
    for i, ((label, source, place, message), (out, _, status)) in enumerate(zip(cases, results)):
        path = os.path.join(comparison.scratch.name, f"{i}.kite")
        wanted = f"{path}:{place}: error: ".encode() + message + b"\n"
        if out != wanted or status != 1:
            wrong.append(f"{label}: {source!r} should print {wanted!r} and exit with 1, but printed {out!r} and exited with {status}")
    if wrong:
        sys.exit("\n".join(wrong[:20]))
    return (
        f"{len(cases)} sources that don't parse give the same error, from all {len(labels)} places in Parser.swift that can fail. "
        f"They have the messages of {census.summary(kite_places, 'parser')}")


# Every kind of node, and what isn't printable ASCII in each text.
SAMPLE = b"""type P<A, B> { a: Int, b: List<(Int, String)> }
enum E { c, d(Int, n: Option<P>) }
fn f(x: Int, y: (Int,
  E)) -> Result<Int, E> {
  let (a, _) = (1, "\xc3\xa9 \\n\\\\")
  var b = [true, x?]
  b[a][0] = P { a: 1, b: -a }.b(c, n: 2)
  for d in b { continue }
  while !a, max 3 { break }
  if a { } else if let some(c) = b { 1 } else { }
  return match a { -1 -> x -> 1, "s" -> (x, y) -> { z = t.0 } true -> a[0] d(e) -> 5 }
}
test "\xe2\x82 t" {
\t  expect a + 1 == b
  expect a < b expect a
}
"""
# A `$` marks the end of a line that ends in spaces.
SAMPLE_DUMP = rb"""0 program types=1 enums=1 fns=1 tests=1
1 type 1:1 P generic=true
2 field a
3 annotation 1:19 Int
2 field b
3 annotation 1:27 List
4 annotation 1:32 (Int, String)
1 enum 2:1 E generic=false
2 case 2:10 c
2 case 2:13 d
3 annotation 2:15 Int
3 annotation 2:23 Option
4 annotation 2:30 P
1 fn 3:1 f
2 param x
3 annotation 3:9 Int
2 param y
3 annotation 3:17 (Int,\x0a  E)
2 result
3 annotation 4:10 Result
4 annotation 4:17 Int
4 annotation 4:22 E
2 body
3 st_let 5:3
4 pat_tuple 5:7
5 pat_bind 5:8 a
5 pat_wildcard
4 ex_tuple
5 ex_int 1
5 ex_string \xc3\xa9 \x0a\x5c
3 st_var 6:3
4 pat_bind 6:7 b
4 ex_list
5 ex_bool true
5 ex_propagate 6:19
6 ex_name 6:18 x
3 st_assign 7:3 b
4 ex_name 7:5 a
4 ex_int 0
4 ex_call 7:32
5 ex_field 7:30 b
6 ex_record 7:13 P
7 field a
8 ex_int 1
7 field b
8 ex_binary 7:26 -
9 ex_int 0
9 ex_name 7:27 a
5 arg
6 ex_name 7:33 c
5 arg n
6 ex_int 2
3 st_for 8:3
4 pat_bind 8:7 d
4 ex_name 8:12 b
4 body
5 st_continue 8:16
3 st_while 9:3
4 ex_not 9:9
5 ex_name 9:10 a
4 ex_int 3
4 body
5 st_break 9:21
3 st_expr
4 ex_if 10:3
5 ex_name 10:6 a
5 ex_block
5 ex_if_let 10:17
6 pat_variant 10:24 some
7 pat_bind 10:29 c
6 ex_name 10:34 b
6 ex_block
7 st_expr
8 ex_int 1
6 ex_block
3 st_return 11:3
4 ex_match 11:10
5 ex_name 11:16 a
5 arm
6 pat_int -1
6 ex_lambda 11:26 x
7 ex_int 1
5 arm
6 pat_string s
6 ex_lambda 11:41 x,y
7 ex_block
8 st_assign 11:53 z
9 ex_field 11:58 0
10 ex_name 11:57 t
5 arm
6 pat_bool true
6 ex_index 11:72
7 ex_name 11:71 a
7 ex_int 0
5 arm
6 pat_variant 11:76 d
7 pat_bind 11:78 e
6 ex_int 5
1 test 13:1 \xef\xbf\xbd t
2 st_expect 14:4 asserts=false insert=445 replace=445..450
3 source a + 1
3 indent \x09  $
3 ex_binary 14:13 +
4 ex_name 14:11 a
4 ex_int 1
3 ex_name 14:20 b
2 st_expect 15:3 asserts=true insert=465 replace=none
3 source a < b
3 indent   $
3 ex_binary 15:12 <
4 ex_name 15:10 a
4 ex_name 15:14 b
2 st_expect 15:16 asserts=false insert=474 replace=none
3 source a
3 indent   $
3 ex_name 15:23 a""".replace(b"$\n", b"\n")


def node_kinds():
    """Every kind of line that AstDump.swift prints."""
    source = read("Sources/kite/AstDump.swift").decode()
    return set(re.findall(r'line\([^"\n]*"([a-z_]+)', source)) | {"arg"}


def kite_node_kinds():
    """Every kind of line that the dump in compiler/parser.kite prints: the first word of a literal that starts an
    item, from parse_dump to parse_place."""
    source = census.code("parser")
    dump = source[source.index("fn parse_dump("):source.index("fn parse_place(")]
    return set(re.findall(r'(?m)(?:\(|^\s*)"([a-z_]+)(?: |")', dump))


def kite_census():
    """The messages of compiler/parser.kite. parse_need says what it expected."""
    needed = [(label, re.compile("expected '" + shape.pattern + "' but found", re.S)) for label, shape in census.calls("parser", ["parse_need"], 2)]
    return census.calls("parser", ["parse_fail"], 2) + needed


OPERATORS = ["||", "&&", "==", "!=", "<", ">", "<=", ">=", "+", "-", "*", "/", "%"]
# What a line can end in and what the next one can start with.
ENDS = [
    "a", "1", '"s"', "f()", "a[0]", "a.b", "a?", "-a", "T { }", "{ }", "{ a }", "if a { }", "if a { } else { b }", "match a { b -> c }",
    "x -> x", "(1, 2)", "(a)", "[1]", "for x in a { }", "while a, max 1 { }", "break", "return a", "let x = a", "a = b", "expect a",
    "expect a == b", "if let some(a) = b { }",
]
STARTS = [
    "(1)", "(a, b)", "(a) -> 1", "()", "[1]", "[]", ".b", ".0", "?", "- 1", "-1", "!b", "+ 1", "== 1", "&& b", "{ }", '"s"', "1", "b",
    "if b { }", "match b { }", "else { }", "-> 1", "= 1", "+= 1", ", 1", "let y = 1", "expect b", "T { }", ";",
]


def edge_cases():
    def tests(bodies):
        return "".join(f'test "" {{ {body} }}\n' for body in bodies).encode()

    pairs = [(a, b) for a in OPERATORS for b in OPERATORS]
    inner = [
        "a", "(a == b)", "[a == b]", "{ a == b }", "x -> a == b", "(x, y) -> a == b", "if a == b { c == d } else { e == f }",
        "match a == b { c -> d == e }", "f(a == b)", "a[b == c]", "T { a: b == c }", "!(a == b)", "-a", "((a == b))", "a == b", "(a) == (b)",
    ]
    named = [
        ("the sample", SAMPLE),
        ("an empty file", b""),
        ("only a comment", b"// a"),
        ("two operators", tests(f"a {x} b {y} c" for x, y in pairs)),
        ("three operators", tests(f"-a {x} !b {y} c {x} d" for x, y in pairs)),
        ("operators at the ends of lines", tests(f"a {x}\nb {y} // c\nc" for x, y in pairs)),
        ("operators at the starts of lines", tests(f"a\n{x} b\n\n  {y} c" for x, y in pairs)),
        ("operators around a lambda", tests(f"a {x} b -> c {y} d" for x, y in pairs)),
        ("expect with two operators", tests(f"expect a {x} b {y} c" for x, y in pairs)),
        ("expect with parentheses", tests(f"expect (a {x} b) {y} c expect a {x} (b {y} c) expect (a {x} b {y} c)" for x, y in pairs)),
        ("expect with an inner ==", tests(f"expect {x} expect {x} == {y} expect {x} != {y} expect {x} == z == {y}" for x in inner for y in inner)),
        ("expect and its place", b'test "" { expect a }\n\ttest "" { b expect a == b }\n \t \ttest ""{\n\t\t expect a\n== b\nexpect\na // c\n == // d\n b }'),
        ("expect after carriage returns", b'test "" {\r\n  expect a == b\r\n}'),
        ("statements on one line", tests(["a b 1 let x = 1 y = 2 f(x) [1] return a break continue {} {}", "let a = b c = d", "return a b", "\n\na\n\n\nb\n"])),
        ("comments", tests(["f // a\n . // b\n g ( // c\n a // d\n : // e\n 1 // f\n , // g\n ) // h\n"])),
        ("comments in a tuple type", b"fn f(a: (Int, // b )\n  B // \xff\n  )) -> Int {}"),
        ("method chains", tests(["a\n.b(1)\n  .c\n.d[0]\n?\n.e", "a.b\n(1)", "a.b\n[1]", "a.0.1.b.0", "a?.b??", "a.if.match(let: 1, in: 2)"])),
        ("calls", tests(["f()()(1)[0](2)", "f(a, b,)", "f(a: 1, b, c: d)", "f(a: a -> a, b)", "(f)(1)", "{ f }(1)", "x -> x(1)", "f(\n1\n,\n2\n)"])),
        ("lambdas", tests(["_ -> 0", "x -> { }", "(a) -> a", "(a, b) -> { a b }", "x -> y -> (z, w) -> x", "(x -> x)(1)", "f(x -> x, y)", "(_, _) -> 1", "x\n->\n1", "(a,\nb)\n->1", "(a, b)", "(a)", "((a, b) -> a, c)"])),
        ("if", tests(["if a { b } c", "if a { } else { } else_", "if a { }\nelse\nif b { } else { c }", "if (a) { b }", "if { a } { b }", "if T { } { b }", "if a == b { c }", "if if a { b } { c }", "if x -> x { b }", "if a { b }.c"])),
        ("if let", tests(f"if let {p} = a {{ b }} else if let {p} = c {{ d }} else {{ e }}" for p in ["_", "x", "1", "-1", '"s"', "true", "a(b)", "a()", "a(b(c), _)", "(a, b)"])),
        ("patterns", tests(f"let {p} = 1 var {p} = 2 for {p} in a {{ }} match b {{ {p} -> 1, {p} -> 2, }}" for p in [
            "a", "_", "0", "-0", "007", "9223372036854775807", "-9223372036854775807", "- 1", "true", "false", '""', '"a\\n b"', "a()", "a(b,)", "a(b, c(d(e, -1), (f, _)))", "(a)", "((a))", "(a, (b, (c, d)))", "_a", "max"])),
        ("numbers", tests(["0 007 9223372036854775807", "-9223372036854775807", "0" * 40 + "1"])),
        ("texts", b'test "\\"\\\\ \xff\xc3\xa9" { "\xf0\x9f\x98\x80\\t" }'),
        ("records and blocks", tests(["T { a: 1, b: 2 }", "T { a: 1 b: 2 }", "T {\na: 1\nb: 2\n}", "T { a: { b }, c: T { } }", "T { }", "match T { a: 1 } { b -> c }", "match a { b -> { } c -> T { } }", "for x in T { } { }", "match { a } { }"])),
        ("match arms", tests(["match a { b -> c, d -> e }", "match a { b -> c d -> e, }", "match a { b -> c\nd -> -1\n_ -> 1 }", "match a { b -> c\n(d) -> e }", "match a { b -> x -> y c -> z }", "match a { }"])),
        ("tuples and lists", tests(["(1, 2)", "((1, 2), (3, 4))", "(1)", "((1))", "[]", "[1]", "[1,]", "[(1, 2), [3]]", "[\n1,\n2\n]", "(a, b).0", "{ 1 }"])),
        ("assignments", tests(["a = 1", "a[0] = 1", "a[b[c]][d] = e", "(a) = 1", "(a)[0] = 1", "a = b -> c", "a\n= 1", "a = -1"])),
        ("declarations", b"type A { a: Int b: B<C, D<E> >, c: (A) }type B<A,B> {}\ntype C{a:(A,(B,C<D>)),}\nenum D {}\nenum E<A> { a b(Int) c(A,) d(), e(x: Int, B, if: (C)) }"
            + b"fn f() -> A {} fn g(a: A,) -> (A, B) { }\nfn h(\na: A, b: B\n) -> A<B> {}test \"\"{}type F {}enum G { a(b \":\" A) }"),
        ("a long list", tests(["[" + "1, " * 20_000 + "]"])),
        ("many statements", tests(["a = a + 1\n" * 5_000])),
        ("many declarations", tests([""]) * 5_000),
    ]
    short = [(f"{a!r} and then {b!r}", tests([a + gap + b])) for a in ENDS for b in STARTS for gap in (" ", "\n", " // c\n")]
    return named, short


def edges(driver):
    named, short = edge_cases()
    results = Comparison(driver, COMMAND, "edges").data(named + short)
    if results[0][0] != SAMPLE_DUMP + b"\n":
        sys.exit(f"the dump of the sample changed:\n{first_difference(results[0][0], SAMPLE_DUMP + b"\n")}")
    kinds = {line.split()[1].decode() for line in SAMPLE_DUMP.splitlines()}
    if kinds != node_kinds() or kinds != kite_node_kinds():
        sys.exit(f"the sample should have every kind of line: {sorted(kinds ^ node_kinds())} {sorted(kinds ^ kite_node_kinds())}")
    for (name, _), (out, _, status) in zip(named, results):
        if status != 0:
            sys.exit(f"kite dump-ast fails on {name}: {out!r:.500}")
    parsed = sum(status == 0 for _, _, status in results[len(named):])
    return f"{len(named)} edge inputs and {len(short)} pairs of expressions, {parsed} of which parse, give the same result"


# The message of each error, for counting which ones random edits reach.
MESSAGES = {
    "a missing symbol": r"expected '[^']+' but found ", "a missing name": "expected a name", "a missing type name": "expected a type name",
    "no declaration": "expected 'type', ", "no test name": "expected the test's name", "an open block": "expected '}' but found end of file",
    "no cap": "a while loop needs", "+=": "kite has no", "a field assigned": "fields can't be", "a bad target": "only a var",
    "no field name": "expected a field", "a large number": "integer literal", "a bare type": r"'\w+' is a type", "no expression": "expected an expression",
    "no pattern": "expected a pattern",
}


def message_kind(message):
    # The last kind that matches, since two messages start like a missing symbol.
    return [kind for kind, start in MESSAGES.items() if re.match(start, message)][-1]


# Tokens that decide what the parser does next.
TELLING = [token.encode() for token in OPERATORS] + (
    b"( ) ( ) { } [ ] , : . ? ! = -> += -= *= 0 1 99999999999999999999 let var for in while max if else match return break continue"
    b" expect test fn type enum true false _ a some none T Int"
).split() + [b'"s"', b'":"', b'""']
# Statements that fail in ways that single tokens seldom lead to.
PHRASES = [phrase.split() for phrase in (b"a . b = 1", b"a [ 0 ] . b [ 1 ] = 2", b"1 = a", b"a += 1", b"while a { }", b"a . ( b )", b"a = 99999999999999999999")]
WORD = re.compile(rb"\w")


def declarations(source, path):
    """Each declaration of the file as a list of (space before, token)."""
    pieces, end = [], 0
    starts = []
    for line in reference(path, "dump-tokens")[0].splitlines()[:-1]:
        start, after = map(int, line.split(b" ")[1].split(b".."))
        token = source[start:after]
        if token in (b"type", b"enum", b"fn", b"test") and line.split(b" ")[0].endswith(b":1"):
            starts.append(len(pieces))
        pieces.append((source[end:start], token))
        end = after
    return [pieces[a:b] for a, b in zip(starts, starts[1:] + [len(pieces)])]


def joined(pieces):
    """The text of the pieces, with a space where two words would become one."""
    out = bytearray()
    for space, token in pieces:
        if not space and WORD.match(out[-1:]) and WORD.match(token):
            out += b" "
        out += space + token
    return bytes(out)


def edited(pieces, all_declarations, rng):
    """The text of the pieces after one to three random edits of tokens. It always lexes."""
    pieces = list(pieces)
    for _ in range(rng.choice((1, 1, 2, 3))):
        at = rng.randrange(len(pieces)) if pieces else 0
        size = rng.choice((1, 1, 1, 2, 3))
        kind = rng.randrange(8)
        if kind == 0:
            del pieces[at:at + size]
        elif kind == 1:
            pieces[at:at] = pieces[at:at + size]
        elif kind == 2 and pieces:
            other = min(at + rng.randint(1, 5), len(pieces) - 1)
            (a, x), (b, y) = pieces[at], pieces[other]
            pieces[at], pieces[other] = (a, y), (b, x)
        elif kind == 3 and pieces:
            pieces[at] = (pieces[at][0], rng.choice(TELLING))
        elif kind == 4:
            pieces[at:at] = [(b" ", rng.choice(TELLING))]
        elif kind == 5:
            other = rng.choice(all_declarations)
            start = rng.randrange(len(other))
            pieces[at:at + rng.choice((0, size))] = other[start:start + rng.randint(1, 12)]
        elif kind == 6:
            pieces[at:at] = [(b" ", token) for token in rng.choice(PHRASES)]
        elif pieces:
            space = pieces[at][0]
            pieces[at] = (b" " if b"\n" in space else b"\n", pieces[at][1])
    return joined(pieces)


def edits(count, seed):
    """(name, source) for each random edit."""
    rng = random.Random(seed)
    names = tracked()
    pool = [(name, d) for name in names for d in declarations(read(name), os.path.join(ROOT, name))]
    all_declarations = [d for _, d in pool]
    cases = []
    while len(cases) < count:
        name, pieces = rng.choice(pool)
        changed = edited(pieces, all_declarations, rng)
        if changed != joined(pieces):
            cases.append((f"edit {len(cases)} of seed {seed}, of {name}", changed))
    return cases


def random_edits(driver, count, seed):
    count, seed = int(count), int(seed)
    cases = edits(count, seed)
    seen = collections.Counter()
    # In parts, so that a long run doesn't hold every result at once.
    for start in range(0, count, 1000):
        for out, _, status in Comparison(driver, COMMAND).data(cases[start:start + 1000]):
            seen[message_kind(out.split(b": error: ", 1)[1].decode()) if status else "parsed"] += 1
    missing = {"parsed", *MESSAGES} - set(seen)
    if missing:
        sys.exit(f"seed {seed}: the edits never reached {sorted(missing)}")
    others = ", ".join(f"{seen[kind]} {kind}" for kind in MESSAGES)
    return f"seed {seed}: {count} random edits of tokens give the same result. {seen['parsed']} parsed, and the others failed: {others}"


def limits(driver):
    """A dump over the runtime's usual limit, and one over the driver's."""
    def source(count):
        return b'test "" { expect "' + b"\xff" * count + b'" }'

    comparison = Comparison(driver, COMMAND, "limits")
    size = len(comparison.data([("a long dump", source(800_000))])[0][0])
    path = comparison.write("over", source(900_000))
    if pins.SWIFT_REFERENCE:
        dump, _, status = reference(path, COMMAND, REFERENCE)
        if status != 0 or len(dump) <= MAX_ITEMS:
            sys.exit("Swift should print more than the driver's limit")
    problem = over_the_limit("a dump over the limit", run(driver, COMMAND, path), "this String")
    if problem:
        sys.exit(problem)
    return f"a dump of {size} bytes is the same, and one over {MAX_ITEMS} traps with a message and exits with 3"


def in_test(shape):
    return lambda n: b'test "" { ' + shape(n) + b" }"


# Input that nests `n` deep. The compiled parser calls itself for each level, and stops at 100,000
# calls. The Swift parser has no such limit, and crashes at some point past 400,000 levels.
NESTED = {
    "parentheses": in_test(lambda n: b"(" * n + b"a" + b")" * n),
    "lists": in_test(lambda n: b"[" * n + b"]" * n),
    "tuples": in_test(lambda n: b"(" * n + b"a" + b", b)" * n),
    "blocks": in_test(lambda n: b"{ " * n + b"}" * n),
    "if": in_test(lambda n: b"if a { " * n + b"}" * n),
    "else if": in_test(lambda n: b"if a { } else " * n + b"{ }"),
    "if let": in_test(lambda n: b"if let a = b { " * n + b"}" * n),
    "match": in_test(lambda n: b"match a { b -> " * n + b"c" + b" }" * n),
    "lambdas": in_test(lambda n: b"a -> " * n + b"b"),
    "arguments": in_test(lambda n: b"f(" * n + b")" * n),
    "indexes": in_test(lambda n: b"a[" * n + b"0" + b"]" * n),
    "records": in_test(lambda n: b"T { a: " * n + b"0" + b" }" * n),
    "for": in_test(lambda n: b"for a in b { " * n + b"}" * n),
    "while": in_test(lambda n: b"while a, max 1 { " * n + b"}" * n),
    "case patterns": in_test(lambda n: b"let " + b"a(" * n + b")" * n + b" = 1"),
    "tuple patterns": in_test(lambda n: b"let " + b"(" * n + b"a" + b")" * n + b" = 1"),
    "type arguments": lambda n: b"fn f(a: " + b"A<" * n + b"B" + b"> " * n + b") -> B { }",
    "tuple types": lambda n: b"fn f(a: " + b"(" * n + b"B" + b")" * n + b") -> B { }",
}
# Input that is long, which both parsers read in a loop.
CHAINS = {
    "operators": in_test(lambda n: b"a" + b" + a" * n),
    "minus signs": in_test(lambda n: b"-" * n + b"a"),
    "not": in_test(lambda n: b"!" * n + b"a"),
    "fields": in_test(lambda n: b"a" + b".b" * n),
    "calls": in_test(lambda n: b"a" + b"()" * n),
    "index after index": in_test(lambda n: b"a" + b"[0]" * n),
    "question marks": in_test(lambda n: b"a" + b"?" * n),
    "assignment": in_test(lambda n: b"a" + b"[0]" * n + b" = 1"),
}


def nesting(driver):
    comparison = Comparison(driver, COMMAND, "nesting")
    # A tuple type's source is copied once for each type around it, so those stay shallower.
    shallow = {name: 2_000 if name == "tuple types" else 10_000 for name in NESTED}
    deep = {name: 55_000 if name == "tuple types" else 110_000 for name in NESTED}
    same = [(name, make(shallow[name])) for name, make in NESTED.items()]
    same += [(name, make(100_000)) for name, make in CHAINS.items()]
    for (name, _), (out, _, status) in zip(same, comparison.data(same)):
        if status != 0:
            sys.exit(f"kite dump-ast fails on nested or long {name}: {out!r:.500}")
    trapped = rb"\S+\.kite:\d+:\d+: recursion is deeper than 100000 calls\n"

    def one(name):
        path = comparison.write(name, NESTED[name](deep[name]))
        if pins.SWIFT_REFERENCE and reference(path, COMMAND, REFERENCE)[2] != 0:
            return f"Swift should parse {deep[name]} nested {name}"
        out, err, status = run(driver, COMMAND, path)
        if out or status != 3 or not re.fullmatch(trapped, err):
            return f"{deep[name]} nested {name} should trap, but exited with {status}\n{out[:300]!r}\n{err[:2000]!r}"
        return None

    with ThreadPoolExecutor(os.cpu_count()) as pool:
        for problem in pool.map(one, NESTED):
            if problem:
                sys.exit(problem)
    return (
        f"{len(NESTED)} constructs nested 10000 deep (tuple types 2000) and {len(CHAINS)} chains of 100000 give the same dump. "
        "Nested 110000 deep (tuple types 55000), Swift parses them and the compiled parser traps with a message and exits with 3"
    )


# For compiler/interpreter.kite, which is too long to parse under the default budgets.
LARGE_BUDGET = ("--max-steps", "100000000")


def interpreter(lexer, parser, wanted):
    """The text of each file, of the joined parts and of each error case that is valid UTF-8, under
    the default budgets. The joined parts take about 6,000,000 of the 10,000,000 steps. Only
    interpreter.kite gets more."""
    names = tracked()
    expect_count(names, wanted)
    largest = "compiler/interpreter.kite"
    sources = [read(name) for name in names if name != largest] + [read(lexer) + read(parser), SAMPLE.replace(b"\xe2\x82", b"")]
    sources += [source for _, source, _, _ in error_cases() if is_utf8(source)]
    in_interpreter([lexer, parser], COMMAND, sources)
    in_interpreter([lexer, parser], COMMAND, [read(largest)], LARGE_BUDGET)
    errors = len(sources) - len(names) - 1
    return (
        f"in the interpreter, {len(names)} files, the joined compiler, the sample and {errors} errors give the same result "
        f"under its default budgets, and interpreter.kite with {' '.join(LARGE_BUDGET)}")


GROUPS = {
    "files": files, "errors": errors, "edges": edges, "nesting": nesting, "limits": limits, "random": random_edits,
    "interpreter": interpreter,
}


def main():
    if len(sys.argv) < 3 or sys.argv[2] not in GROUPS:
        sys.exit(__doc__)
    line = GROUPS[sys.argv[2]](os.path.abspath(sys.argv[1]), *sys.argv[3:])
    print(line + pins.finish())


if __name__ == "__main__":
    main()
