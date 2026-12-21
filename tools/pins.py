"""The pins: what the compiler in Kite printed for each input when its output was last recorded.

The tools that check the compiler in Kite run a command of the driver on many inputs. They compare each result
with the result of another build of kite, when KITE_REFERENCE names one, and with its pin in fixtures/pins/. A pin
is the SHA-256 of the result, cut to 16 hex digits, under a key that is the SHA-256 of the command, its flags and
the bytes of each file that it reads. The path of the input, its folder and the checkout become fixed words
first, so that a pin holds on every machine, in any temporary folder and at any position in its list.

KITE_REFERENCE is another build of kite to run on the same inputs. It defaults to the Swift build at
.build/release/kite, and it is an error if that isn't there. Set it to nothing to compare with the pins alone, or
to a kite that tools/kite-at.sh built from an older commit, to see what changed behind a pin that fails.

KITE_PINS is `check`, the default, `record` or `off`. `record` writes the pins of each group that runs, from the
reference's results, or from the driver's when there is no reference. `off` compares with the reference alone,
for runs by hand with seeds that have no pins.
"""

import hashlib
import os
import re
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FOLDER = os.path.join(ROOT, "fixtures", "pins")
SWIFT = os.path.join(ROOT, ".build", "release", "kite")
if "KITE_REFERENCE" in os.environ:
    REFERENCE = os.environ["KITE_REFERENCE"]
elif os.path.isfile(SWIFT):
    REFERENCE = SWIFT
else:
    sys.exit(f"there is no Swift build at {SWIFT}. Build it, or set KITE_REFERENCE= to compare with the pins alone")
MODE = os.environ.get("KITE_PINS", "check")
if MODE not in ("check", "record", "off"):
    sys.exit(f"KITE_PINS is {MODE!r}, and should be check, record or off")
if MODE == "off" and not REFERENCE:
    sys.exit("KITE_PINS=off needs a KITE_REFERENCE to compare with")
if REFERENCE:
    REFERENCE = os.path.abspath(REFERENCE)
    if not os.path.isfile(REFERENCE):
        sys.exit(f"KITE_REFERENCE names {REFERENCE}, which isn't a file")
# Whether the reference is the Swift build, whose limits and spellings differ from the driver's on purpose.
SWIFT_REFERENCE = bool(REFERENCE) and os.path.realpath(REFERENCE) == os.path.realpath(SWIFT)
# A kite to run where a tool needs one that isn't the driver, such as the interpreter that runs a part of the
# compiler. bootstrap-check.sh sets KITE to the driver when there is no reference.
KITE = os.path.abspath(os.environ["KITE"]) if os.environ.get("KITE") else REFERENCE
# The labels of inputs that are the compiler's own sources, or are made from them. They change with every change
# to the compiler, so they get no pin.
COMPILER = re.compile(r"(^|of |, )(compiler/[a-z]+\.kite|the joined compiler)")


def is_compiler(label):
    """Whether an input with this label is one of the compiler's own sources, or comes from one."""
    return bool(COMPILER.search(label))


def digest(data):
    return hashlib.sha256(data).hexdigest()[:16]


NUMBERED = re.compile(r"\d+\.kite")


def _words(args, cwd):
    """Pairs of (path, word), longest first. The full path of an input that the tools named by its position becomes
    <input>, and the folder of every input becomes <folder>. Then the checkout becomes <root>. An input with another
    name keeps it, so that its escaped spelling in the output stays in the pin."""
    pairs = {}
    for arg in args:
        if isinstance(arg, str) and ("/" in arg or arg.endswith(".kite")):
            path = os.path.normpath(os.path.join(cwd or os.getcwd(), arg))
            if NUMBERED.fullmatch(os.path.basename(path)):
                pairs.setdefault(path, "<input>")
            if len(os.path.dirname(path)) > 4 and os.path.dirname(path) != ROOT:
                pairs.setdefault(os.path.dirname(path), "<folder>")
    pairs.setdefault(ROOT, "<root>")
    return sorted(pairs.items(), key=lambda pair: len(pair[0]), reverse=True)


