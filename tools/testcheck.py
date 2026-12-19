"""Compares `<driver> test` with the Swift `kite test`: stdout, stderr and exit status. The driver is
compiler/main.c with the compiled parts of the compiler. Only the time is left out.

usage: python3 tools/testcheck.py <driver> files <count> <joined compiler> <refused files> <their other tests> <share> <shares>
       python3 tools/testcheck.py <driver> errors|coverage|steps|limits|memory|refusals|growth|fixtures
       python3 tools/testcheck.py <driver> random <programs> <functions> <first seed>
       python3 tools/testcheck.py <driver> interpreter <part of the compiler>...

`files` runs every .kite file that git tracks, with one share of the sets of flags. `errors`, `steps`, `limits` and `memory` run the
sources in testcases.py. `fixtures` is a short run for the sanitizers. `random` writes programs with randomcheck.py
and also compares the report of the compiled program. `interpreter` runs the interpreter in Kite inside the Swift
one.
"""

import json
import os
import random
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from lexcheck import KITE, ROOT, calls_in_interpreter, expect_count, first_difference, read, run, tracked
from randomcheck import Generator
from testcases import APPS, ERRORS, GROWTH, HEAVY, ITEMS, LIGHT, MEMORY, RECURSION, SETTLED, STEPS, UNREACHABLE

TEXT_TIME = re.compile(rb" in \d+\.\d\d ms\n\Z")
JSON_TIME = re.compile(rb'^  "milliseconds" : [0-9.e+-]+,$', re.M)
NEEDS_SWIFT = "needs the kite that is built with Swift for now, see README.md\n"
USES_APP = "kite: {} uses an app core, and testing that " + NEEDS_SWIFT
FLAGS = [
    (), ("--json",), ("--quiet",), ("--max-failures", "0"), ("--max-failures", "3", "--json"), ("--max-failures", "2", "--quiet"),
    ("--max-steps", "60"), ("--max-steps", "1000", "--json"), ("--max-items", "5"), ("--max-items", "40", "--json"),
    ("--max-memory", "1000"),
]


def untimed(out, name):
    """The report without its time, which has to be there once if there is a report."""
    for pattern in (JSON_TIME, TEXT_TIME):
        out, count = pattern.subn(b" in TIME", out)
        if count > 1:
            sys.exit(f"{name}: the report has {count} times")
        if count:
            break
    return out


def side_by_side(function, jobs):
    with ThreadPoolExecutor(os.cpu_count()) as pool:
        return list(pool.map(function, jobs))


class Tests:
    """Runs `kite test` from both builds side by side."""

    def __init__(self, driver):
        self.driver = driver
        self.scratch = tempfile.TemporaryDirectory()
        self.written = 0

    def write(self, source):
        self.written += 1
        path = os.path.join(self.scratch.name, f"{self.written}.kite")
        with open(path, "wb") as file:
            file.write(source if isinstance(source, bytes) else source.encode())
        return path

    def alone(self, source, *flags):
        """What the driver prints for a source, without the Swift build."""
        return run(self.driver, "test", self.write(source), *flags)

    def one(self, job):
        name, path, flags = job
        results = []
        for program in (KITE, self.driver):
            out, err, status = run(program, "test", path, *flags)
            results.append((untimed(out, name), err, status))
        return results

    def paths(self, jobs):
        """Compares both on (name, path, flags). Returns what Swift printed and its status."""
        results = side_by_side(self.one, jobs)
        different = 0
        for (name, path, flags), (swift, kite) in zip(jobs, results):
            if swift[1] or swift[2] not in (0, 1):
                sys.exit(f"kite test {name} exited with {swift[2]}\n{swift[1].decode(errors='replace')[:2000]}")
            if swift == kite:
                continue
            different += 1
            if different <= 5:
                kept = os.path.join(tempfile.gettempdir(), f"test-{os.getpid()}-{different}.kite")
                if os.path.isfile(path):
                    with open(path, "rb") as source, open(kept, "wb") as copy:
                        copy.write(source.read())
                print(f"{name} {' '.join(flags)} differs (its input is in {kept})\n{first_difference(swift[0], kite[0])}")
                print(f"  exit status: {swift[2]} and {kite[2]}\n{kite[1].decode(errors='replace')[:3000]}")
        if different:
            sys.exit(f"{different} of {len(jobs)} runs differ")
        return [(swift[0].decode(errors="replace"), swift[2]) for swift, _ in results]

    def sources(self, jobs):
        """The same for (name, source, flags)."""
        return self.paths([(name, self.write(source), flags) for name, source, flags in jobs])


