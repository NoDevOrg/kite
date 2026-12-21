"""The messages that a part of the compiler in Kite can give, read from its source, so that a tool can show that its
cases reach each one.

A message is the argument of a call such as `parse_fail(p, i, "expected a name but found " + parse_describe(t))`.
Each string literal in it is text that the message has to contain, and each other term is a hole. A variable that
a `let` on one line in the same function makes stands for that line's value. A message with no literal at all is
made elsewhere, and the census can only count it.
"""

import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STRING = re.compile(r'"((?:[^"\\\n]|\\.)*)"')
ESCAPES = {"n": "\n", "t": "\t", '"': '"', "\\": "\\"}


def code(name):
    """The source of a part, with its comments blanked out and its lines kept."""
    with open(os.path.join(ROOT, "compiler", f"{name}.kite")) as file:
        text = file.read()
    lines = []
    for line in text.split("\n"):
        at, kept = 0, ""
        while (comment := line.find("//", at)) >= 0:
            literal = STRING.search(line, at)
            if literal and literal.start() < comment:
                kept, at = line[: literal.end()], literal.end()
                continue
            line = line[:comment]
            break
        lines.append(line if kept == "" or len(line) >= len(kept) else kept)
    return "\n".join(lines)


def _scan(text, start, stop):
    """Splits text[start:] at the top-level characters in `stop` until a bracket closes. Returns the pieces and
    where the bracket closed."""
    depth, at, pieces = 0, start, []
    i = start
    while i < len(text):
        if text[i] == '"':
            i = STRING.match(text, i).end()
            continue
        if text[i] in "([{":
            depth += 1
        elif text[i] in ")]}":
            if depth == 0:
                pieces.append(text[at:i])
                return pieces, i
            depth -= 1
        elif text[i] in stop and depth == 0:
            pieces.append(text[at:i])
            at = i + 1
        i += 1
    pieces.append(text[at:])
    return pieces, i


def _decoded(literal):
    return re.sub(r"\\(.)", lambda m: ESCAPES.get(m[1], m[1]), literal)


def pattern(expression, lets=None):
    """The regular expression of the messages that an expression can give, or None if it has no literal."""
    expression = expression.strip()
    if lets and expression in lets:
        return pattern(lets[expression])
    if re.match(r"(if|match)\b", expression):
        return None
    terms, _ = _scan(expression, 0, "+")
    parts, literal = [], False
    for term in terms:
        found = STRING.fullmatch(term.strip())
        if found:
            parts.append(re.escape(_decoded(found[1])))
            literal = True
        elif not parts or parts[-1] != ".*":
            parts.append(".*")
    return re.compile("".join(parts), re.S) if literal else None


def calls(name, functions, argument=-1):
    """For each call of one of `functions` in a part: its label, the function it is in and the number of the call
    there, and the pattern of the argument, or None."""
    text = code(name)
    found, seen = [], {}
    starts = [(m.start(), m[1]) for m in re.finditer(r"(?m)^fn (\w+)", text)]
    called = re.compile(r"(?<![\w.])(" + "|".join(map(re.escape, functions)) + r")\(")
    for match in called.finditer(text):
        if text[: match.start()].rstrip().endswith("fn"):
            continue
        inside = max(((start, function) for start, function in starts if start < match.start()), default=(0, ""))
        body = text[inside[0]: match.start()]
        lets = {m[1]: m[2] for m in re.finditer(r"(?m)^\s*let (\w+) = (.*)$", body)}
        arguments, closed = _scan(text, match.end(), ",")
        if text[closed + 1:].lstrip().startswith("->") or all(re.fullmatch(r"\s*[A-Z][\w<>, ]*\s*", a) for a in arguments):
            continue
        if len(arguments) <= (argument if argument >= 0 else -argument - 1):
            continue
        key = (inside[1], match[1])
        seen[key] = seen.get(key, 0) + 1
        found.append((f"{inside[1]} {match[1]} {seen[key]}", pattern(arguments[argument], lets)))
    return found


def _expression(text, start):
    """The expression that starts at `start` and goes on over a line only after a `+`."""
    depth, i = 0, start
    while i < len(text):
        if text[i] == '"':
            i = STRING.match(text, i).end()
            continue
        if text[i] in "([{":
            depth += 1
        elif text[i] in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif text[i] == "\n" and depth == 0 and not text[start:i].rstrip().endswith("+") and not text[i:].lstrip().startswith("+"):
            break
        i += 1
    return text[start:i]


def _arm(expression):
    """Whether an expression is a match arm: a `->` outside brackets before any string literal."""
    depth, i = 0, 0
    while i < len(expression) and expression[i] != '"':
        if expression[i] in "([{":
            depth += 1
        elif expression[i] in ")]}":
            depth -= 1
        elif expression.startswith("->", i) and depth == 0:
            return True
        i += 1
    return False


def made(name, functions):
    """The messages that functions of a part make and return for a caller to pass on: each expression with a
    string literal that starts a line, or follows `{`, `->` or `return`, in their bodies."""
    text = code(name)
    found = []
    for function in functions:
        start = re.search(rf"(?m)^fn {function}\(", text).start()
        end = re.search(r"(?m)^\}", text[start:]).end() + start
        body = text[text.index("{", text.index(")", start)) + 1:end - 1]
        number = 0
        literals = [m.span() for m in STRING.finditer(body)]
        starts = set()
        for at in re.finditer(r"(?m)(?:\{|->|\breturn|^)\s*", body):
            if any(a < at.start() < b for a, b in literals) or body[: at.start()].rstrip()[-1:] in ("(", ",", "+"):
                continue
            starts.add(at.end())
        for start in sorted(starts):
            expression = _expression(body, start)
            if not re.match(r"[\w\"]", expression) or re.match(r"(if|match|let|var|for|while)\b", expression) or _arm(expression):
                continue
            shape = pattern(expression)
            if shape is None or not shape.pattern.replace(".*", ""):
                continue
            number += 1
            found.append((f"{function} message {number}", shape))
    return found


def missing(census, messages, unreachable=()):
    """The labels whose pattern no message has, and those that `unreachable` names without need. `unreachable`
    holds prefixes of labels."""
    messages = [m.decode(errors="replace") if isinstance(m, bytes) else m for m in messages]
    known, used = [], set()
    for label, shape in census:
        reason = next((prefix for prefix in unreachable if label.startswith(prefix)), None)
        if reason:
            used.add(reason)
            continue
        if shape is not None and not any(shape.search(message) for message in messages):
            known.append(label)
    return known, sorted(set(unreachable) - used)


def summary(census, part):
    """How many places write their message, and how many pass on one made elsewhere."""
    made = sum(shape is None for _, shape in census)
    return f"{len(census) - made} places in compiler/{part}.kite that write their message, and {made} that pass one on from elsewhere"