def _replace(value, pairs):
    if isinstance(value, bytes):
        for path, word in pairs:
            value = value.replace(path.encode(), word.encode())
    elif isinstance(value, str):
        for path, word in pairs:
            value = value.replace(path, word)
    return value


def key(args, cwd=None, contents=None):
    """The key of a command: its words, where each file is the digest of its bytes and its name. A name that is
    only a number, which the tools give inputs by their position, is left out. `contents` gives the bytes of a
    file that the command changes, as they were before it ran."""
    hashed = hashlib.sha256()
    for arg in args:
        path = os.path.join(cwd or os.getcwd(), arg)
        name = os.path.basename(path)
        name = b"" if NUMBERED.fullmatch(name) else name.encode(errors="surrogateescape")
        if contents is not None and os.path.normpath(path) == os.path.normpath(contents[0]):
            word = b"file:" + digest(contents[1]).encode() + b":" + name
        elif os.path.isfile(path):
            with open(path, "rb") as file:
                word = b"file:" + digest(file.read()).encode() + b":" + name
        else:
            word = arg.replace(ROOT, "<root>").encode()
        hashed.update(len(word).to_bytes(8, "little") + word)
    return hashed.hexdigest()[:16]


def normalized(result, args, cwd=None):
    """The result, with the paths in it replaced by words."""
    pairs = _words(args, cwd)
    return tuple(_replace(part, pairs) for part in result)


def summed(result):
    """The digest of a result: bytes, strings and numbers, each with its length."""
    hashed = hashlib.sha256()
    for part in result:
        data = part if isinstance(part, bytes) else str(part).encode()
        hashed.update(len(data).to_bytes(8, "little") + data)
    return hashed.hexdigest()[:16]


def shown(label):
    """A label on one line of ASCII, at most 72 characters."""
    text = ascii(label)[1:-1] if not label.isascii() or not label.isprintable() else label
    return text if len(text) <= 72 else text[:69] + "..."


def run_reference(run, args, cwd=None):
    """The reference's result for the arguments, or None when there is no reference."""
    if not REFERENCE:
        return None
    return run(REFERENCE, *args) if cwd is None else run(REFERENCE, *args, cwd=cwd)


