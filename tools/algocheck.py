"""Differential test for examples/algorithms.kite.

Each problem has a brute-force Python reference and a random input generator. The script
writes the kite solutions plus one kite test per random case into a scratch file, runs
`kite test --quiet` on it, and reports failures per problem.

usage: python3 tools/algocheck.py <out.kite> [cases-per-problem] [seed]

Set ALGO_RUNNER=compiled to compile the file with `kite emit-program` and run that instead. KITE names
another kite than the Swift-built one, CC another C compiler than clang, and CFLAGS more flags for it.
"""

import itertools
import json
import os
import math
import random
import re
import shlex
import subprocess
import sys
from collections import Counter, deque
from functools import lru_cache

ROOT = __file__.rsplit("/tools/", 1)[0]


class Raw:
    """A kite expression written out as-is."""

    def __init__(self, text):
        self.text = text


def kite(v):
    if isinstance(v, Raw):
        return v.text
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return json.dumps(v)
    if isinstance(v, list):
        return "[" + ", ".join(kite(x) for x in v) + "]"
    raise TypeError(v)


def chain(xs):
    text = "nothing"
    for x in reversed(xs):
        text = f"link({x}, {text})"
    return Raw(text)


# Trees are None or (left, value, right).
def tree(t):
    if t is None:
        return Raw("leaf")
    l, v, r = t
    return Raw(f"node({tree(l).text}, {v}, {tree(r).text})")


def random_tree(rng, depth):
    if depth == 0 or rng.random() < 0.25:
        return None
    return (random_tree(rng, depth - 1), rng.randint(-20, 20), random_tree(rng, depth - 1))


def random_bst(rng, lo, hi, depth):
    if depth == 0 or lo > hi or rng.random() < 0.2:
        return None
    v = rng.randint(lo, hi)
    return (random_bst(rng, lo, v - 1, depth - 1), v, random_bst(rng, v + 1, hi, depth - 1))


def nums(rng, lo, hi, n_lo, n_hi):
    return [rng.randint(lo, hi) for _ in range(rng.randint(n_lo, n_hi))]


# MARK: References. Brute force wherever the input size allows it.

def two_sum_case(rng):
    while True:
        xs = nums(rng, -20, 20, 2, 12)
        i, j = sorted(rng.sample(range(len(xs)), 2))
        target = xs[i] + xs[j]
        pairs = [[a, b] for a, b in itertools.combinations(range(len(xs)), 2) if xs[a] + xs[b] == target]
        if len(pairs) == 1:
            return [xs, target], pairs[0]


def max_profit_case(rng):
    p = nums(rng, 0, 50, 1, 12)
    return [p], max([0] + [p[j] - p[i] for i in range(len(p)) for j in range(i + 1, len(p))])


def contains_duplicate_case(rng):
    xs = nums(rng, 0, 15, 0, 10)
    return [xs], len(set(xs)) < len(xs)


def product_except_self_case(rng):
    xs = nums(rng, -3, 3, 2, 8)
    return [xs], [math.prod(xs[:i] + xs[i + 1:]) for i in range(len(xs))]


def max_subarray_case(rng):
    xs = nums(rng, -10, 10, 1, 12)
    return [xs], max(sum(xs[i:j]) for i in range(len(xs)) for j in range(i + 1, len(xs) + 1))


def search_rotated_case(rng):
    xs = sorted(rng.sample(range(-30, 30), rng.randint(1, 12)))
    k = rng.randrange(len(xs))
    xs = xs[k:] + xs[:k]
    target = rng.choice(xs) if rng.random() < 0.6 else rng.randint(-35, 35)
    return [xs, target], xs.index(target) if target in xs else -1


def max_area_case(rng):
    h = nums(rng, 0, 20, 2, 12)
    return [h], max((j - i) * min(h[i], h[j]) for i in range(len(h)) for j in range(i + 1, len(h)))


def three_sum_case(rng):
    xs = nums(rng, -6, 6, 0, 10)
    found = {tuple(sorted(c)) for c in itertools.combinations(xs, 3) if sum(c) == 0}
    return [xs], [list(t) for t in sorted(found)]


def climb_stairs_case(rng):
    n = rng.randint(1, 35)

    @lru_cache(None)
    def ways(k):
        return 1 if k <= 1 else ways(k - 1) + ways(k - 2)

    return [n], ways(n)


def coin_change_case(rng):
    coins = rng.sample(range(1, 12), rng.randint(1, 4))
    amount = rng.randint(0, 40)
    dist = {0: 0}
    queue = deque([0])
    while queue:
        a = queue.popleft()
        for c in coins:
            if a + c <= amount and a + c not in dist:
                dist[a + c] = dist[a] + 1
                queue.append(a + c)
    return [coins, amount], dist.get(amount, -1)


