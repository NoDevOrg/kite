"""Compares `<driver> test` with the Swift `kite test`: stdout, stderr and exit status. The driver is
compiler/main.c with the compiled parts of the compiler. Only the time is left out.

usage: python3 tools/testcheck.py <driver> files <count> <joined compiler> <share> <shares>
       python3 tools/testcheck.py <driver> errors|coverage|steps|limits|memory|names|growth|fixtures
       python3 tools/testcheck.py <driver> rollback|updates|writes
       python3 tools/testcheck.py <driver> record [<share> <shares> <a file to go without>]
       python3 tools/testcheck.py <driver> random <programs> <functions> <first seed>
       python3 tools/testcheck.py <driver> interpreter <part of the compiler>...

`files` runs every .kite file that git tracks, with one share of the sets of flags. `fixtures` is a short run for
the sanitizers. `random` writes programs with randomcheck.py, runs them in both builds and compiled, and records
them. `interpreter` runs the interpreter in Kite inside the Swift one. `growth` and `writes` run the driver alone,
and the others run sources from testcases.py. Whatever `--record` changes is a copy in a temporary folder.
"""

import json
import os
import random
import re
import resource
import shutil
import stat
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import census
import pins
from pins import KITE, REFERENCE, SWIFT_REFERENCE
from lexcheck import ROOT, calls_in_interpreter, expect_count, first_difference, read, run, tracked
from randomcheck import Generator
from testcases import (
    CORE, ERRORS, ESCAPE, ESCAPED, GROWTH, HEAVY, HOST, ITEMS, LIGHT, MEMORY, RECORDED, RECURSION, ROLLBACKS, SETTLED, SPELLINGS, STEPS,
    TRAPS, TWO, UNREACHABLE, UPDATES, WRAPPED)