def failures(out):
    """The failures in a text report, each as its place and message."""
    found = []
    for line in out.splitlines():
        if match := re.fullmatch(r"FAIL  .*  \(.*:(\d+:\d+)\)", line):
            found.append(match[1] + " ")
        elif line.startswith("      ") and found:
            found[-1] += line[6:] + "\n"
    return [text.rstrip("\n") for text in found]


def without_apps(source):
    """The source without the declarations that use app cores, and then without those that don't check alone. The
    lines that go are left empty, so that every place stays."""
    lines = source.decode().split("\n")
    starts = [i for i, line in enumerate(lines) if re.match(r"(test|fn|type|enum) ", line)] + [len(lines)]
    blocks = list(zip(starts, starts[1:]))

    def drop(wanted):
        for first, end in blocks:
            if wanted(first, end):
                lines[first:end] = [""] * (end - first)

    drop(lambda first, end: re.search(r"\b(start|http)\b", "\n".join(lines[first:end])))
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "a.kite")
        while True:
            with open(path, "w") as file:
                file.write("\n".join(lines))
            wrong = [d["line"] - 1 for d in json.loads(run(KITE, "check", path, "--json")[0])]
            if not wrong:
                return "\n".join(lines)
            drop(lambda first, end: any(first <= line < end for line in wrong))


def count_tests(source):
    return len(re.findall(r"^test ", source, re.M))


def files(driver, wanted, joined, apps, others, share, shares):
    """Compares every file, with one share of the sets of flags. The shares have all of them between them."""
    flag_sets = FLAGS[int(share) - 1::int(shares)]
    tests = Tests(driver)
    names = tracked()
    expect_count(names, wanted)
    jobs, refused, rest = [], 0, 0
    for name in names:
        path = os.path.join(ROOT, name)
        # It refuses a file before it runs a test, so one step is enough to see that.
        out, err, status = run(driver, "test", path, "--max-steps", "1")
        if status == 2:
            # Swift runs these. That the source names `start` or `http` is checked here, and not by the driver alone.
            source = read(name)
            if out or err.decode() != USES_APP.format(path) or not re.search(rb"\b(start|http)\b", source):
                sys.exit(f"{name} is refused, with {out!r} and {err!r}")
            refused += 1
            part = without_apps(source)
            if count_tests(part):
                rest += count_tests(part)
                path = tests.write(part)
                jobs += [(f"{name} without its app cores", path, flags) for flags in flag_sets]
        else:
            jobs += [(name, path, flags) for flags in flag_sets]
    if (refused, rest) != (int(apps), int(others)):
        sys.exit(f"{refused} files are refused and have {rest} tests without an app core, not {apps} and {others}. Change the numbers in bootstrap-check.sh if that's right")
    jobs += [("the joined compiler", os.path.abspath(joined), flags) for flags in flag_sets]
    tests.paths(jobs)
    return (
        f"{len(names) - refused} files and the joined compiler, and the {rest} tests without an app core of the {refused} others, "
        f"give the same reports with {len(flag_sets)} of the {len(FLAGS)} sets of flags, share {share} of {shares}. The {refused} are refused whole")


def messages():
    """The patterns of the messages in Interpreter.swift, each with its text in the source."""
    with open(f"{ROOT}/Sources/kite/Interpreter.swift") as file:
        source = file.read()
    found = [text for text in re.findall(r'(?:message: |fail\(i, )"((?:[^"\\]|\\.)*)"', source)]
    if len(found) < 80:
        sys.exit(f"found only {len(found)} messages in Interpreter.swift")
    patterns = {}
    for text in found:
        # An interpolation may have parentheses of its own, one level deep. One with a string in it ends the text.
        parts = re.split(r"\\\((?:(?:[^()]|\([^()]*\))*\)|.*$)", text)
        plain = [re.escape(part.replace('\\"', '"').replace("\\n", "\n")) for part in parts]
        patterns[text] = re.compile(r"\d+:\d+ " + ".*".join(plain), re.S)
    return patterns


