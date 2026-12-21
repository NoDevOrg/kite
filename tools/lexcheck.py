"""Compares `<driver> dump-tokens` with its pins in fixtures/pins, and with the same command of KITE_REFERENCE when
it names another build: stdout, stderr and exit status. The driver is compiler/main.c with the compiled parts of
the compiler. See tools/pins.py.

usage: python3 tools/lexcheck.py <driver> files <count>
       python3 tools/lexcheck.py <driver> errors|edges|limits
       python3 tools/lexcheck.py <driver> random <count> <seed>
       python3 tools/lexcheck.py <lexer.kite> interpreter <count>

`files` reads every .kite file that git tracks, and <count> is how many there should be. `random`
edits bytes of those files. The same count and seed give the same edits of the same files.
`interpreter` takes the Kite source instead, and runs it with `kite test`.
"""

import itertools
import json
import os
import random
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import pins
from pins import KITE, REFERENCE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LETTERS = b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ_"
DIGITS = b"0123456789"
SYMBOLS = b"{}()[],:.+-*/%<>!=?"
# The limit that compiler/main.c sets.
MAX_ITEMS = 20_000_000
# Both sides of every boundary in UTF-8.
BOUNDARIES = [65, 127, 128, 143, 144, 159, 160, 191, 193, 194, 223, 224, 225, 237, 239, 240, 241, 244, 245]


def tracked():
    """Every .kite file that git tracks. In a container the checkout can belong to another user,
    which git refuses to read unless it's told that the directory is safe."""
    command = ["git", "-c", f"safe.directory={ROOT}", "ls-files", "-z", "--", "*.kite"]
    names = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, check=True).stdout
    return [name for name in names.decode().split("\0") if name]


def expect_count(names, wanted):
    if len(names) != int(wanted):
        sys.exit(f"git tracks {len(names)} .kite files, not {wanted}. If that's right, change the count in bootstrap-check.sh")


def read(name):
    with open(os.path.join(ROOT, name), "rb") as file:
        return file.read()


def run(*command):
    done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return done.stdout, done.stderr, done.returncode


def reference(path, command="dump-tokens", program=None):
    """What a kite prints for a file, which has to exit with 0 or 1 and print nothing on stderr. The kite is KITE,
    which is the reference or the driver."""
    out, err, status = run(program or KITE, command, path)
    if err or status not in (0, 1):
        sys.exit(f"kite {command} {path} exited with {status}\n{err.decode(errors='replace')[:2000]}")
    return out, err, status


def check_exit(result, command, path):
    """The result, if it exits with 0 or 1 and prints nothing on stderr."""
    out, err, status = result
    if err or status not in (0, 1):
        sys.exit(f"kite {command} {path} exited with {status}\n{err.decode(errors='replace')[:2000]}")
    return result


def first_difference(a, b):
    for x, y in itertools.zip_longest(a.split(b"\n"), b.split(b"\n")):
        if x != y:
            return f"  reference: {x!r:.300}\n  driver:    {y!r:.300}"
    return "  the output is the same"