TEXT_TIME = re.compile(rb" in \d+\.\d\d ms\n\Z")
JSON_TIME = re.compile(rb'^  "milliseconds" : [0-9.e+-]+,$', re.M)
FLAGS = [
    (), ("--json",), ("--quiet",), ("--max-failures", "0"), ("--max-failures", "3", "--json"), ("--max-failures", "2", "--quiet"),
    ("--max-steps", "60"), ("--max-steps", "1000", "--json"), ("--max-items", "5"), ("--max-items", "40", "--json"),
    ("--max-memory", "1000"), ("--max-update-steps", "30"), ("--max-update-steps", "100", "--json"),
    ("--max-update-steps", "0", "--max-steps", "500"),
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
    """Runs `kite test` of the driver on many inputs side by side, and compares each result with the reference's,
    when there is a reference, and with its pin. `group` names the pins, and None means none."""

    def __init__(self, driver, group=None, pinned=lambda name: not pins.is_compiler(name)):
        self.driver = driver
        self.scratch = tempfile.TemporaryDirectory()
        self.written = 0
        self.pins = pins.of(group) if group else None
        self.pinned = pinned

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
        """The reference's result and the driver's. Without a reference both are the driver's."""
        name, path, flags = job
        results = []
        for program in [REFERENCE, self.driver] if REFERENCE else [self.driver]:
            out, err, status = run(program, "test", path, *flags)
            results.append((untimed(out, name), err, status))
        if self.pins:
            # The driver's result: the memory group lets the builds differ in where a test runs out.
            self.pins.check(" ".join([name, *flags]), ["test", path, *flags], results[-1], pinned=self.pinned(name))
        return results if len(results) == 2 else results * 2

    def paths(self, jobs):
        """Compares both on (name, path, flags). Returns what the reference printed and its status."""
        results = side_by_side(self.one, jobs)
        different = 0
        for (name, path, flags), (swift, kite) in zip(jobs, results):
            if swift[1] or swift[2] not in (0, 1):
                sys.exit(f"test {name} exited with {swift[2]}\n{swift[1].decode(errors='replace')[:2000]}")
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


def files(driver, wanted, joined, share, shares):
    """Compares every file, with one share of the sets of flags. The shares have all of them between them."""
    flag_sets = FLAGS[int(share) - 1::int(shares)]
    names = tracked()
    expect_count(names, wanted)
    paths = [(name, os.path.join(ROOT, name)) for name in names] + [("the joined compiler", os.path.abspath(joined))]
    Tests(driver, f"files-{share}-of-{shares}").paths([(name, path, flags) for name, path in paths for flags in flag_sets])
    return (
        f"{len(names)} files and the joined compiler give the same reports with {len(flag_sets)} of the {len(FLAGS)} sets of flags, "
        f"share {share} of {shares}")


def messages():
    """The patterns of the messages in Interpreter.swift and Runner.swift, each with its text in the source."""
    found = []
    for name, least in (("Interpreter", 80), ("Runner", 5)):
        with open(f"{ROOT}/Sources/kite/{name}.swift") as file:
            here = re.findall(r'(?:message: |message = |fail\(i, )"((?:[^"\\]|\\.)*)"', file.read())
        if len(here) < least:
            sys.exit(f"found only {len(here)} messages in {name}.swift")
        found += here
    patterns = {}
    for text in found:
        # An interpolation may have parentheses of its own, one level deep. One with a string in it ends the text.
        parts = re.split(r"\\\((?:(?:[^()]|\([^()]*\))*\)|.*$)", text)
        plain = [re.escape(part.replace('\\"', '"').replace("\\n", "\n")) for part in parts]
        patterns[text] = re.compile(r"\d+:\d+ " + ".*".join(plain), re.S)
    return patterns


def pin(driver, cases, group):
    """Runs (source, its failures) cases in both builds. Returns how many failures they have."""
    for (source, wanted), (out, _) in zip(cases, Tests(driver, group).sources([(source, source, ()) for source, _ in cases])):
        if failures(out) != wanted:
            sys.exit(f"{source}\nfails with {failures(out)}\nand should with {wanted}")
    return sum(len(wanted) for _, wanted in cases)


def errors(driver):
    count = pin(driver, ERRORS + HOST, "errors")
    # Swift finds an accented letter in its other spelling. Here text is compared byte by byte.
    found = []
    tests = Tests(driver)
    path = tests.write(SPELLINGS)
    for program in [REFERENCE, driver] if SWIFT_REFERENCE else [driver]:
        out, err, status = run(program, "test", path)
        found.append((failures(out.decode()), err, status))
    wanted = '2:64 the next failed update doesn\'t mention "e\u0301"\n+ actual   update("\u00e9") failed and was rolled back: division by zero'
    if found != [([], b"", 0), ([wanted], b"", 1)][-len(found):]:
        sys.exit(f"{SPELLINGS}\nfails with {found}")
    return f"{len(ERRORS + HOST)} programs fail with {count} pinned messages at their places, and two spellings of a letter differ only here"


def rollback_cases():
    """(source, its failures) for an update that fails in each way, and for what it leaves behind."""
    cases = []
    for action, message, place in TRAPS:
        whole = f"update({action}) failed and was rolled back: {message}"
        unchecked = f"28:1 the test ended with failed updates nobody checked:\n  {whole} (at {place})\ncheck each with app.expect_failure(\"part of the message\")"
        cases.append((CORE + TWO + f"a.send({action}) }}\n", [unchecked]))
        # The update changes nothing, and the next one runs.
        text = json.dumps(message.split("\n")[0])
        cases.append((CORE + TWO + f"a.send({action}) a.expect_failure({text}) expect a.state == S {{ n: 1, xs: [5] }} a.send(add(1)) expect a.state.n == 2 }}\n", []))
        # The same in a `respond`.
        cases.append((CORE + TWO + f'a.send(later(x -> {action})) a.expect_effect(http.get("/l")) a.respond(0) a.expect_failure({text}) expect a.state.n == 1 }}\n', []))
    cases += [(CORE + TWO + body + " }\n", wanted) for body, wanted in ROLLBACKS]
    cases += [(ESCAPE.replace("VALUE", value).replace("CHANGE", change), []) for value, change in ESCAPED]
    return cases


def rollback(driver):
    cases = rollback_cases()
    count = pin(driver, cases, "rollback")
    jobs = [(source, source, flags) for source, _ in cases for flags in (
        ("--max-update-steps", "20"), ("--max-update-steps", "120", "--json"), ("--max-steps", "150"), ("--max-update-steps", "0"),
        ("--max-steps", "90", "--max-update-steps", "20", "--json"), ("--max-update-steps", str(2**63 - 1), "--max-steps", str(2**63 - 1)))
        if "2000000" not in source or flags[-1] != str(2**63 - 1)]
    Tests(driver, "rollback").sources(jobs)
    return (
        f"{len(cases)} programs whose updates fail in {len(TRAPS)} ways leave what they should, with {count} pinned messages, and give the "
        f"same reports in {len(jobs)} runs with small and large budgets")


def updates(driver):
    tests = Tests(driver, "updates")
    jobs, wanted, both = [], [], []
    for body, update, test in UPDATES:
        source = CORE + TWO + body + " }\n"
        path = tests.write(source)
        for flag, count, text in (("--max-update-steps", update, "ran out of steps: it took more than {} (--max-update-steps)"),
                                  ("--max-steps", test, 'test "a" ran out of steps: it took more than {} (--max-steps)')):
            # Every limit up to the one that fits, so that a budget ends at each step of the program.
            for limit in range(count + 1):
                jobs.append((body, path, (flag, str(limit))))
                wanted.append(None if limit == count else text.format(limit))
        # An update that runs out, and then the test does.
        both += [(body, path, ("--max-update-steps", str(limit), "--max-steps", str(most), "--json"))
                 for limit in range(0, update, 3) for most in range(limit, test, 7)]
    results = tests.paths(jobs + both)
    for (body, _, flags), message, (out, status) in zip(jobs, wanted, results):
        # Without its effect, a test ends before anyone looks at the failed update.
        if message and "unchecked effects are pending" in out and "--max-update-steps" in flags:
            message = "no unchecked effects are pending"
        if (status == 0) != (message is None) or (message and message not in out):
            sys.exit(f"{body}\nunder {flags} should {'fail with ' + message if message else 'pass'}, but:\n{out}")
    return (
        f"{len(UPDATES)} programs with updates pass with the pinned steps of an update and of the test, and fail with every smaller "
        f"number, {len(jobs)} runs. {len(both)} more have both limits, and give the same reports")


class Recording:
    """Runs `--record` from both builds on a copy with the same path, and compares what it leaves. Its pins have the
    bytes of the file before the run in their key."""

    def __init__(self, driver, group=None):
        self.tests = Tests(driver, group)

    def one(self, job):
        name, source, flags = job
        path = self.tests.write(source)
        results = []
        for program in [REFERENCE, self.tests.driver] if REFERENCE else [self.tests.driver]:
            with open(path, "wb") as file:
                file.write(source)
            out, err, status = run(program, "test", path, "--record", *flags)
            with open(path, "rb") as file:
                results.append((file.read(), untimed(out, name).decode(), err.decode(), status))
        if self.tests.pins:
            args = ["test", path, "--record", *flags]
            self.tests.pins.check(" ".join([name, "--record", *flags]), args, results[-1], pinned=self.tests.pinned(name), contents=(path, source))
        os.remove(path)
        return results if len(results) == 2 else results * 2

    def all(self, jobs):
        """Returns (the file, the report, stderr, the status) for each (name, source, flags)."""
        results = side_by_side(self.one, jobs)
        for (name, source, flags), (swift, kite) in zip(jobs, results):
            if swift != kite or swift[2]:
                for what, a, b in zip(("file", "report", "errors", "status"), swift, kite):
                    if a != b:
                        print(f"{name} {flags}, the {what}:\n  reference: {a!r:.2000}\n  driver:    {b!r:.2000}")
                sys.exit(f"--record differs on {name}")
        return [swift for swift, _ in results]


# Their tests take most of the time, so the shares of `record` get them in turn.
LONG = ["fixtures/limits.kite", "trials/closure-leak.kite", "trials/2026-12-08-fresh-agent/algorithms/solutions.kite", "fixtures/failures.kite", "fixtures/programs.kite"]


def record(driver, share=1, shares=1, without=None):
    """Records every file of one share. The shares have all of them between them, but the one to go without."""
    recording = Recording(driver, "record" if (share, shares) == (1, 1) else f"record-{share}-of-{shares}")
    given = {name: source.encode() for name, source, _, _, _ in RECORDED}
    given.update({f"wrapped {i}": source.encode() for i, source in enumerate(WRAPPED)})
    given.update({name: read(name) for name in tracked() if not name.endswith("app-limits.kite")})
    given.update({f"rollback {i}": source.encode() for i, (source, _) in enumerate(rollback_cases())})
    given["bytes that aren't text"] = b'// \xff\xfe\ntest "a" { expect 1 }\n'
    chosen = [name for name in LONG + [name for name in given if name not in LONG] if name != without]
    chosen = chosen[int(share) - 1::int(shares)]
    total, given = len(given), {name: given[name] for name in chosen}
    pinned = [case for case in RECORDED if case[0] in given]
    # In JSON too, and with budgets that end some tests.
    flagged = [(name, source, flags) for name, source in given.items() for flags in (("--json",), ("--quiet", "--max-steps", "40"), ("--max-items", "2", "--json"))]
    first = recording.all([(name, source, ()) for name, source in given.items()] + flagged)
    results = dict(zip(given, first))
    for name, _, wanted, count, fails in pinned:
        after, report, _, status = results[name]
        wrote = re.findall(r"^wrote (\d+) snapshot\(s\) into .*\.kite$", report, re.M)
        if (after.decode(), wrote, status) != (wanted, [str(count)] if count else [], int(fails)):
            sys.exit(f"{name}: --record wrote {wrote}, exited with {status} and left\n{after.decode()}\nand not {count}, and\n{wanted}\n{report}")
    # A file that stayed as it was would only run the same again.
    again = [(f"{name}, recorded", after, ()) for name, (after, _, _, _) in results.items() if after != given[name]]
    for (name, source, _), (after, report, _, _) in zip(again, recording.all(again)):
        # An `expect` inside another one can only be written after it.
        if (after != source or "wrote" in report) and not name.startswith("inside another"):
            sys.exit(f"{name}: a second --record wrote again\n{report}")
    for (name, source, flags), (after, report, _, _) in zip(flagged, first[len(given):]):
        if "--json" in flags and (after != source) != bool(re.search(r'"snapshots_written" : [1-9]', report)):
            sys.exit(f"{name} {flags} changed the file or not, and says\n{report}")
    changed = sum(after != given[name] for name, (after, _, _, _) in results.items())
    return (
        f"--record leaves the same bytes, report and status for {len(given)} of {total} files, {changed} of them changed and {len(pinned)} pinned, "
        f"writes nothing the second time into those, and does the same in {len(flagged)} runs with other flags")


def writes(driver):
    """What --record does to the file system, in the driver alone. Root may write anywhere, so it runs as nobody."""
    source, recorded = b'test "a" { expect 1 + 1 }\n', b'test "a" { expect 1 + 1 == 2 }\n'
    other = {"user": 65534, "group": 65534, "extra_groups": []} if os.geteuid() == 0 else {}
    ran = 0
    with tempfile.TemporaryDirectory() as scratch:
        program = os.path.join(scratch, "driver")
        shutil.copy(driver, program)
        os.chmod(scratch, 0o755)

        def case(name, flags, wanted_bytes, error=None, mode=0o640, folder_mode=0o755, link=False, limit=None, kept=False, text=source):
            nonlocal ran
            ran += 1
            folder = os.path.join(scratch, str(ran))
            os.makedirs(os.path.join(folder, "links"))
            path = target = os.path.join(folder, "a.kite")
            with open(target, "wb") as file:
                file.write(text)
            os.chmod(target, mode)
            if link:
                path = os.path.join(folder, "links", "b.kite")
                os.symlink(os.path.join("..", "a.kite"), path)
            if other:
                for at in (folder, target, os.path.join(folder, "links")):
                    os.chown(at, 65534, 65534)
            os.utime(target, (1e9, 1e9))
            os.chmod(folder, folder_mode)
            before = os.stat(target)
            limits = (lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (limit, limit))) if limit is not None else None
            done = subprocess.run([program, "test", path, *flags], stdout=subprocess.PIPE, stderr=subprocess.PIPE, preexec_fn=limits, **other)
            os.chmod(folder, 0o755)
            after = os.stat(target)
            with open(target, "rb") as file:
                found = file.read()
            left = sorted(os.listdir(folder)) + os.listdir(os.path.join(folder, "links"))
            problems = [what for what, wrong in (
                ("the bytes", found != wanted_bytes), ("the mode", stat.S_IMODE(after.st_mode) != mode), ("the owner", after.st_uid != before.st_uid),
                ("other files", left != ["a.kite", "links"] + (["b.kite"] if link else [])), ("the link", link and not os.path.islink(path)),
                ("a write to the file", (kept or error is not None) and (after.st_mtime_ns, after.st_ino) != (before.st_mtime_ns, before.st_ino)),
                ("a file in the place of the old one", not (kept or error) and after.st_ino == before.st_ino),
                ("the error", error is not None and done.stdout.decode() != f"{path}: can't write the snapshots: {error}\n"),
                ("stderr", done.stderr != b""),
                ("the status", done.returncode != (1 if error is not None or (kept and "--record" not in flags) else 0)),
            ) if wrong]
            if problems:
                sys.exit(f"{name}: wrong are {', '.join(problems)}\n{left} {found!r} {done.returncode} {done.stdout!r} {done.stderr!r}")

        record_flags = ("--record",)
        case("a plain run", (), source, kept=True)
        case("a plain run with JSON", ("--json",), source, kept=True)
        case("nothing to record", record_flags, recorded, kept=True, text=recorded)
        case("a record", record_flags, recorded)
        case("a record with JSON", ("--record", "--json"), recorded)
        case("a file that others may run", record_flags, recorded, mode=0o755)
        case("a link", record_flags, recorded, link=True)
        case("a read-only file", record_flags, source, "Permission denied", mode=0o444)
        case("a read-only folder", record_flags, source, "Permission denied", folder_mode=0o555)
        case("a read-only folder behind a link", record_flags, source, "Permission denied", folder_mode=0o555, link=True)
        case("no room", record_flags, source, "File too large", limit=0)
        case("room for a part", record_flags, source, "File too large", limit=len(source) + 2)
    return (
        f"{ran} runs with and without --record: a plain run and one with nothing to record leave the file alone, a record replaces it and "
        "keeps its mode and a link to it, and 5 that can't write say so, exit with 1, and leave the file and nothing else")