def errors(driver):
    results = Tests(driver).sources([(source, source, ()) for source, _ in ERRORS])
    for (source, wanted), (out, _) in zip(ERRORS, results):
        if failures(out) != wanted:
            sys.exit(f"{source}\nfails with {failures(out)}\nand should with {wanted}")
    return f"{len(ERRORS)} programs fail with {sum(len(wanted) for _, wanted in ERRORS)} pinned messages at their places"


def coverage(driver):
    """Every message in Interpreter.swift is in a pinned case, or is named as one that nothing here gets to."""
    pinned = [message for _, wanted in ERRORS for message in wanted]
    pinned += [f"{place} would hold 2 items; a value can hold at most 1 (--max-items)" for _, _, place in ITEMS]
    pinned += [f"{place} recursion is deeper than 100000 calls" for _, place in RECURSION]
    pinned += ['1:1 test "a" ran out of steps: it took more than 1 (--max-steps)', '1:1 test "a" needed more than 1 MB of memory (--max-memory)']
    missing, named = [], set()
    for text, pattern in messages().items():
        known = [start for start in UNREACHABLE + APPS if text.startswith(start)]
        named.update(known)
        if known:
            continue
        if not any(pattern.match(message) for message in pinned):
            missing.append(text)
    if missing or len(named) != len(UNREACHABLE + APPS):
        sys.exit(f"no case in testcases.py has {missing}\nand Interpreter.swift doesn't have {set(UNREACHABLE + APPS) - named}")
    return (
        f"{len(messages())} messages in Interpreter.swift are in a pinned case, except {len(UNREACHABLE)} that the checker "
        f"reports first and {len(APPS)} of app cores")


def steps(driver):
    jobs = []
    for source, count in STEPS:
        for limit in {count, max(count - 1, 0), count + 1}:
            jobs.append((source, source, ("--max-steps", str(limit))))
    counts = dict(STEPS)
    for (source, _, flags), (out, status) in zip(jobs, Tests(driver).sources(jobs)):
        fits = int(flags[1]) >= counts[source]
        message = f'test "a" ran out of steps: it took more than {flags[1]} (--max-steps)'
        if fits != (status == 0) or (not fits and message not in out):
            sys.exit(f"{source}\nshould {'pass' if fits else 'run out of steps'} with --max-steps {flags[1]}, but:\n{out}")
    return f"{len(STEPS)} programs pass with their pinned number of steps and fail with one less"


def limits(driver):
    tests = Tests(driver)
    jobs = [(source, source, ("--max-items", str(count - less))) for source, count, _ in ITEMS for less in (0, 1)]
    # What the two builds say about the default limit, and with the largest numbers that a flag can have.
    most = str(2**63 - 1)
    wide = f'test "a" {{ expect range(0, {most}).count == 0 }}\ntest "b" {{ range(-5, {most}) }}\ntest "c" {{ expect 1 == 1 }}\n'
    extremes = [
        ("--max-steps", most), ("--max-steps", "0"), ("--max-memory", most), ("--max-memory", "0"), ("--max-failures", most),
        ("--max-items", "1000000000000"), ("--max-items", "0")]
    results = tests.sources(jobs + [(wide, wide, flags) for flags in extremes])
    for (source, _, flags), (out, status) in zip(jobs, results):
        count, place = next((count, place) for text, count, place in ITEMS if text == source)
        wanted = []
        if int(flags[1]) < count:
            wanted = [f"{place} would hold {count} items; a value can hold at most {count - 1} (--max-items)"]
        if failures(out) != wanted or status != len(wanted):
            sys.exit(f"{source}\nfails with {failures(out)} under {flags} and should with {wanted}")
    # 2^63 - 1 items fit that limit, so it's the memory that ends the test. Swift's interpreter crashes here.
    out, err, status = tests.alone(wide, "--max-items", most)
    if err or status != 1 or out.count(b'needed more than 256 MB of memory (--max-memory)') != 2:
        sys.exit(f"--max-items {most} exits with {status}\n{out.decode()}{err.decode()}")
    # A range that fits its limits and not the runtime of the interpreter, which holds 1,000,000,000 items.
    out, err, status = tests.alone('test "a" { range(0, 1000000001) }\n', "--max-items", "1000000001", "--max-memory", "100000")
    if err or status != 1 or failures(out.decode()) != ['1:17 test "a" needed more than 100000 MB of memory (--max-memory)']:
        sys.exit(f"a range past 1,000,000,000 items exits with {status}\n{out.decode()}{err.decode()}")
    jobs = []
    for source, _ in RECURSION:
        for calls in (99999, 100000, 100001):
            jobs.append((source, f'{source}\ntest "a" {{ f({calls}) }}\ntest "b" {{ f(99999) }}\n', ()))
    jobs += [(name, f'{source}\ntest "a" {{ [{calls}].{method}(n -> f(n)) }}\ntest "b" {{ f(99999) }}\n', ())
             for source, _ in RECURSION[:1] for name, method in (("map", "map"), ("sort_by", "sort_by")) for calls in (99998, 99999)]
    results = tests.sources(jobs)
    for i, ((name, source, _), (out, _)) in enumerate(zip(jobs, results)):
        place = dict(RECURSION).get(name, RECURSION[0][1])
        over = i % 3 > 0 if i < 3 * len(RECURSION) else i % 2 == (3 * len(RECURSION) + 1) % 2
        if failures(out) != ([f"{place} recursion is deeper than 100000 calls"] if over else []):
            sys.exit(f"{source}\nfails with {failures(out)}")
    return (
        f"{len(ITEMS)} programs pass at their limit of items and fail one item past it, {len(extremes)} flags with the largest or "
        f"smallest number agree, and {len(jobs)} recursions pass with 99,999 calls inside each other and fail with 100,000, at the "
        "same place and without an effect on the next test")


