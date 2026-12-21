"""Drives `kite watch` on files in a temporary folder and checks each report. It waits for output and not for a
fixed time, and stops every process that it starts.

usage: python3 tools/watchcheck.py <kite>
"""

import os
import re
import signal
import subprocess
import sys
import tempfile
import time

PATIENCE = 60
SUM = 'test "sum" { expect 1 + 1 }\n'
SUM_REPORT = (
    "FAIL  sum  ({path}:1:14)\n      expect 1 + 1 has nothing to compare with. Its value is\n        2\n"
    "      add == and the value you expect, or run kite test --record to write this one into the file\n0 passed, 1 failed\n")
# Takes a second or more, so that a change can come while it runs, and fewer steps than a test may take.
LONG = 'test "long" {\n  for _ in range(0, 600) { range(0, 5000).map(x -> x).sort() }\n}\n'


def passing(name):
    return f'test "{name}" {{ expect 1 == 1 }}\n', f"ok    {name}\n1 passed, 0 failed\n"


class Watch:
    """One `kite watch`, and the reports that it has printed."""

    def __init__(self, kite, folder, path, *flags):
        self.path, self.seen = path, 0
        self.output = os.path.join(folder, f"{os.path.basename(path)}.out")
        with open(self.output, "wb") as out:
            self.process = subprocess.Popen([kite, "watch", path, *flags], stdout=out, stderr=subprocess.STDOUT)

    def reports(self):
        """Every report that has ended, without its time."""
        with open(self.output, encoding="utf-8") as out:
            parts = out.read().split(f"--- {self.path}\n")[1:]
        ended = [part for part in parts if re.search(r"( ms|can't read .*)\n\Z", part)]
        return [re.sub(r" in \d+\.\d\d ms\n\Z", "\n", part) for part in ended]

    def next(self, wanted):
        """Waits for the next report, which has to be this one."""
        until = time.monotonic() + PATIENCE
        while len(self.reports()) <= self.seen:
            if self.process.poll() is not None:
                sys.exit(f"watch ended by itself with {self.process.returncode}")
            if time.monotonic() > until:
                sys.exit(f"after {self.seen} report(s), watch printed nothing for {PATIENCE} s. It should print\n{wanted}")
            time.sleep(0.01)
        found = self.reports()[self.seen]
        if found != wanted.format(path=self.path):
            sys.exit(f"report {self.seen + 1} of watch is\n{found}\nand not\n{wanted.format(path=self.path)}")
        self.seen += 1

    def stop(self):
        self.process.kill()
        self.process.wait()


def save(path, source):
    """Replaces the file in one step, as many editors do."""
    with open(path + ".new", "w") as file:
        file.write(source)
    os.replace(path + ".new", path)


def check(kite, folder, started):
    def watch(path, *flags):
        started.append(Watch(kite, folder, path, *flags))
        return started[-1]

    # The file comes after the start. The flags of `test` are accepted and do nothing.
    path = os.path.join(folder, "a.kite")
    watched = watch(path, "--json", "--max-steps", "1", "--record")
    time.sleep(0.3)
    save(path, SUM)
    before = os.stat(path)
    watched.next(SUM_REPORT)
    source, report = passing("second")
    with open(path, "a") as file:
        file.write(source)
    watched.next(report.replace("1 passed, 0 failed\n", "") + SUM_REPORT.replace("0 passed", "1 passed"))
    # A run that wrote the missing value would change the file, and run again.
    time.sleep(0.5)
    with open(path) as file:
        if file.read() != SUM + source or before.st_ino != os.stat(path).st_ino:
            sys.exit("watch wrote to the file")
    if len(watched.reports()) != watched.seen:
        sys.exit("watch ran again without a change")

    # A change while the tests run gets a run of its own.
    during = 0
    for attempt in range(20):
        save(path, LONG)
        time.sleep(0.2)
        early = len(watched.reports()) == watched.seen
        source, report = passing(f"after {attempt}")
        save(path, source)
        until = time.monotonic() + PATIENCE
        while len(watched.reports()) == watched.seen and time.monotonic() < until:
            time.sleep(0.01)
        # On a slow machine the second change can come before watch has looked at the first.
        long = watched.reports()[watched.seen:][:1] == ["ok    long\n1 passed, 0 failed\n"]
        watched.seen += long
        watched.next(report)
        if early and long:
            during += 1
            break
    if not during:
        sys.exit("no change came while the tests ran")

    # A file that goes away and comes back.
    os.remove(path)
    watched.next("{path}:1:1: error: can't read {path}\n")
    source, report = passing("back")
    save(path, source)
    watched.next(report)

    # A link to a file in another folder.
    os.mkdir(os.path.join(folder, "other"))
    target, link = os.path.join(folder, "other", "b.kite"), os.path.join(folder, "b.kite")
    source, report = passing("behind the link")
    save(target, source)
    os.symlink(os.path.join("other", "b.kite"), link)
    linked = watch(link)
    linked.next(report)
    source, report = passing("changed behind the link")
    save(target, source)
    linked.next(report)
    if any(len(each.reports()) != each.seen or each.process.poll() is not None for each in started):
        sys.exit("watch printed more than it should, or ended")
    return (
        f"watch gives {sum(each.seen for each in started)} reports: for a file that appears, changes, changes during a run, goes away and "
        "comes back, and for a link. It writes nothing and doesn't run without a change")


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    started = []
    # Ends through the `finally` below, which stops them.
    signal.signal(signal.SIGTERM, lambda *_: sys.exit("watchcheck.py was stopped"))
    with tempfile.TemporaryDirectory() as folder:
        try:
            print(check(os.path.abspath(sys.argv[1]), folder, started))
        finally:
            for each in started:
                each.stop()


if __name__ == "__main__":
    main()