class Comparison:
    """Runs a command of the driver on many inputs side by side, and compares each result with the reference's,
    when there is a reference, and with its pin. `group` names the pins, and None means none. `pinned` says
    which inputs, by their names, have a pin."""

    def __init__(self, driver, command="dump-tokens", group=None, pinned=lambda name: not pins.is_compiler(name)):
        self.driver = driver
        self.command = command
        self.scratch = tempfile.TemporaryDirectory()
        self.pins = pins.of(group) if group else None
        self.pinned = pinned

    def write(self, i, data):
        path = os.path.join(self.scratch.name, f"{i}.kite")
        with open(path, "wb") as file:
            file.write(data)
        return path

    def one(self, path):
        """The reference's result and the driver's. Without a reference both are the driver's, which then has to
        exit as the reference would."""
        kite = run(self.driver, self.command, path)
        return reference(path, self.command, REFERENCE) if REFERENCE else check_exit(kite, self.command, path), kite

    def paths(self, named):
        """Compares both on (name, path) pairs. Returns the reference results."""
        with ThreadPoolExecutor(os.cpu_count()) as pool:
            results = list(pool.map(self.one, [path for _, path in named]))
        if self.pins:
            for (name, path), (base, _) in zip(named, results):
                self.pins.check(name, [self.command, path], base, pinned=self.pinned(name))
        different = 0
        for (name, path), (base, kite) in zip(named, results):
            if base == kite:
                continue
            different += 1
            if different <= 5:
                kept = os.path.join(tempfile.gettempdir(), f"{self.command}-{different}.kite")
                if os.path.isfile(path):
                    with open(path, "rb") as source, open(kept, "wb") as copy:
                        copy.write(source.read())
                print(f"{name} differs (its input is in {kept})\n{first_difference(base[0], kite[0])}")
                print(f"  exit status: {base[2]} and {kite[2]}\n{kite[1].decode(errors='replace')[:3000]}")
        if different:
            sys.exit(f"{different} of {len(named)} inputs differ")
        return [base for base, _ in results]

    def data(self, named):
        """The same for (name, bytes) pairs."""
        return self.paths([(name, self.write(i, data)) for i, (name, data) in enumerate(named)])


def files(driver, wanted):
    names = tracked()
    expect_count(names, wanted)
    tokens = 0
    for name, (out, _, status) in zip(names, Comparison(driver, group="files").paths([(n, os.path.join(ROOT, n)) for n in names])):
        kinds = [line.split(b" ")[2] for line in out.splitlines()]
        if status != 0 or kinds.count(b"eof") != 1 or kinds[-1] != b"eof":
            sys.exit(f"kite dump-tokens {name} should end in one eof token and exit with 0")
        tokens += len(kinds)
    return f"{len(names)} files with {tokens} tokens give the same dump"


def error_cases():
    """(source, place, message) for every way to reach each error. The messages are written out
    here, so that two lexers that are wrong in the same way don't pass."""
    unterminated = b"unterminated string"
    cases = [
        (b'"', "1:1", unterminated),
        (b'"ab', "1:1", unterminated),
        (b'x\n  "ab\n"', "2:3", unterminated),
        (b'"a\\"', "1:1", unterminated),
        (b'"a\\\\\n', "1:1", unterminated),
        ('"é'.encode(), "1:1", unterminated),
        (b'"\\', "1:2", b"unknown escape \\\0"),
        (b'a\n "\xc3\xa9b\\n\\q"', "2:8", b"unknown escape \\q"),
        ("a\n\té".encode(), "2:2", "unexpected character 'Ã'".encode()),
        (b"a & b", "1:3", b"unexpected character '&'"),
        (b"a &&& b", "1:5", b"unexpected character '&'"),
        (b"\xef\xbb\xbffn", "1:1", "unexpected character 'ï'".encode()),
    ]
    for byte in range(256):
        shown, one = chr(byte).encode(), bytes([byte])
        if one not in b'nt"\\':
            cases.append((b'f("' + b"\\" + one + b'")', "1:4", b"unknown escape \\" + shown))
        if one not in LETTERS + DIGITS + SYMBOLS + b'" \t\r\n':
            cases.append((b"a " + one, "1:3", b"unexpected character '" + shown + b"'"))
    return cases


def errors(driver):
    cases = error_cases()
    comparison = Comparison(driver, group="errors")
    results = comparison.data([(repr(source), source) for source, _, _ in cases])
    for i, ((source, place, message), (out, _, status)) in enumerate(zip(cases, results)):
        path = os.path.join(comparison.scratch.name, f"{i}.kite")
        wanted = f"{path}:{place}: error: ".encode() + message + b"\n"
        if out != wanted or status != 1:
            sys.exit(f"{source!r} should print {wanted!r} and exit with 1, but printed {out!r} and exited with {status}")
    return f"{len(cases)} sources that don't lex give the same error"


