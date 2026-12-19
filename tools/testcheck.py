"""Compares `<driver> test` with the Swift `kite test`: stdout, stderr and exit status. The driver is
compiler/main.c with the compiled parts of the compiler. Only the time is left out.

usage: python3 tools/testcheck.py <driver> errors|steps
"""

import os
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from lexcheck import KITE, first_difference, run

TEXT_TIME = re.compile(rb" in \d+\.\d\d ms\n\Z")
JSON_TIME = re.compile(rb'^  "milliseconds" : [0-9.e+-]+,$', re.M)


def untimed(out, name):
    """The report without its time, which has to be there once if there is a report."""
    for pattern in (JSON_TIME, TEXT_TIME):
        out, count = pattern.subn(b" in TIME", out)
        if count > 1:
            sys.exit(f"{name}: the report has {count} times")
        if count:
            break
    return out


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

    def one(self, job):
        name, path, flags = job
        results = []
        for program in (KITE, self.driver):
            out, err, status = run(program, "test", path, *flags)
            results.append((untimed(out, name), err, status))
        return results

    def paths(self, jobs):
        """Compares both on (name, path, flags). Returns what Swift printed and its status."""
        with ThreadPoolExecutor(os.cpu_count()) as pool:
            results = list(pool.map(self.one, jobs))
        different = 0
        for (name, path, flags), (swift, kite) in zip(jobs, results):
            if swift[1] or swift[2] not in (0, 1):
                sys.exit(f"kite test {name} exited with {swift[2]}\n{swift[1].decode(errors='replace')[:2000]}")
            if swift == kite:
                continue
            different += 1
            if different <= 5:
                kept = os.path.join(tempfile.gettempdir(), f"test-{different}.kite")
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


# Each is a program, and the place and message of every test in it that fails. The messages are written out
# here, so that two interpreters that are wrong in the same way don't pass.
ERRORS = [
    ('test "a" { if 1 { } }', ["1:12 if needs a Bool condition"]),
]
# Programs of one test, and the steps that it takes. Both builds pass with that many and fail with one less.
STEPS = [
    ('test "a" { }', 0),
    ('test "a" { expect 1 == 1 }', 2),
    ('test "a" { expect 1 < 2 }', 5),
    ('test "a" { expect !false && true }', 4),
]


def failures(out):
    """The failures in a text report, each as its place and message."""
    found = []
    for line in out.splitlines():
        if match := re.fullmatch(r"FAIL  .*  \(.*:(\d+:\d+)\)", line):
            found.append(match[1] + " ")
        elif line.startswith("      ") and found:
            found[-1] += line[6:] + "\n"
    return [text.rstrip("\n") for text in found]


def errors(driver):
    results = Tests(driver).sources([(source, source, ()) for source, _ in ERRORS])
    for (source, wanted), (out, _) in zip(ERRORS, results):
        if failures(out) != wanted:
            sys.exit(f"{source}\nfails with {failures(out)}\nand should with {wanted}")
    return f"{len(ERRORS)} programs fail with {sum(len(wanted) for _, wanted in ERRORS)} pinned messages at their places"


def steps(driver):
    jobs = []
    for source, count in STEPS:
        jobs.append((source, source, ("--max-steps", str(count))))
        if count:
            jobs.append((source, source, ("--max-steps", str(count - 1))))
    for (source, _, flags), (out, status) in zip(jobs, Tests(driver).sources(jobs)):
        fits = (source, int(flags[1])) in STEPS
        message = f'test "a" ran out of steps: it took more than {flags[1]} (--max-steps)'
        if fits != (status == 0) or (not fits and message not in out):
            sys.exit(f"{source}\nshould {'pass' if fits else 'run out of steps'} with --max-steps {flags[1]}, but:\n{out}")
    return f"{len(STEPS)} programs pass with their pinned number of steps and fail with one less"


def main():
    groups = {"errors": errors, "steps": steps}
    if len(sys.argv) < 3 or sys.argv[2] not in groups:
        sys.exit(__doc__)
    print(groups[sys.argv[2]](sys.argv[1], *sys.argv[3:]))


if __name__ == "__main__":
    main()