def coverage(driver):
    """Every message in Interpreter.swift and Runner.swift is in a pinned case, or is named as one that nothing here gets to."""
    pinned = [message for _, wanted in ERRORS for message in wanted]
    pinned += [f"{place} would hold 2 items; a value can hold at most 1 (--max-items)" for _, _, place in ITEMS]
    pinned += [f"{place} recursion is deeper than 100000 calls" for _, place in RECURSION]
    pinned += ['1:1 test "a" ran out of steps: it took more than 1 (--max-steps)', '1:1 test "a" needed more than 1 MB of memory (--max-memory)']
    pinned += [message for _, wanted in HOST + rollback_cases() for message in wanted]
    pinned += [f"{place} update({action}) failed and was rolled back: {message}" for action, message, place in TRAPS]
    pinned += [f"{place} {message}" for _, message, place in TRAPS]
    pinned += ["1:1 expect s gives different values, and --record can write only one\n  first: 1\n  now:   2"]
    missing, named = [], set()
    for text, pattern in messages().items():
        known = [start for start in UNREACHABLE if text.startswith(start)]
        named.update(known)
        if known:
            continue
        if not any(pattern.match(message) for message in pinned):
            missing.append(text)
    if missing or len(named) != len(UNREACHABLE):
        sys.exit(f"no case in testcases.py has {missing}\nand Interpreter.swift doesn't have {set(UNREACHABLE) - named}")
    # The helpers make messages that run_fail passes on.
    helpers = ["run_app_errors", "run_effect_error", "run_failure_error", "run_index_error", "run_count_error", "run_change_error", "run_entry_error"]
    kite_places = census.calls("interpreter", ["run_fail"], 0) + census.made("interpreter", helpers)
    missing, _ = census.missing(kite_places, pinned)
    if missing:
        sys.exit(f"no case in testcases.py has the message of {missing} in compiler/interpreter.kite")
    return (
        f"{len(messages())} messages in Interpreter.swift and Runner.swift are in a pinned case, except {len(UNREACHABLE)} that the checker "
        f"reports first. So are the messages of {census.summary(kite_places, 'interpreter')}")