SAMPLE = b'fn f(a1: Int) -> Int { "\\n\\\\ \xc3\xa9" } // x\r\n_ 007'
SAMPLE_DUMP = rb"""1:1 0..2 ident fn
1:4 3..4 ident f
1:5 4..5 symbol (
1:6 5..7 ident a1
1:8 7..8 symbol :
1:10 9..12 type Int
1:13 12..13 symbol )
1:15 14..16 symbol ->
1:18 17..20 type Int
1:22 21..22 symbol {
1:24 23..32 string \x0a\x5c \xc3\xa9
1:34 33..34 symbol }
2:1 41..42 ident _
2:3 43..46 int 007
2:6 46..46 eof end of file
"""


def edge_cases():
    in_strings = b"".join(b'"a' + bytes([b]) + b'b"\n' for b in range(256) if b not in b'"\\\n')
    triples = b"".join(b'"' + bytes(t) + b'"\n' for t in itertools.product(BOUNDARIES, repeat=3))
    continued = [65, 128, 143, 144, 159, 160, 191]
    fours = b"".join(b'"' + bytes(t) + b'"\n' for t in itertools.product([240, 241, 243, 244], *[continued] * 3))
    cases = [
        ("the sample", SAMPLE),
        ("an empty file", b""),
        ("only a newline", b"\n"),
        ("no newline at the end", b"fn f"),
        ("a comment at the end", b"a //"),
        ("a slash at the end", b"a /"),
        ("carriage returns", b'a\r\nb\rc "x\ry" //\r\n d\r'),
        ("tabs", b'\ta\t"\t"\tb\n\tc'),
        ("NULs", b'"a\0b" // \0\nc'),
        ("text that isn't ASCII", 'a "é€😀" // ñ 😀\n"e\u0301"b'.encode()),
        ("every byte in a string", in_strings),
        ("every byte in a comment", b"".join(b"//" + bytes([b]) + b"\na" for b in range(256))),
        ("every pair of symbols", b"".join(b"%c%c\n" % p for p in itertools.product(SYMBOLS, repeat=2)) + b"&&||&&&&"),
        ("escapes between broken characters", b'"\xe2\x82\\n\xac\\t\xf0\x9f\\\\\x98\x80\\"\xc3"'),
        ("three bytes from each class", triples),
        ("four bytes from each class", fours),
        ("a long name", b"a" * 900_000),
        ("a long number", b"7" * 300_000),
        ("a long string", b'"' + b"s" * 900_000 + b'"'),
        ("a long run of escapes", b'"' + b"\\n" * 200_000 + b'"'),
        ("a long comment", b"//" + b"c" * 900_000),
        ("many lines", b"\n" * 900_000),
        ("deep brackets", b"([{" * 4_000 + b"}])" * 4_000),
        ("a file of 1,200,000 bytes", b"a" + b" " * 1_200_000),
        ("a dump of 2,900,000 bytes", b"(" * 90_000),
    ]
    for byte in range(256):
        for before in (b"", b"-", b"a", b"1"):
            source = before + bytes([byte])
            cases.append((repr(source), source))
    return cases


def edges(driver):
    comparison = Comparison(driver, group="edges")
    cases = edge_cases()
    results = comparison.data(cases)
    if results[0][0] != SAMPLE_DUMP:
        sys.exit(f"the dump of the sample changed:\n{first_difference(results[0][0], SAMPLE_DUMP)}")
    named = sum(not name.startswith("b'") and not name.startswith('b"') for name, _ in cases)
    for (name, _), (_, _, status) in zip(cases[:named], results):
        if status != 0:
            sys.exit(f"kite dump-tokens fails on {name}")
    missing = comparison.paths([("a file that isn't there", "/nowhere/a.kite"), ("a directory", ROOT)])
    if missing[0][0] != b"/nowhere/a.kite:1:1: error: can't read /nowhere/a.kite\n" or missing[1][2] != 1:
        sys.exit("kite dump-tokens should say that it can't read a missing file or a directory")
    return f"{named} edge inputs, {len(cases) - named} short ones and 2 unreadable paths give the same result"