TYPES = "type P { x: Int, y: Int }\ntype T { v: Int, kids: List<T> }\n"


def memory(driver):
    tests = Tests(driver)
    flags = ("--max-memory", "32", "--max-steps", "100000000")
    jobs = []
    for name, body in {**HEAVY, **LIGHT}.items():
        jobs.append((name, tests.write(f'{TYPES}test "{name}" {{\n  {body}\n}}\ntest "next" {{ expect 1 + 1 == 2 }}\n'), flags))
    for (name, _, _), results in zip(jobs, side_by_side(tests.one, jobs)):
        for build, (out, err, status) in zip(("Swift", "Kite"), results):
            found = [message.split(" ", 1)[1] for message in failures(out.decode())]
            wanted = [f'test "{name}" needed more than 32 MB of memory (--max-memory)'] if name in HEAVY else []
            if err or status != len(wanted) or found != wanted or b"ok    next\n" not in out:
                sys.exit(f"{name} in {build}: {found} and status {status}, not {wanted}\n{err.decode()[:2000]}")

    tests.sources([(source, source, flags) for source, flags in SETTLED])

    def fits(job):
        body, count = job
        source = f'test "a" {{\n  {body.replace("N", str(count))}\n}}\n'
        out, err, status = tests.alone(source, "--max-memory", "1", "--max-steps", "100000000")
        if err or status not in (0, 1) or (status and b'test "a" needed more than 1 MB of memory (--max-memory)\n' not in out):
            sys.exit(f"{source}\nexits with {status}\n{out.decode()}{err.decode()}")
        return status == 0

    for body, most in MEMORY:
        if [fits((body, most)), fits((body, most + 1))] != [True, False]:
            # Says what the number is now.
            low, high = 0, 1 << 20
            while low < high:
                middle = (low + high + 1) // 2
                low, high = (middle, high) if fits((body, middle)) else (low, middle - 1)
            sys.exit(f"{body}\nfits 1 MB with an N of {low}, not {most}")
    return (
        f"{len(HEAVY)} programs run out of 32 MB in both builds and {len(LIGHT)} don't, and the next test passes. "
        f"{len(MEMORY)} programs fit 1 MB up to their pinned size, and counting changes no place and no other message in {len(SETTLED)} more")