def steps(driver):
    jobs = []
    for source, count in STEPS:
        for limit in {count, max(count - 1, 0), count + 1}:
            jobs.append((source, source, ("--max-steps", str(limit))))
    counts = dict(STEPS)
    for (source, _, flags), (out, status) in zip(jobs, Tests(driver, "steps").sources(jobs)):
        fits = int(flags[1]) >= counts[source]
        message = f'test "a" ran out of steps: it took more than {flags[1]} (--max-steps)'
        if fits != (status == 0) or (not fits and message not in out):
            sys.exit(f"{source}\nshould {'pass' if fits else 'run out of steps'} with --max-steps {flags[1]}, but:\n{out}")
    return f"{len(STEPS)} programs pass with their pinned number of steps and fail with one less"


def limits(driver):
    tests = Tests(driver, "limits")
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
    tests = Tests(driver, "memory")
    flags = ("--max-memory", "32", "--max-steps", "100000000")
    jobs = []
    for name, body in {**HEAVY, **LIGHT}.items():
        jobs.append((name, tests.write(f'{TYPES}test "{name}" {{\n  {body}\n}}\ntest "next" {{ expect 1 + 1 == 2 }}\n'), flags))
    for (name, _, _), results in zip(jobs, side_by_side(tests.one, jobs)):
        for build, (out, err, status) in zip(("the reference", "the driver"), results):
            found = [message.split(" ", 1)[1] for message in failures(out.decode())]
            wanted = [f'test "{name}" needed more than 32 MB of memory (--max-memory)'] if name in HEAVY else []
            if err or status != len(wanted) or found != wanted or b"ok    next\n" not in out:
                sys.exit(f"{name} in {build}: {found} and status {status}, not {wanted}\n{err.decode()[:2000]}")

    # An update that needs too much is rolled back, and what it built is free for the next one. What an app keeps counts.
    grow = 'var xs = [] for i in range(0, 1000000) { xs = xs.append("item " + i.to_string()) }'
    update = f'enum A {{ grow, keep }}\nfn update(s: List<Int>, a: A) -> List<Int> {{ match a {{ grow -> {{ {grow} [] }}, keep -> s + range(0, 100000) }} }}\n'
    failed = "update(grow) failed and was rolled back: update(grow) needed more than 32 MB of memory (--max-memory)"
    source = (
        f'{update}test "a" {{ let a = start([1]) for i in range(0, 4) {{ a.send(grow) a.expect_failure("{failed}") }} a.send(keep) '
        'expect a.state.count == 100001 }\ntest "b" { let a = start([]) for i in range(0, 100) { a.send(keep) if a.state.count < 100000 * (i + 1) { a.expect_failure("update(keep) needed more than 32 MB") } }\n'
        '  expect a.state.count > 0 && a.state.count < 10000000 }\n')
    path = tests.write(source)
    for program in [REFERENCE, driver] if REFERENCE else [driver]:
        out, err, status = run(program, "test", path, *flags)
        if err or status or b"2 passed" not in out:
            sys.exit(f"{source}\nexits with {status} from {program}\n{out.decode()[:2000]}{err.decode()[:2000]}")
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
        f"{len(HEAVY)} programs run out of 32 MB in both builds and {len(LIGHT)} don't, and the next test passes. An update that needs more than 32 MB is rolled back in both, each time. "
        f"{len(MEMORY)} programs fit 1 MB up to their pinned size, and counting changes no place and no other message in {len(SETTLED)} more")