def limits(driver):
    """Values around the driver's limit. The driver traps on those over it."""
    at_limit = ("a source at the limit", b"a" + b" " * (MAX_ITEMS - 1))
    Comparison(driver, group="limits").data([at_limit])
    over = [
        ("a source over the limit", b" " * (MAX_ITEMS + 1), "this list", MAX_ITEMS + 1),
        ("a string that repairs grow over the limit", b'"' + b"\xff" * (MAX_ITEMS // 3 + 1) + b'"', "this String", MAX_ITEMS + 1),
        ("a dump over the limit", b"(" * 700_000, "this String", None),
    ]
    comparison = Comparison(driver)

    def one(i):
        name, source, what, size = over[i]
        path = comparison.write(i, source)
        return over_the_limit(name, run(driver, "dump-tokens", path), what, size)

    with ThreadPoolExecutor(len(over)) as pool:
        for problem in pool.map(one, range(len(over))):
            if problem:
                sys.exit(problem)
    return f"a source of {MAX_ITEMS} bytes gives the same dump, and {len(over)} inputs over that limit trap with a message and exit with 3"


def over_the_limit(name, result, what, size=None):
    """What is wrong with the trap that `name` should end in, or None."""
    out, err, status = result
    wanted = rf"\S+\.kite:\d+:\d+: {what} would hold {size or '[0-9]+'} items; a value can hold at most {MAX_ITEMS} \(--max-items\)\n"
    if out or status != 3 or not re.fullmatch(wanted, err.decode(errors="replace")):
        return f"{name} should trap with {wanted!r}, but exited with {status}\n{out[:300]!r}\n{err[:2000]!r}"
    return None


# Bytes that start, end or break tokens, or characters in UTF-8.
TELLING = list(b'"\\\n\r\t /-=<>!&|+*_aZ09(){}[]\0;') + [0x80, 0xA9, 0xC3, 0xE2, 0xF0, 0xFF]


def edited(source, rng):
    """`source` after one to four random edits."""
    data = bytearray(source)
    for _ in range(rng.randint(1, 4)):
        at = rng.randrange(len(data) + 1)
        if rng.random() < 0.3:
            # Just after the next quote, which is often inside a string.
            at = data.find(b'"', at) + 1
        byte = rng.choice(TELLING) if rng.random() < 0.7 else rng.randrange(256)
        kind = rng.randrange(6)
        if kind == 0:
            data[at:at + 1] = bytes([byte])
        elif kind == 1:
            data[at:at] = bytes([byte])
        elif kind == 2:
            del data[at:at + rng.randint(1, 8)]
        elif kind == 3:
            start = rng.randrange(len(data) + 1)
            data[at:at] = data[start:start + rng.randint(1, 40)]
        elif kind == 4:
            data[at:at] = b"\\" + bytes([byte])
        else:
            # A run of one byte, so that some tokens and broken characters get long.
            data[at:at] = bytes([byte]) * rng.randint(2, 6)
    return bytes(data)


def random_edits(driver, count, seed):
    count, rng = int(count), random.Random(int(seed))
    sources = [(name, read(name)) for name in tracked()]
    cases = []
    while len(cases) < count:
        name, source = rng.choice(sources)
        changed = edited(source, rng)
        if changed != source:
            cases.append((f"edit {len(cases)} of seed {seed}, of {name}", changed))
    seen = {"lexed": 0, "unterminated string": 0, "unknown escape": 0, "unexpected character": 0}
    repaired = 0
    # In parts, so that a long run doesn't hold every result at once.
    for start in range(0, count, 1000):
        for out, _, status in Comparison(driver).data(cases[start:start + 1000]):
            message = out.split(b": error: ", 1)[1].decode(errors="replace") if status else "lexed"
            seen[next(kind for kind in seen if message.startswith(kind))] += 1
            repaired += status == 0 and rb"\xef\xbf\xbd" in out
    if not all(seen.values()):
        sys.exit(f"seed {seed}: the edits never reached one of the outcomes: {seen}")
    return (
        f"seed {seed}: {count} random edits {pins.UNPINNED}. {seen['lexed']} lexed, {repaired} of them with a repaired "
        f"character, and the others failed: " + ", ".join(f"{n} {kind}" for kind, n in seen.items() if kind != "lexed")
    )


def literal(data):
    """`data`, which is valid UTF-8, as a Kite String."""
    for raw, escape in ((b"\\", b"\\\\"), (b'"', b'\\"'), (b"\n", b"\\n"), (b"\t", b"\\t")):
        data = data.replace(raw, escape)
    return b'"' + data + b'"'


def is_utf8(data):
    try:
        data.decode()
        return True
    except UnicodeDecodeError:
        return False


def in_interpreter(parts, command, sources, budgets=()):
    """Runs the command's Kite function on each of `sources`, which are valid UTF-8, and requires the
    bytes that the command prints."""
    cases = []
    with tempfile.TemporaryDirectory() as scratch:
        path = os.path.join(scratch, "case.kite")
        for data in sources:
            with open(path, "wb") as file:
                file.write(data)
            out, _, status = reference(path, command)
            cases.append((command.replace("-", "_"), [path.encode(), data], status, out))
    calls_in_interpreter(parts, cases, budgets)


def calls_in_interpreter(parts, cases, budgets=()):
    """Runs (function, arguments, status, result) cases with `kite test`, which gets `budgets` as flags.
    `parts` are the files of the compiler, whose own tests are left out."""
    program = b""
    for part in parts:
        with open(part, "rb") as file:
            program += file.read().split(b'\ntest "')[0] + b"\n"
    for i, (function, arguments, status, out) in enumerate(cases):
        call = function.encode() + b"(" + b", ".join(map(literal, arguments)) + b")"
        program += b'\ntest "%d" { expect %s == %s(%s) }' % (i, call, b"err" if status else b"ok", literal(out))
    with tempfile.TemporaryDirectory() as scratch:
        path = os.path.join(scratch, "all.kite")
        with open(path, "wb") as file:
            file.write(program + b"\n")
        out, err, status = run(KITE, "test", path, "--json", *budgets)
    try:
        report = json.loads(out)
    except ValueError:
        sys.exit(f"kite test didn't print a report\n{out[:2000]!r}\n{err[:2000]!r}")
    for failure in report["failures"][:3]:
        print(f"case {failure['test']}: {failure['message'][:1000]}")
    if status != 0 or report["failed"] or report["passed"] != len(cases) or report["snapshots_written"]:
        sys.exit(f"{report['failed']} of {len(cases)} sources differ in the interpreter")


# For compiler/interpreter.kite, which is too long to lex under the default budgets. More memory also makes it faster, because
# `slice` counts the whole list as built, and the interpreter then counts what a test holds.
LARGE_BUDGET = ("--max-steps", "100000000", "--max-memory", "2000", "--max-items", "20000000")


def interpreter(source, wanted):
    """The text of each file and of each error case that is valid UTF-8, under the default budgets. Only
    interpreter.kite gets more."""
    names = tracked()
    expect_count(names, wanted)
    largest = "compiler/interpreter.kite"
    sources = [read(name) for name in names if name != largest] + [case[0] for case in error_cases() if is_utf8(case[0])]
    in_interpreter([source], "dump-tokens", sources)
    in_interpreter([source], "dump-tokens", [read(largest)], LARGE_BUDGET)
    return (
        f"in the interpreter, {len(names)} files and {len(sources) - len(names) + 1} errors give the same result under its "
        f"default budgets, and interpreter.kite with {' '.join(LARGE_BUDGET)}")


GROUPS = {
    "files": files, "errors": errors, "edges": edges, "limits": limits, "random": random_edits,
    "interpreter": interpreter,
}


def main():
    if len(sys.argv) < 3 or sys.argv[2] not in GROUPS:
        sys.exit(__doc__)
    line = GROUPS[sys.argv[2]](os.path.abspath(sys.argv[1]), *sys.argv[3:])
    print(line + pins.finish())


if __name__ == "__main__":
    main()