def refusals(driver):
    tests = Tests(driver)
    path = tests.write('test "a" { expect 1 == 1 }\n')
    cases = [(path, (flag, *value), f"kite: test {flag} {NEEDS_SWIFT}") for flag, *value in (["--record"], ["--max-update-steps", "5"])]
    for source in (
        'fn update(s: Int, a: Int) -> Int { s + a }\ntest "a" { start(1).send(2) }\n',
        'test "a" { let get = http.get }\n',
        'fn f() -> Int { [1].map(start)\n 1 }\ntest "a" { expect 1 == 1 }\n',
        'test "a" { let f = x -> { http }\n  let http = 1 }\n',
    ):
        path = tests.write(source)
        cases.append((path, (), USES_APP.format(path)))
    for path, flags, wanted in cases:
        out, err, status = run(driver, "test", path, *flags)
        if (out, err.decode(), status) != (b"", wanted, 2):
            sys.exit(f"test {flags} on {read(path).decode()}\nexits with {status}, {out!r} and {err!r}")
    # Other uses of the names, and files with errors, which don't run.
    same = [
        'fn f(start: Int) -> Int { start }\ntest "a" { let http = f(2)\n  expect http == 1 }\n',
        'type P { start: Int, http: Int }\ntest "a" { expect P { start: 1, http: 2 }.http == 1 }\n',
        'test "a" { [1].map(start -> start + 1)\n  for http in [1] { http }\n  match some(2) { some(start) -> start, none -> 0 } }\n',
        'test "a" { start }\ntest "b" { nope }\n', 'test "a" { (', 'test "a', "", "fn f() -> Int { 1 }\n",
        'test "a" { expect 1 == 1 }\r\ntest "é\\"\\\\" { expect "é\\n" == "e" }\r\n',
    ]
    tests.sources([(source, source, flags) for source in same for flags in ((), ("--json",), ("--json", "--quiet"), ("--quiet",))])
    return (
        f"{len(cases)} runs that need the Swift build say so and exit with 2, and {len(same)} sources that look like them, "
        "or have errors, give the same output")


def fixtures(driver):
    """One run each, which is enough for the sanitizers: it has every failure, and leaks show when the run ends."""
    tests = Tests(driver)
    jobs = [(name, os.path.join(ROOT, name), ()) for name in (
        "fixtures/interpreter.kite", "fixtures/programs.kite", "fixtures/cycles.kite", "examples/algorithms.kite", "trials/closure-leak.kite")]
    jobs.append(("fixtures/failures.kite", tests.write(without_apps(read("fixtures/failures.kite"))), ("--json",)))
    jobs.append(("a budget", os.path.join(ROOT, "fixtures/interpreter.kite"), ("--max-steps", "20", "--max-items", "2")))
    count = sum(out.count("\nFAIL  ") + out.count('\n      "message" : ') for out, _ in tests.paths(jobs))
    for name in ("records", "dicts", "lambdas", "a shared variable"):
        source = f'{TYPES}test "a" {{\n  {HEAVY[name]}\n}}\n'
        out, err, status = tests.alone(source, "--max-memory", "4")
        if err or status != 1 or b"needed more than 4 MB" not in out:
            sys.exit(f"{name} exits with {status}\n{out.decode()[:500]}{err.decode()[:3000]}")
    return f"{len(jobs)} runs of the fixtures give the same report, with {count} failures, and 4 tests run out of memory"


def growth(driver):
    """Compares the CPU time for 10,000 rounds and for 80,000. In step with the size that's 8 times as much, and
    with its square 64 times. The least of three runs counts."""
    tests = Tests(driver)

    def seconds(body, count):
        path = tests.write(f'test "a" {{\n  {body.replace("N", str(count))}\n}}\n')
        times = []
        for _ in range(3):
            child = subprocess.Popen([driver, "test", path, "--max-steps", "100000000"], stdout=subprocess.DEVNULL)
            _, status, usage = os.wait4(child.pid, 0)
            child.returncode = status
            if status:
                sys.exit(f"{body}\nexits with {status}")
            times.append(usage.ru_utime + usage.ru_stime)
        return min(times)

    worst = 0
    for name, body in GROWTH.items():
        ratio = seconds(body, 80000) / max(seconds(body, 10000), 0.005)
        worst = max(worst, ratio)
        if ratio > 24:
            sys.exit(f"{name}: 8 times the rounds take {ratio:.0f} times as long")
    return f"{len(GROWTH)} loops that change a variable in place grow with their size. The worst takes {worst:.0f} times as long for 8 times the rounds"


