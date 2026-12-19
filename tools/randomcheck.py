"""Differential test of compiled programs on random input.

Writes a kite file of random functions and a random app core, with tests that print what they
return. Runs it with `kite test` and as a compiled program under the address and undefined
behavior sanitizers, and compares the two JSON reports. Most of the tests fail, since a bare
`expect` fails and prints its value. Both sides have to fail with the same text.

usage: python3 tools/randomcheck.py <out.kite> [functions] [seed]

The same arguments always give the same file. The programs avoid what the two are known to
disagree on: step and memory budgets, and text that isn't ASCII.
"""

import json
import os
import random
import subprocess
import sys

ROOT = __file__.rsplit("/tools/", 1)[0]
KITE = f"{ROOT}/.build/release/kite"

INT, BOOL, STR, INTS, STRS, PAIR, OPT = "Int", "Bool", "String", "List<Int>", "List<String>", "(Int, String)", "Option<Int>"
TYPES = [INT, INT, INT, BOOL, STR, INTS, INTS, STRS, PAIR, OPT]
EDGES = ["9223372036854775807", "(0 - 9223372036854775807 - 1)"]
# How many steps one call may take, so that no test gets near the interpreter's budget.
MAX_COST = 20_000


class Function:
    def __init__(self, name, params, result, cost):
        self.name, self.params, self.result, self.cost = name, params, result, cost