class Pins:
    """The pins of one group, in fixtures/pins/<tool>/<name>.txt."""

    def __init__(self, tool, name):
        self.tool, self.name = tool, name
        self.path = os.path.join(FOLDER, tool, f"{name}.txt")
        self.lock = threading.Lock()
        self.pinned = {}
        self.labels = {}
        self.seen, self.unpinned, self.written = 0, 0, {}
        self.missing, self.wrong = [], []
        self.kept = None
        if MODE == "check":
            if not os.path.isfile(self.path):
                sys.exit(f"{os.path.relpath(self.path, ROOT)} doesn't exist. {self.advice()}")
            with open(self.path) as file:
                for line in file:
                    if line.startswith("#") or not line.strip():
                        continue
                    found, pin, label = (line.rstrip("\n").split(" ", 2) + [""])[:3]
                    self.pinned[found] = pin
                    self.labels[label] = found

    def advice(self):
        return (
            f"If the change to the output is on purpose, run KITE_PINS=record ./bootstrap-check.sh with the part that runs "
            f"{self.tool} {self.name}, and commit fixtures/pins. To see what changed, build kite from the last commit with "
            "tools/kite-at.sh HEAD build/kite-head and run the part again with KITE_REFERENCE=build/kite-head")

    def check(self, label, args, result, cwd=None, pinned=True, contents=None):
        """Checks a result against its pin, or records it. `result` is the driver's, or the reference's where the tool
        has already found them the same. An input with `pinned` false gets no pin."""
        if MODE == "off":
            return
        if not pinned:
            with self.lock:
                self.unpinned += 1
            return
        found = key(args, cwd, contents)
        pin = summed(normalized(result, args, cwd))
        with self.lock:
            self.seen += 1
            if MODE == "record":
                # Inputs that are the same keep the label that sorts first, whatever order the threads ran in.
                if found not in self.written or natural(shown(label)) < natural(self.written[found][1]):
                    self.written[found] = (pin, shown(label))
                return
            wanted = self.pinned.get(found)
            if wanted == pin:
                return
            problem = (label, wanted, pin, self.keep(len(self.missing) + len(self.wrong), args, cwd, result, contents))
            (self.wrong if wanted else self.missing).append(problem)

    def keep(self, number, args, cwd, result, contents):
        """Saves the input and the output of one of the first five problems, and says where."""
        if number >= 5:
            return ""
        self.kept = self.kept or tempfile.mkdtemp(prefix=f"pins-{self.tool}-{self.name}-")
        folder = os.path.join(self.kept, str(number + 1))
        os.makedirs(folder)
        for arg in args:
            path = os.path.join(cwd or os.getcwd(), arg)
            if os.path.isfile(path) or (contents and os.path.normpath(path) == os.path.normpath(contents[0])):
                with open(os.path.join(folder, "input.kite"), "wb") as copy:
                    if contents and os.path.normpath(path) == os.path.normpath(contents[0]):
                        copy.write(contents[1])
                    else:
                        with open(path, "rb") as source:
                            copy.write(source.read())
                break
        for name, part in zip(("stdout", "stderr", "status") if len(result) == 3 else ("file", "stdout", "stderr", "status"), result):
            with open(os.path.join(folder, name), "wb") as out:
                out.write(part if isinstance(part, bytes) else str(part).encode())
        return f" Its input and output are in {folder}."

    def finish(self):
        """Writes the pins in record mode, or fails if one didn't match."""
        if MODE == "record":
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            lines = sorted(self.written.items(), key=lambda item: (natural(item[1][1]), item[0]))
            fd, temporary = tempfile.mkstemp(dir=os.path.dirname(self.path))
            with os.fdopen(fd, "w") as file:
                file.write(
                    f"# The pins of {self.tool}.py {self.name}: the key of each input, the digest of its output and a label.\n"
                    "# KITE_PINS=record ./bootstrap-check.sh writes this file. See tools/pins.py.\n")
                for found, (pin, label) in lines:
                    file.write(f"{found} {pin} {label}\n")
            os.chmod(temporary, 0o644)
            os.replace(temporary, self.path)
            return
        if not (self.missing or self.wrong):
            return
        where = os.path.relpath(self.path, ROOT)
        for label, wanted, pin, kept in (self.wrong + self.missing)[:5]:
            if wanted:
                print(f"{label}: the output's digest is {pin}, and its pin in {where} is {wanted}.{kept}")
            else:
                print(f"{label}: no pin in {where} has this input.{kept}")
        sys.exit(
            f"{len(self.wrong)} of {self.seen} outputs differ from their pins, and {len(self.missing)} inputs have none. "
            f"{self.advice()}")

    def note(self):
        """What the pins did, for the end of the summary line."""
        if MODE == "off":
            return ""
        if MODE == "record":
            return f"; recorded {len(self.written)} pins"
        unpinned = f", and {self.unpinned} that change with the compiler or with the files have none" if self.unpinned else ""
        return f"; {self.seen} outputs match their pins{unpinned}"


def natural(text):
    """A key that sorts the numbers in a label by their value."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part) for part in re.split(r"(\d+)", text)]


OPENED = {}


def of(name):
    """The pins of a group of the tool that runs, which is the name of the script."""
    tool = os.path.basename(sys.argv[0]).removesuffix(".py")
    if (tool, name) not in OPENED:
        OPENED[tool, name] = Pins(tool, name)
    return OPENED[tool, name]


def finish():
    """Ends every group that opened pins. Returns the notes for the summary line."""
    notes = ""
    for pins in OPENED.values():
        pins.finish()
        notes += pins.note()
    return notes