def length_of_lis_case(rng):
    xs = nums(rng, -10, 10, 1, 12)
    best = 0
    for mask in range(1 << len(xs)):
        sub = [xs[i] for i in range(len(xs)) if mask >> i & 1]
        if all(a < b for a, b in zip(sub, sub[1:])):
            best = max(best, len(sub))
    return [xs], best


def lcs_case(rng):
    a = "".join(rng.choice("abc") for _ in range(rng.randint(0, 9)))
    b = "".join(rng.choice("abc") for _ in range(rng.randint(0, 9)))

    @lru_cache(None)
    def go(i, j):
        if i == len(a) or j == len(b):
            return 0
        if a[i] == b[j]:
            return 1 + go(i + 1, j + 1)
        return max(go(i + 1, j), go(i, j + 1))

    return [a, b], go(0, 0)


def rob_case(rng):
    xs = nums(rng, 0, 30, 0, 12)
    best = 0
    for mask in range(1 << len(xs)):
        if mask & (mask >> 1) == 0:
            best = max(best, sum(xs[i] for i in range(len(xs)) if mask >> i & 1))
    return [xs], best


def num_decodings_case(rng):
    s = "".join(rng.choice("0112223456789") for _ in range(rng.randint(1, 10)))

    def go(i):
        if i == len(s):
            return 1
        total = 0
        for size in (1, 2):
            piece = s[i:i + size]
            if len(piece) == size and piece[0] != "0" and 1 <= int(piece) <= 26:
                total += go(i + size)
        return total

    return [s], go(0)


def unique_paths_case(rng):
    m, n = rng.randint(1, 10), rng.randint(1, 10)
    return [m, n], math.comb(m + n - 2, m - 1)


def can_jump_case(rng):
    xs = nums(rng, 0, 3, 1, 12)
    reached, todo = {0}, [0]
    while todo:
        i = todo.pop()
        for j in range(i + 1, min(len(xs), i + xs[i] + 1)):
            if j not in reached:
                reached.add(j)
                todo.append(j)
    return [xs], len(xs) - 1 in reached


def word_break_case(rng):
    words = sorted({"".join(rng.choice("ab") for _ in range(rng.randint(1, 3))) for _ in range(rng.randint(1, 4))})
    s = "".join(rng.choice("ab") for _ in range(rng.randint(1, 10)))

    @lru_cache(None)
    def go(i):
        return i == len(s) or any(s.startswith(w, i) and go(i + len(w)) for w in words)

    return [s, words], go(0)


def num_islands_case(rng):
    rows, cols = rng.randint(1, 6), rng.randint(1, 6)
    grid = [[rng.choice("01") for _ in range(cols)] for _ in range(rows)]
    seen, count = set(), 0
    for r in range(rows):
        for c in range(cols):
            if grid[r][c] == "1" and (r, c) not in seen:
                count += 1
                queue = deque([(r, c)])
                seen.add((r, c))
                while queue:
                    y, x = queue.popleft()
                    for ny, nx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                        if 0 <= ny < rows and 0 <= nx < cols and grid[ny][nx] == "1" and (ny, nx) not in seen:
                            seen.add((ny, nx))
                            queue.append((ny, nx))
    return [grid], count


def can_finish_case(rng):
    n = rng.randint(1, 7)
    pairs = [[a, b] for a in range(n) for b in range(n) if a != b]
    prereqs = rng.sample(pairs, min(len(pairs), rng.randint(0, n + 2)))
    graph = {i: [b for a, b in prereqs if a == i] for i in range(n)}
    state = {}

    def cyclic(v):
        if state.get(v) == "open":
            return True
        if state.get(v) == "done":
            return False
        state[v] = "open"
        if any(cyclic(w) for w in graph[v]):
            return True
        state[v] = "done"
        return False

    return [n, prereqs], not any(cyclic(v) for v in range(n))


def longest_consecutive_case(rng):
    xs = nums(rng, -10, 10, 0, 12)
    present = set(xs)
    best = 0
    for x in present:
        length = 0
        while x + length in present:
            length += 1
        best = max(best, length)
    return [xs], best


def merge_intervals_case(rng):
    ivs = []
    for _ in range(rng.randint(1, 7)):
        a = rng.randint(0, 20)
        ivs.append([a, a + rng.randint(0, 5)])
    merged = []
    for a, b in sorted(ivs):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return [ivs], merged


def erase_overlap_case(rng):
    ivs = []
    for _ in range(rng.randint(0, 9)):
        a = rng.randint(-5, 15)
        ivs.append([a, a + rng.randint(1, 5)])
    best = 0
    for mask in range(1 << len(ivs)):
        chosen = sorted(ivs[i] for i in range(len(ivs)) if mask >> i & 1)
        if all(x[1] <= y[0] for x, y in zip(chosen, chosen[1:])):
            best = max(best, len(chosen))
    return [ivs], len(ivs) - best