def names(driver):
    """Other uses of the names that app cores have, and files with errors, which don't run."""
    same = [
        'fn f(start: Int) -> Int { start }\ntest "a" { let http = f(2)\n  expect http == 1 }\n',
        'type P { start: Int, http: Int }\ntest "a" { expect P { start: 1, http: 2 }.http == 1 }\n',
        'test "a" { [1].map(start -> start + 1)\n  for http in [1] { http }\n  match some(2) { some(start) -> start, none -> 0 } }\n',
        'fn start(n: Int) -> Int { n + 1 }\nfn http(n: Int) -> Int { n }\ntest "a" { expect start(1) }\ntest "b" { expect http }\n',
        'enum E { start, http(Int) }\ntest "a" { expect start }\ntest "b" { expect http(1) }\n',
        'test "a" { let get = http.get\n  expect get("/") }\ntest "b" { expect http.get == http.get }\ntest "c" { expect http }\n',
        'test "a" { expect start == start }\ntest "b" { expect [1, 2].map(start) }\ntest "c" { expect start(1) == start(1) }\n',
        'test "a" { let a = start(1) expect a == a expect a.state = 2 }\n',
        'test "a" { start }\ntest "b" { nope }\n', 'test "a" { (', 'test "a', "", "fn f() -> Int { 1 }\n",
        'test "a" { expect 1 == 1 }\r\ntest "\u00e9\\"\\\\" { expect "\u00e9\\n" == "e" }\r\n',
    ]
    # The keys of a Dict, which have to tell these values from each other and from text that looks like them.
    keys = ["http.get(\"/\")", "http.post(\"/\", 1)", "http.get(\"/\", on: some)", "http", "http.get", "start", "start(1)", "1.then(http.get(\"/\"))",
            '"a".then(http.get("/"))', '"a"', "\"http.get(\\\"/\\\")\"", '"<app>"', '"<http>"']
    for a in keys:
        same += [f'test "a" {{ let a = {a} let b = {b}\n  expect (a == b, dict().set(a, 1).set(b, 2).count, [a].contains(b)) }}\n' for b in keys]
    Tests(driver, "names").sources([(source, source, flags) for source in same for flags in ((), ("--json",))])
    return f"{len(same)} sources that use start, http and their values as any other, or have errors, give the same output"