class Generator:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.functions = []
        self.names = 0
        # Turns the value of an early return into what the function has to return.
        self.returned = "{}"
        self.leaves_early = 1

    def pick(self, *options):
        return self.rng.choice(options)

    def chance(self, p):
        return self.rng.random() < p

    def fresh(self):
        self.names += 1
        return f"v{self.names}"

    # MARK: Expressions. `scope` maps a name to (type, is a var this function may assign).

    def literal(self, t):
        r = self.rng
        if t == INT:
            return r.choice(EDGES) if self.chance(0.03) else str(r.randint(-9, 20))
        if t == BOOL:
            return self.pick("true", "false")
        if t == STR:
            return json.dumps("".join(r.choice("ab Z9,\"\\\n") for _ in range(r.randint(0, 4))))
        if t == INTS:
            return "[" + ", ".join(self.literal(INT) for _ in range(r.randint(0, 4))) + "]"
        if t == STRS:
            return "[" + ", ".join(self.literal(STR) for _ in range(r.randint(0, 3))) + "]"
        if t == PAIR:
            return f"({self.literal(INT)}, {self.literal(STR)})"
        return self.pick("none", f"some({self.literal(INT)})")

    def expr(self, t, scope, depth):
        # Now and then a value of another type, so that the messages for wrong types show up.
        if self.chance(0.008):
            t = self.rng.choice(TYPES)
        self.cost += self.weight
        known = [n for n, (kind, _) in scope.items() if kind == t]
        if known and self.chance(0.45 if depth else 0.8):
            return self.rng.choice(known)
        if depth <= 0:
            return self.literal(t)
        calls = [f for f in self.functions if f.result == t and self.cost + f.cost * self.weight < MAX_COST]
        if calls and self.chance(0.15):
            f = self.rng.choice(calls)
            self.cost += f.cost * self.weight
            return f"{f.name}({', '.join(self.expr(p, scope, depth - 1) for p in f.params)})"
        if self.chance(0.12):
            return self.conditional(t, scope, depth)
        return self.rng.choice(self.shapes(t))(scope, depth - 1)

    def indexed(self, scope, depth, use):
        """Calls `use` with a list and an index. Most indexes are in range, since a trap hides
        whatever the test would have done after it."""
        items, index = self.expr(INTS, scope, depth), self.expr(INT, scope, depth)
        if self.chance(0.06):
            return use(f"({items})", index)
        name = self.fresh()
        return f"{{ let {name} = {items} + [{self.literal(INT)}]\n {use(name, f'abs({index} % 9) % {name}.count')} }}"

    def conditional(self, t, scope, depth):
        kind = self.rng.randrange(4)
        a, b = (lambda s=scope: self.expr(t, s, depth - 1)), (lambda: self.expr(t, scope, depth - 1))
        if kind == 0:
            return f"(if {self.expr(BOOL, scope, depth - 1)} {{ {a()} }} else {{ {b()} }})"
        name = self.fresh()
        inner = {**scope, name: (INT, False)}
        if kind == 1:
            return f"(if let some({name}) = {self.expr(OPT, scope, depth - 1)} {{ {a(inner)} }} else {{ {b()} }})"
        if kind == 2:
            return f"(match {self.expr(OPT, scope, depth - 1)} {{ some({name}) -> {a(inner)}, none -> {b()} }})"
        return f"(match {self.expr(INT, scope, depth - 1)} {{ 0 -> {b()}, {name} -> {a(inner)} }})"

    def function(self, params, result, scope, depth):
        """A lambda. It can read every name around it and assign none of them. Its body runs
        once per item of a list, so it counts for more."""
        names = [self.fresh() for _ in params]
        inner = {n: (t, False) for n, (t, _) in scope.items()}
        inner.update({n: (t, False) for n, t in zip(names, params)})
        self.weight *= 6
        body = self.expr(result, inner, depth)
        if self.chance(0.2):
            name = self.fresh()
            body = f"{{ let {name} = {body}\n {name} }}"
        self.weight //= 6
        return (names[0] if len(names) == 1 else "(" + ", ".join(names) + ")") + " -> " + body

    def shapes(self, t):
        e, f = self.expr, self.function
        if t == INT:
            return [
                lambda s, d: f"({e(INT, s, d)} {self.pick('+', '-', '*', '/', '%')} {e(INT, s, d)})",
                lambda s, d: f"({e(INT, s, d)} {self.pick('+', '-', '*')} {e(INT, s, d)})",
                lambda s, d: f"{self.pick('min', 'max')}({e(INT, s, d)}, {e(INT, s, d)})",
                lambda s, d: f"abs({e(INT, s, d)})",
                lambda s, d: f"({e(self.pick(INTS, STRS, STR), s, d)}).count",
                lambda s, d: self.indexed(s, d, lambda xs, i: f"{xs}[{i}]"),
                lambda s, d: f"({e(INTS, s, d)}).sum()",
                lambda s, d: f"({e(INTS, s, d)}).fold({e(INT, s, d)}, {f([INT, INT], INT, s, d)})",
                lambda s, d: f"({e(OPT, s, d)}).or({e(INT, s, d)})",
                lambda s, d: f"({e(PAIR, s, d)}).0",
            ]
        if t == BOOL:
            return [
                lambda s, d: f"({e(INT, s, d)} {self.pick('<', '>', '<=', '>=', '==', '!=')} {e(INT, s, d)})",
                lambda s, d: f"({e(STR, s, d)} {self.pick('<', '>=', '==')} {e(STR, s, d)})",
                lambda s, d: f"({e(BOOL, s, d)} {self.pick('&&', '||')} {e(BOOL, s, d)})",
                lambda s, d: f"!({e(BOOL, s, d)})",
                lambda s, d: f"(({e(INTS, s, d)}) == ({e(INTS, s, d)}))",
                lambda s, d: f"({e(INTS, s, d)}).contains({e(INT, s, d)})",
                lambda s, d: f"({e(INTS, s, d)}).{self.pick('any', 'all')}({f([INT], BOOL, s, d)})",
                lambda s, d: f"({e(STR, s, d)}).is_alnum()",
            ]
        if t == STR:
            return [
                lambda s, d: f"({e(STR, s, d)} + {e(STR, s, d)})",
                lambda s, d: f"({e(INT, s, d)}).to_string()",
                lambda s, d: f"({e(STRS, s, d)}).join({e(STR, s, d)})",
                lambda s, d: f"({e(STR, s, d)}).slice({e(INT, s, d)}, {e(INT, s, d)})",
                lambda s, d: f"({e(STR, s, d)}).lower()",
                lambda s, d: f"({e(PAIR, s, d)}).1",
                # Bytes that print, then control bytes below a carriage return and, for a trap, negative Ints.
                lambda s, d: f"({e(INTS, s, d)}).map({(a := self.fresh())} -> 32 + abs({a} % 95)).decode_utf8()",
                lambda s, d: f"({e(INTS, s, d)}).map({(a := self.fresh())} -> {a} % 13).decode_utf8()",
            ]
        if t == INTS:
            return [
                lambda s, d: f"({e(INTS, s, d)}).map({f([INT], INT, s, d)})",
                lambda s, d: f"({e(INTS, s, d)}).filter({f([INT], BOOL, s, d)})",
                lambda s, d: f"({e(INTS, s, d)}).{self.pick('sort', 'reverse', 'drop_last')}()",
                lambda s, d: f"({e(INTS, s, d)}).sort_by({f([INT], self.pick(INT, STR, PAIR), s, d)})",
                lambda s, d: f"({e(INTS, s, d)}).append({e(INT, s, d)})",
                lambda s, d: self.indexed(s, d, lambda xs, i: f"{xs}.set({i}, {e(INT, s, d)})"),
                lambda s, d: f"({e(INTS, s, d)}).slice({e(INT, s, d)}, {e(INT, s, d)})",
                lambda s, d: f"({e(INTS, s, d)} + {self.literal(INTS)})",
                lambda s, d: f"({e(STR, s, d)}).bytes()",
                lambda s, d: f"range(0, min(6, {e(INT, s, d)}))",
                lambda s, d: f"({e(INTS, s, d)}).fold(set(), ({(a := self.fresh())}, {(b := self.fresh())}) -> {a}.add({b})).items()",
            ]
        if t == STRS:
            return [
                lambda s, d: f"({e(STR, s, d)}).chars()",
                lambda s, d: f"({e(INTS, s, d)}).map({f([INT], STR, s, d)})",
                lambda s, d: f"({e(STRS, s, d)}).sort()",
                lambda s, d: f"({e(STRS, s, d)}).append({e(STR, s, d)})",
            ]
        if t == PAIR:
            return [lambda s, d: f"({e(INT, s, d)}, {e(STR, s, d)})"]
        return [
            lambda s, d: f"({e(INTS, s, d)}).at({e(INT, s, d)})",
            lambda s, d: f"({e(INTS, s, d)}).{self.pick('first', 'last')}()",
            lambda s, d: f"({e(STR, s, d)}).to_int()",
            lambda s, d: f"some({e(INT, s, d)})",
            lambda s, d: f"dict().set({e(STR, s, d)}, {e(INT, s, d)}).get({e(STR, s, d)})",
        ]

    # MARK: Statements

    def block(self, scope, depth, result, in_loop, indent):
        """Statements that share `scope`, which it changes as it declares names."""
        lines = []
        for _ in range(self.rng.randint(1, 4)):
            lines += self.statement(scope, depth, result, in_loop, indent)
        return lines

    def statement(self, scope, depth, result, in_loop, indent):
        pad = "  " * indent
        variables = [n for n, (_, is_var) in scope.items() if is_var]
        kind = self.rng.random()
        if kind < 0.3 or not variables:
            t = self.rng.choice(TYPES)
            # Declaring a name again hides the old one, also for lambdas made earlier.
            name = self.rng.choice(list(scope)) if scope and self.chance(0.15) else self.fresh()
            value = self.expr(t, scope, 2)
            is_var = self.chance(0.6)
            scope[name] = (t, is_var)
            return [f"{pad}{'var' if is_var else 'let'} {name} = {value}"]
        if kind < 0.55:
            return [pad + self.assignment(self.rng.choice(variables), scope)]
        if kind < 0.6:
            values, numbers = self.fresh(), self.fresh()
            # A list of lambdas that read vars which later statements change.
            made = f"{pad}let {values} = [{self.function([INT], INT, scope, 1)}, {self.function([INT], INT, scope, 1)}]"
            for n in variables:
                if scope[n][0] == INT:
                    made += f"\n{pad}{n} = {self.expr(INT, scope, 1)}"
            argument = self.expr(INT, scope, 1)
            scope[numbers] = (INTS, False)
            return [made, f"{pad}let {numbers} = {values}.map({(g := self.fresh())} -> {g}({argument}))"]
        if kind < 0.65 and in_loop:
            return [f"{pad}if {self.expr(BOOL, scope, 1)} {{ {self.pick('break', 'continue')} }}"]
        if kind < 0.7 and self.chance(self.leaves_early):
            return [f"{pad}if {self.expr(BOOL, scope, 1)} {{ return {self.returned.format(self.expr(result, scope, 2))} }}"]
        if kind < 0.73 and result == OPT:
            name = self.fresh()
            line = f"{pad}let {name} = {self.literal(INT)} + {self.expr(OPT, scope, 2)}?"
            scope[name] = (INT, False)
            return [line]
        if depth <= 0:
            return [pad + self.assignment(self.rng.choice(variables), scope)]
        if kind < 0.85:
            head = f"{pad}if {self.expr(BOOL, scope, 2)} {{"
            first = self.block(dict(scope), depth - 1, result, in_loop, indent + 1)
            second = self.block(dict(scope), depth - 1, result, in_loop, indent + 1)
            return [head, *first, f"{pad}}} else {{", *second, f"{pad}}}"]
        self.weight *= 6
        inner = dict(scope)
        if self.chance(0.6):
            item, index = self.fresh(), self.fresh()
            items = f"({self.expr(INTS, scope, 1)}).slice(0, 6).enumerated()"
            inner[item], inner[index] = (INT, False), (INT, False)
            body = self.block(inner, depth - 1, result, True, indent + 1)
            out = [f"{pad}for ({index}, {item}) in {items} {{", *body, f"{pad}}}"]
        else:
            counter = self.fresh()
            # Sometimes the cap is too low, which is a trap.
            cap = 6 if self.chance(0.9) else 2
            body = self.block(inner, depth - 1, result, True, indent + 1)
            out = [
                f"{pad}var {counter} = 0",
                f"{pad}while {counter} < {self.rng.randint(0, 5)}, max {cap} {{",
                f"{pad}  {counter} = {counter} + 1",
                *body,
                f"{pad}}}",
            ]
        self.weight //= 6
        return out

    def position(self, name, scope):
        """An index into the list `name`, which is in range unless the list is empty."""
        index = self.expr(INT, scope, 0)
        return index if self.chance(0.06) else f"abs({index} % 9) % max(1, {name}.count)"

    def assignment(self, name, scope):
        t = scope[name][0]
        if t == INTS:
            return self.rng.choice([
                lambda: f"{name} = {name}.append({self.expr(INT, scope, 1)})",
                lambda: f"{name} = {name}.set({self.position(name, scope)}, {self.expr(INT, scope, 1)})",
                lambda: f"{name} = {name}.drop_last()",
                lambda: f"{name}[{self.position(name, scope)}] = {self.expr(INT, scope, 1)}",
                lambda: f"{name} = {self.expr(INTS, scope, 2)}",
            ])()
        if t == STR:
            # Built from scratch each time, because adding a String to itself in a loop doubles it.
            return f"{name} = ({self.expr(STR, scope, 1)}).slice(0, 9)"
        if t == STRS:
            return f"{name} = {name}.append({self.expr(STR, scope, 1)}).slice(0, 9)"
        return f"{name} = {self.expr(t, scope, 2)}"

    def declare_function(self, i):
        params = [self.rng.choice(TYPES) for _ in range(self.rng.randint(0, 3))]
        result = self.rng.choice(TYPES)
        names = [self.fresh() for _ in params]
        scope = {n: (t, False) for n, t in zip(names, params)}
        self.cost, self.weight = 0, 1
        body = self.block(scope, 2, result, False, 1)
        body.append("  " + self.expr(result, scope, 2))
        listed = ", ".join(f"{n}: {t}" for n, t in zip(names, params))
        made = Function(f"f{i}", params, result, self.cost + 10)
        self.functions.append(made)
        return f"fn {made.name}({listed}) -> {result} {{\n" + "\n".join(body) + "\n}"

    def function_test(self, f, i):
        arguments = ", ".join(self.literal(p) for p in f.params)
        return f'test "{f.name} {i}" {{ expect {f.name}({arguments}) }}'

    def sort_test(self, i):
        """Sorts Ints with a few Strings among them. The error names the first pair the sort
        compares that doesn't, so it shows the order of the comparisons."""
        r = self.rng
        size = r.choice([r.randint(2, 12), r.randint(13, 70), r.randint(71, 200)])
        items = [r.randint(0, size * 2) for _ in range(size)]
        turn = r.randint(0, size)
        items = self.pick(items, sorted(items), sorted(items)[::-1], sorted(items[:turn]) + sorted(items[turn:])[::-1])
        for _ in range(r.randint(1, 3)):
            items[r.randrange(size)] = '"s"'
        return f'test "sort {i}" {{ [{", ".join(map(str, items))}].sort() }}'

    # MARK: An app core. The field names are also names of host methods, and `get` is a case.

    FIELDS = {"n": INT, "state": INTS, "send": STR, "get": OPT}
    # Every case but `tick` carries one value, so `on:` can name it.
    ACTIONS = {"tick": None, "count": INT, "rename": STR, "answered": INTS, "get": PAIR}

    def effect(self, answer):
        """An effect without its closing parenthesis, and the case that gets the answer."""
        url = self.pick('"/a"', '"/b"')
        if self.chance(0.5):
            return f"http.get({url}", answer
        return f"http.post({url}, {self.literal(self.rng.choice(TYPES))}", answer

    def core(self):
        """The core, and the effects each action asks for when its update gets to the end."""
        fields = ", ".join(f"{n}: {t}" for n, t in self.FIELDS.items())
        cases = ", ".join(n + (f"({t})" if t else "") for n, t in self.ACTIONS.items())
        out = [f"type State {{ {fields} }}", f"enum Action {{ {cases} }}"]
        out += ["fn update(s: State, action: Action) -> Next<State, Action> {", "  match action {"]
        effects = {}
        # An update that returns early asks for no effects, so a test that expects them stops.
        self.returned, self.leaves_early = "s.with(n: {})", 0.15
        for name, payload in self.ACTIONS.items():
            self.cost, self.weight = 0, 1
            scope = {"n": (INT, False), "xs": (INTS, False)}
            if payload:
                scope["sent"] = (payload, False)
            out += [f"    {name}{'(sent)' if payload else ''} -> {{", "      let n = s.n", "      let xs = s.state"]
            out += self.block(scope, 1, INT, False, 3)
            changed = [f for f in self.FIELDS if self.chance(0.4)]
            result = "s.with(" + ", ".join(f"{f}: {self.expr(self.FIELDS[f], scope, 2)}" for f in changed) + ")"
            answers = [n for n, t in self.ACTIONS.items() if t]
            asked = [
                self.effect(self.rng.choice(answers) if self.chance(0.6) else None)
                for _ in range(self.pick(0, 1, 1, 2, 3))
            ]
            effects[name] = asked
            if asked:
                shown = [text + (f", on: {on}" if on else "") + ")" for text, on in asked]
                result += f".then({', '.join(shown)})"
            out += ["      " + result, "    }"]
        self.returned, self.leaves_early = "{}", 1
        return "\n".join(out + ["  }", "}"]), effects

    def app_test(self, effects, i):
        """Drives the app along what it would do if no update failed or returned early. When one
        did, the test goes wrong from there on, and has to go wrong the same way in both."""
        self.cost, self.weight = 0, 1
        lines = [f'test "app {i}" {{', '  let app = start(State { n: 1, state: [1, 2], send: "s", get: none })']
        waiting, answered = [], []
        for _ in range(self.rng.randint(2, 12)):
            kind = self.rng.random()
            if kind < 0.03:
                text, on = self.effect(self.pick(None, "count"))
                lines.append(f"  app.expect_effect({text}{f', on: {on}' if on else ''}))")
            elif kind < 0.06:
                lines.append(f"  app.respond({self.literal(INT)})")
            elif kind < 0.09:
                reason = self.pick("failed", "overflow", "out of range", "by zero", "nothing like this")
                lines.append(f'  app.expect_failure("{reason}")')
            elif kind < 0.5 and waiting:
                text, on = waiting.pop(0)
                lines.append(f"  app.expect_effect({text}{f', on: {on}' if on and self.chance(0.4) else ''}))")
                if on:
                    answered.append(on)
            elif kind < 0.7 and answered:
                name = answered.pop(0)
                lines.append(f"  app.respond({self.expr(self.ACTIONS[name], {}, 1)})")
                waiting += effects[name]
            else:
                name, payload = self.rng.choice(list(self.ACTIONS.items()))
                argument = f"({self.expr(payload, {}, 1)})" if payload else ""
                lines.append(f"  app.send({name}{argument})")
                waiting += effects[name]
        # Often, see to everything that should be waiting, so the checks at the end can pass.
        if self.chance(0.6):
            while waiting or answered:
                if waiting:
                    text, on = waiting.pop(0)
                    lines.append(f"  app.expect_effect({text}))")
                    if on:
                        answered.append(on)
                if answered and len(lines) < 40:
                    name = answered.pop(0)
                    lines.append(f"  app.respond({self.expr(self.ACTIONS[name], {}, 1)})")
                    waiting += effects[name]
                elif not waiting:
                    break
        if self.chance(0.4):
            lines.append("  expect app.state")
        return "\n".join(lines + ["}"])

    def program(self, count):
        out = [self.declare_function(i) for i in range(count)]
        tests = [self.function_test(f, i) for f in self.functions for i in range(3)]
        core, effects = self.core()
        tests += [self.app_test(effects, i) for i in range(count)]
        tests += [self.sort_test(i) for i in range(count)]
        return "\n\n".join(out + [core] + tests) + "\n", len(tests)

    def functions_only(self, count):
        """A program without an app core, which the interpreter in Kite doesn't run yet."""
        out = [self.declare_function(i) for i in range(count)]
        tests = [self.function_test(f, i) for f in self.functions for i in range(3)] + [self.sort_test(i) for i in range(count)]
        return "\n\n".join(out + tests) + "\n", len(tests)