def reverse_chain_case(rng):
    xs = nums(rng, 0, 9, 0, 8)
    return [chain(xs)], chain(xs[::-1])


def merge_chains_case(rng):
    a, b = sorted(nums(rng, 0, 9, 0, 6)), sorted(nums(rng, 0, 9, 0, 6))
    return [chain(a), chain(b)], chain(sorted(a + b))


def spiral_case(rng):
    rows, cols = rng.randint(1, 5), rng.randint(1, 5)
    m = [[rng.randint(0, 99) for _ in range(cols)] for _ in range(rows)]
    seen, out = set(), []
    r = c = d = 0
    steps = [(0, 1), (1, 0), (0, -1), (-1, 0)]
    for _ in range(rows * cols):
        out.append(m[r][c])
        seen.add((r, c))
        nr, nc = r + steps[d][0], c + steps[d][1]
        if not (0 <= nr < rows and 0 <= nc < cols) or (nr, nc) in seen:
            d = (d + 1) % 4
            nr, nc = r + steps[d][0], c + steps[d][1]
        r, c = nr, nc
    return [m], out


def rotate_case(rng):
    n = rng.randint(1, 5)
    m = [[rng.randint(0, 99) for _ in range(n)] for _ in range(n)]
    return [m], [[m[n - 1 - j][i] for j in range(n)] for i in range(n)]


def is_anagram_case(rng):
    s = "".join(rng.choice("abcd") for _ in range(rng.randint(0, 8)))
    t = "".join(rng.sample(s, len(s))) if rng.random() < 0.5 else "".join(rng.choice("abcd") for _ in range(rng.randint(0, 8)))
    return [s, t], sorted(s) == sorted(t)


def is_valid_parens_case(rng):
    s = "".join(rng.choice("()[]{}") for _ in range(rng.randint(0, 10)))
    pairs = {")": "(", "]": "[", "}": "{"}
    stack = []
    valid = True
    for ch in s:
        if ch in "([{":
            stack.append(ch)
        elif stack and stack[-1] == pairs[ch]:
            stack.pop()
        else:
            valid = False
            break
    return [s], valid and not stack


def is_palindrome_case(rng):
    core = "".join(rng.choice("abAB1 ,:") for _ in range(rng.randint(0, 6)))
    s = core + core[::-1].swapcase() if rng.random() < 0.5 else core
    cleaned = [ch.lower() for ch in s if ch.isalnum()]
    return [s], cleaned == cleaned[::-1]


def longest_unique_substring_case(rng):
    s = "".join(rng.choice("abcd") for _ in range(rng.randint(0, 12)))
    best = max([0] + [j - i for i in range(len(s)) for j in range(i + 1, len(s) + 1) if len(set(s[i:j])) == j - i])
    return [s], best


def group_anagrams_case(rng):
    words = ["".join(rng.choice("abc") for _ in range(rng.randint(1, 3))) for _ in range(rng.randint(1, 8))]
    groups = {}
    for w in words:
        groups.setdefault("".join(sorted(w)), []).append(w)
    return [words], sorted(sorted(g) for g in groups.values())


def count_palindromes_case(rng):
    s = "".join(rng.choice("ab") for _ in range(rng.randint(1, 10)))
    return [s], sum(s[i:j] == s[i:j][::-1] for i in range(len(s)) for j in range(i + 1, len(s) + 1))


def longest_palindrome_case(rng):
    s = "".join(rng.choice("abc") for _ in range(rng.randint(1, 10)))
    for size in range(len(s), 0, -1):
        for i in range(len(s) - size + 1):
            if s[i:i + size] == s[i:i + size][::-1]:
                return [s], s[i:i + size]


def depth(t):
    return 0 if t is None else 1 + max(depth(t[0]), depth(t[2]))


def max_depth_case(rng):
    t = random_tree(rng, 5)
    return [tree(t)], depth(t)


def invert_case(rng):
    def flip(t):
        return None if t is None else (flip(t[2]), t[1], flip(t[0]))

    t = random_tree(rng, 4)
    return [tree(t)], tree(flip(t))


def level_order_case(rng):
    t = random_tree(rng, 5)
    out, level = [], [t]
    while any(level):
        level = [n for n in level if n]
        out.append([n[1] for n in level])
        level = [child for n in level for child in (n[0], n[2])]
    return [tree(t)], out


def random_loose_bst(rng, lo, hi, depth, side):
    """Ordered, except values equal to an ancestor may appear on one side ("left" or "right").

    A strict check must reject those trees. Keeping the duplicates to one side means a bug in
    only the lower or only the upper bound check still changes the answer.
    """
    if depth == 0 or lo > hi or rng.random() < 0.2:
        return None
    v = rng.randint(lo, hi)
    left_hi = v if side == "left" else v - 1
    right_lo = v if side == "right" else v + 1
    return (
        random_loose_bst(rng, lo, left_hi, depth - 1, side),
        v,
        random_loose_bst(rng, right_lo, hi, depth - 1, side),
    )