def fixtures(driver):
    """One run each, which is enough for the sanitizers: it has every failure, and leaks show when the run ends."""
    tests = Tests(driver, "fixtures")
    jobs = [(name, os.path.join(ROOT, name), ()) for name in (
        "fixtures/interpreter.kite", "fixtures/programs.kite", "fixtures/cycles.kite", "fixtures/apps.kite", "fixtures/rollback.kite",
        "fixtures/app-failures.kite", "fixtures/app-limits.kite", "examples/algorithms.kite", "examples/effects.kite", "examples/todos.kite",
        "examples/language.kite", "trials/closure-leak.kite")]
    jobs.append(("fixtures/failures.kite", os.path.join(ROOT, "fixtures/failures.kite"), ("--json",)))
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
    """Random functions and app cores: both interpreters and the compiled program give the same report."""
    tests = Tests(driver, f"random-{seed}")
    first, count = int(seed), int(programs)
    jobs, total = [], 0
    for i in range(first, first + count):
        source, number = Generator(i).program(int(functions))
        total += number
        jobs.append((f"seed {i}", tests.write(source), ("--json",)))
    reports = tests.paths(jobs)
    # Budgets that end the tests in the middle of any expression.
    rng = random.Random(first)
    small = [(name, path, ("--max-steps", str(rng.randint(0, most)), "--json")) for name, path, _ in jobs for most in (30, 100, 300, 1000)]
    small += [(name, path, ("--max-items", str(rng.randint(0, 9)))) for name, path, _ in jobs]
    small += [(name, path, ("--max-update-steps", str(rng.randint(0, most)), "--json")) for name, path, _ in jobs for most in (20, 60, 200)]
    tests.paths(small)
    given = []
    for name, path, _ in jobs:
        with open(path, "rb") as file:
            given.append((name, file.read(), ()))
    recorded = sum(after != source for (_, source, _), (after, _, _, _) in zip(given, Recording(driver, f"random-{seed}").all(given)))
    if recorded != count:
        sys.exit(f"--record changed {recorded} of {count} random programs")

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
    return f"{total} random tests in {count} programs give the same report in both interpreters and compiled, and in both interpreters with {len(small)} random small budgets and with --record, which leaves the same files"