def random_programs(driver, programs, functions, seed):
    """Random functions without an app core: both interpreters and the compiled program give the same report."""
    tests = Tests(driver)
    first, count = int(seed), int(programs)
    jobs, total = [], 0
    for i in range(first, first + count):
        source, number = Generator(i).functions_only(int(functions))
        total += number
        jobs.append((f"seed {i}", tests.write(source), ("--json",)))
    reports = tests.paths(jobs)
    # Budgets that end the tests in the middle of any expression.
    rng = random.Random(first)
    small = [(name, path, ("--max-steps", str(rng.randint(0, most)), "--json")) for name, path, _ in jobs for most in (30, 100, 300, 1000)]
    small += [(name, path, ("--max-items", str(rng.randint(0, 9)))) for name, path, _ in jobs]
    tests.paths(small)

    def compiled(job):
        (name, path, _), (report, status) = job
        with open(path + ".c", "wb") as code:
            code.write(run(driver, "emit-program", path)[0])
        _, err, built = run("clang", "-std=c11", "-O0", "-pthread", "-I", f"{ROOT}/runtime", path + ".c", f"{ROOT}/runtime/kite.c", "-o", path + ".run")
        if built:
            sys.exit(f"{name}: {err.decode()[:2000]}")
        out, err, exited = run(path + ".run", "--json")
        return err, exited == status and untimed(out, name) == report.encode()

    for (name, _, _), (err, same) in zip(jobs, side_by_side(compiled, list(zip(jobs, reports)))):
        if err or not same:
            sys.exit(f"{name}: the compiled program differs\n{err.decode()[:2000]}")
    ran = sum(json.loads(out.replace(" in TIME", "", 1))["passed"] + out.count('"message" : ') for out, _ in reports)
    if ran != total:
        sys.exit(f"{ran} random tests ran, not {total}")
    return f"{total} random tests in {count} programs give the same report in both interpreters and compiled, and in both interpreters with {len(small)} random small budgets"


def interpreter(driver, *parts):
    """The interpreter in Kite, run by the Swift one, on a few small programs."""
    sources = [
        'test "a" { expect 1 + 1 == 2 }\n',
        'fn f(n: Int) -> Int { if n < 2 { n } else { f(n - 1) + f(n - 2) } }\ntest "a" { expect f(7) == 13 }\ntest "b" { expect f(5) == 4 }\n',
        'test "a" { var d = dict()\n  for (i, c) in "hello".chars().enumerated() { d = d.set(c, i) }\n  expect d }\n',
        'type P { x: Int, y: List<Int> }\ntest "a" { var xs = []\n  for i in range(0, 5) { xs = xs.append(P { x: i, y: [i] }) }\n  expect xs == xs.reverse() }\n',
        'fn f(n: Int) -> Result<Int, String> { if n > 2 { err("big") } else { ok(n) } }\nfn g(n: Int) -> Result<Int, String> { ok(f(n)? + 1) }\n'
        'test "a" { expect [g(1), g(3)] == [ok(2), err("bad")] }\ntest "b" { 1 / 0 }\n',
    ]
    flags = [("", "", "", ""), ("", "20", "", ""), ("0", "", "", "3")]
    cases = []
    with tempfile.TemporaryDirectory() as scratch:
        path = os.path.join(scratch, "case.kite")
        for source in sources:
            with open(path, "w") as file:
                file.write(source)
            for failed, taken, megabytes, items in flags:
                values = zip(("--max-failures", "--max-steps", "--max-memory", "--max-items"), (failed, taken, megabytes, items))
                given = [word for flag, value in values if value for word in (flag, value)]
                for form in ("text", "json"):
                    out, _, status = run(KITE, "test", path, *given, *(["--json"] if form == "json" else []))
                    # The driver adds the time, so the function leaves it out.
                    out = JSON_TIME.sub(b'  "milliseconds" : \0,', out) if form == "json" else TEXT_TIME.sub(b" in ", out)
                    arguments = [path, source, form, failed or "10", taken or "10000000", megabytes or "256", items or "1000000"]
                    cases.append(("dump_tests", [argument.encode() for argument in arguments], status, out))
    budget = ("--max-steps", "3000000")
    calls_in_interpreter(parts, cases, budget)
    return f"run by the Swift interpreter with {' '.join(budget)}, it gives the same {len(cases)} reports on {len(sources)} programs"


GROUPS = {
    "files": files, "errors": errors, "coverage": coverage, "steps": steps, "limits": limits, "memory": memory, "refusals": refusals,
    "fixtures": fixtures, "growth": growth, "random": random_programs, "interpreter": interpreter,
}


def main():
    if len(sys.argv) < 3 or sys.argv[2] not in GROUPS:
        sys.exit(__doc__)
    print(GROUPS[sys.argv[2]](os.path.abspath(sys.argv[1]), *sys.argv[3:]))


if __name__ == "__main__":
    main()