def is_valid_bst_case(rng):
    t = rng.choice([
        lambda: random_bst(rng, -20, 20, 4),
        lambda: random_loose_bst(rng, -3, 3, 4, "left"),
        lambda: random_loose_bst(rng, -3, 3, 4, "right"),
        lambda: random_tree(rng, 4),
    ])()

    def inorder(t):
        return [] if t is None else inorder(t[0]) + [t[1]] + inorder(t[2])

    values = inorder(t)
    return [tree(t)], all(a < b for a, b in zip(values, values[1:]))


def same_tree_case(rng):
    a = random_tree(rng, 3)
    b = a if rng.random() < 0.5 else random_tree(rng, 3)
    return [tree(a), tree(b)], a == b


def top_k_frequent_case(rng):
    xs = nums(rng, 0, 6, 1, 15)
    ranked = sorted(Counter(xs).items(), key=lambda kv: (-kv[1], kv[0]))
    k = rng.randint(1, len(ranked))
    return [xs, k], [v for v, _ in ranked[:k]]


PROBLEMS = {
    name[: -len("_case")]: fn for name, fn in sorted(globals().items()) if name.endswith("_case") and callable(fn)
}


def command(path):
    """The command that runs the tests in `path`, compiling them first if ALGO_RUNNER asks for it."""
    runner = os.environ.get("ALGO_RUNNER", "interpreter")
    cli = os.environ.get("KITE", f"{ROOT}/.build/release/kite")
    if runner == "interpreter":
        return [cli, "test", path, "--json"]
    if runner != "compiled":
        sys.exit(f"ALGO_RUNNER is interpreter or compiled, not {runner}")
    binary = os.path.splitext(os.path.abspath(path))[0]
    with open(f"{binary}.c", "w") as source:
        subprocess.run([cli, "emit-program", path], stdout=source, check=True)
    flags = ["-std=c11", "-O1", "-Wall", "-Wextra", "-Werror", "-pthread", "-I", f"{ROOT}/runtime", *shlex.split(os.environ.get("CFLAGS", ""))]
    subprocess.run([*shlex.split(os.environ.get("CC", "clang")), *flags, f"{binary}.c", f"{ROOT}/runtime/kite.c", "-o", binary], check=True)
    return [binary, "--json"]


def main():
    out = sys.argv[1]
    per_problem = int(sys.argv[2]) if len(sys.argv) > 2 else 40
    rng = random.Random(int(sys.argv[3]) if len(sys.argv) > 3 else 7)
    solutions = open(os.environ.get("ALGO_SOLUTIONS", f"{ROOT}/examples/algorithms.kite")).read()
    lines = [solutions, "\n// MARK: Generated by tools/algocheck.py\n"]
    total = 0
    for name, case in PROBLEMS.items():
        for i in range(per_problem):
            args, expected = case(rng)
            call = f"{name}({', '.join(kite(a) for a in args)})"
            lines.append(f'test "{name} #{i}" {{\n  expect {call} == {kite(expected)}\n}}\n')
            total += 1
    open(out, "w").write("\n".join(lines))

    # --json lists every failure; the text output caps them, so counting FAIL lines would undercount.
    run = subprocess.run(command(out), capture_output=True, text=True)
    try:
        report = json.loads(run.stdout)
    except json.JSONDecodeError:
        print(f"no JSON report; kite exited {run.returncode}\n{run.stdout[:2000]}{run.stderr}")
        sys.exit(2)
    passed, failed = report["passed"], report["failed"]
    if run.returncode != (1 if failed else 0):
        print(f"{passed} passed, {failed} failed, but the program exited {run.returncode}\n{run.stderr}")
        sys.exit(2)
    print(f"{passed} passed, {failed} failed in {report['milliseconds']:.2f} ms")
    for f in report["failures"][:5]:
        print(f"FAIL  {f['test']}  ({f['line']}:{f['col']})\n      " + f["message"].replace("\n", "\n      "))
    hand_written = solutions.count('\ntest "')
    if passed + failed != total + hand_written:
        print(f"expected {total + hand_written} tests to run, kite reported {passed + failed}")
        sys.exit(2)
    failing = Counter(m[1] for f in report["failures"] if (m := re.match(r"(\w+) #\d+$", f["test"])))
    print(f"\n{len(PROBLEMS)} problems, {per_problem} random cases each, {total} generated tests")
    for name in PROBLEMS:
        if failing[name]:
            print(f"  {name}: {failing[name]} of {per_problem} failed")
    sys.exit(0 if failed == 0 else 1)


main()