def interpreter(driver, *parts):
    """The interpreter in Kite, run by the Swift one, on a few small programs."""
    sources = [
        'test "a" { expect 1 + 1 == 2 }\n',
        'fn f(n: Int) -> Int { if n < 2 { n } else { f(n - 1) + f(n - 2) } }\ntest "a" { expect f(7) == 13 }\ntest "b" { expect f(5) == 4 }\n',
        'test "a" { var d = dict()\n  for (i, c) in "hello".chars().enumerated() { d = d.set(c, i) }\n  expect d }\n',
        'type P { x: Int, y: List<Int> }\ntest "a" { var xs = []\n  for i in range(0, 5) { xs = xs.append(P { x: i, y: [i] }) }\n  expect xs == xs.reverse() }\n',
        'fn f(n: Int) -> Result<Int, String> { if n > 2 { err("big") } else { ok(n) } }\nfn g(n: Int) -> Result<Int, String> { ok(f(n)? + 1) }\n'
        'test "a" { expect [g(1), g(3)] == [ok(2), err("bad")] }\ntest "b" { 1 / 0 }\n',
        'enum A { go(Int), got(Int) }\nfn update(s: Int, a: A) -> Next<Int, A> { match a { go(n) -> (s / n).then(http.get("/a", on: got)), got(n) -> s + n } }\n'
        'test "a" { let app = start(6) app.send(go(2)) app.send(go(0)) app.expect_effect(http.get("/a")) app.respond(4)\n'
        '  app.expect_failure("zero") expect app.state == 7 }\ntest "b" { start(1).send(go(0)) }\ntest "c" { start(1).send(go(1)) }\n',
    ]
    flags = [("", "", "", "", ""), ("", "20", "", "", ""), ("0", "", "", "3", ""), ("", "", "", "", "9")]
    cases = []
    with tempfile.TemporaryDirectory() as scratch:
        path = os.path.join(scratch, "case.kite")
        for source in sources:
            with open(path, "w") as file:
                file.write(source)
            for failed, taken, megabytes, items, updates in flags:
                values = zip(("--max-failures", "--max-steps", "--max-memory", "--max-items", "--max-update-steps"), (failed, taken, megabytes, items, updates))
                given = [word for flag, value in values if value for word in (flag, value)]
                for form in ("text", "json"):
                    out, _, status = run(KITE, "test", path, *given, *(["--json"] if form == "json" else []))
                    # The driver adds the time, so the function leaves it out.
                    out = JSON_TIME.sub(b'  "milliseconds" : \0,', out) if form == "json" else TEXT_TIME.sub(b" in ", out)
                    arguments = [path, source, form, failed or "10", taken or "10000000", megabytes or "256", items or "1000000", updates or "1000000", ""]
                    cases.append(("dump_tests", [argument.encode() for argument in arguments], status, out))
    # Under --record the report comes with its size, and the edits follow.
    report = b"ok    a\nwrote 2 snapshot(s) into a.kite\n1 passed, 0 failed in "
    arguments = [b"a.kite", b'test "a" { expect 1 + 1 expect 3 == 4 }\n', b"text", b"10", b"1000", b"256", b"1000", b"1000", b"record"]
    cases.append(("dump_tests", arguments, 0, b"%d\n%s23 23 5\n == 232 37 5\n == 3" % (len(report), report)))
    budget = ("--max-steps", "3000000")
    calls_in_interpreter(parts, cases, budget)
    return f"run by the Swift interpreter with {' '.join(budget)}, it gives the same {len(cases) - 1} reports on {len(sources)} programs, and one with the edits of --record"


GROUPS = {
    "files": files, "errors": errors, "coverage": coverage, "steps": steps, "limits": limits, "memory": memory, "names": names, "rollback": rollback, "updates": updates,
    "record": record, "writes": writes,
    "fixtures": fixtures, "growth": growth, "random": random_programs, "interpreter": interpreter,
}


def main():
    if len(sys.argv) < 3 or sys.argv[2] not in GROUPS:
        sys.exit(__doc__)
    line = GROUPS[sys.argv[2]](os.path.abspath(sys.argv[1]), *sys.argv[3:])
    print(line + pins.finish())


if __name__ == "__main__":
    main()