def report(command, name):
    """Runs a command that prints a JSON report, and returns its failures and pass count."""
    environment = {**os.environ, "ASAN_OPTIONS": "detect_leaks=0"}
    done = subprocess.run(command, capture_output=True, text=True, env=environment)
    if done.stderr or done.returncode not in (0, 1):
        sys.exit(f"{name} exited with {done.returncode}\n{done.stderr[:4000]}")
    try:
        read = json.loads(done.stdout)
        failures = {f["test"]: (f["line"], f["col"], f["message"]) for f in read["failures"]}
        passed = read["passed"]
    except (ValueError, TypeError):
        sys.exit(f"{name} didn't print a report:\n{done.stdout[:2000]}")
    if done.returncode != (1 if failures else 0):
        sys.exit(f"{name} exited with {done.returncode} after {len(failures)} failures")
    return failures, passed


def main():
    path = os.path.abspath(sys.argv[1])
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 100
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    source, tests = Generator(seed).program(count)
    with open(path, "w") as out:
        out.write(source)

    expected, passed = report([KITE, "test", path, "--json"], "the interpreter")
    code, binary = path + ".c", path + ".bin"
    with open(code, "w") as out:
        subprocess.run([KITE, "emit-program", path], stdout=out, check=True)
    flags = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-O1", "-g", "-pthread", "-fno-sanitize-recover=all"]
    flags += ["-fsanitize=address,undefined", "-I", f"{ROOT}/runtime"]
    # Some linkers warn about the sanitizer's symbols, so clang's output shows only if it fails.
    built = subprocess.run(
        ["clang", *flags, code, f"{ROOT}/runtime/kite.c", "-o", binary], capture_output=True, text=True
    )
    if built.returncode:
        sys.exit(built.stderr[:4000])
    actual, actual_passed = report([binary, "--json"], "the compiled program")

    if passed + len(expected) != tests:
        sys.exit(f"the interpreter ran {passed + len(expected)} tests, not {tests}")
    different = [t for t in {**expected, **actual} if expected.get(t) != actual.get(t)]
    for test in different[:5]:
        print(f"{path}: {test}\n  interpreter: {expected.get(test, 'passed')}\n  compiled:    {actual.get(test, 'passed')}")
    if different or passed != actual_passed:
        sys.exit(f"seed {seed}: {len(different)} of {tests} random tests differ")
    values = sum("has nothing to compare with" in message for _, _, message in expected.values())
    rolled = sum("rolled back" in message for _, _, message in expected.values())
    print(
        f"seed {seed}: {tests} random tests agree. {values} printed a value, {passed} passed, "
        f"{len(expected) - values} failed in some other way, {rolled} of them on a rolled-back update"
    )


if __name__ == "__main__":
    main()
