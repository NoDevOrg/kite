"""Checks the diagnostics of `kite check`.

usage: python3 tools/diagcheck.py ties
"""

import os
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

from lexcheck import KITE, run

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


def ties():
    with tempfile.TemporaryDirectory() as scratch, ThreadPoolExecutor(os.cpu_count()) as pool:
        for i, (name, source, message) in enumerate(TIES):
            path = os.path.join(scratch, f"{i}.kite")
            with open(path, "w") as file:
                file.write(source)
            seen = set()
            for out, _, status in pool.map(lambda _: run(KITE, "check", path), range(RUNS)):
                lines = out.decode().splitlines()
                seen.add((status, len(lines), lines[0].split(": error: ")[-1]))
            if seen != {(1, 2, message)}:
                sys.exit(f"{name} should always print {message!r}, but {RUNS} runs gave {sorted(seen)}")
    return f"{len(TIES)} suggestions with a tie come out the same in {RUNS} runs each"


GROUPS = {"ties": ties}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in GROUPS:
        sys.exit(__doc__)
    print(GROUPS[sys.argv[1]](*sys.argv[2:]))


if __name__ == "__main__":
    main()
