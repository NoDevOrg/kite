"""Checks the names in the compiler's parts against the conventions in
docs/specs/2026-12-19-kite-lexer-design.md. It reads them from `kite dump-ast`.

usage: python3 tools/namecheck.py <part.kite>...

The parts come in the order in which they are joined.
"""

import os
import re
import sys

from lexcheck import reference

# For each part: the prefixes of its enum cases, the prefix of its functions, and the functions that
# go without it.
PARTS = {
    "lexer": (("tok_",), "lex_", {"lex", "dump_tokens", "source_error_line"}),
    "parser": (("ex_", "st_", "pat_", "ast_"), "parse_", {"parse", "dump_ast"}),
    "checker": (("ck_",), "check_", {"check", "dump_diagnostics", "dump_diagnostics_json"}),
    "emitter": (("em_",), "emit_", {"emit", "dump_program"}),
    "interpreter": (("val_", "do_", "op_"), "run_", {"dump_tests"}),
    "typed": (("ty_",), "typed_", {"dump_c", "dump_header", "dump_swift", "dump_ts"}),
}
CASE_PREFIXES = tuple(prefix for cases, _, _ in PARTS.values() for prefix in cases)
PRELUDE = {"Result", "Option", "HttpError", "ok", "err", "some", "none"}


def check(paths):
    problems = []
    declared = {name: "the prelude" for name in PRELUDE}
    counts = {"type": 0, "case": 0, "fn": 0, "other": 0}
    for path in paths:
        part = os.path.basename(path).removesuffix(".kite")
        if part not in PARTS:
            sys.exit(f"namecheck.py has no prefixes for {part}")
        cases, functions, exceptions = PARTS[part]
        out, _, status = reference(path, "dump-ast")
        if status != 0:
            sys.exit(out.decode())

        def declare(kind, place, name):
            counts[kind] += 1
            if name in declared:
                problems.append(f"{path}:{place}: {name} is already declared in {declared[name]}")
            declared[name] = part

        def other(place, name):
            counts["other"] += 1
            if name.startswith(CASE_PREFIXES):
                problems.append(f"{path}:{place}: {name} isn't a case, so it can't start like one")

        items = [line.split(" ")[1:] for line in out.decode().splitlines()]
        place = ""
        for kind, *fields in items:
            if fields and re.fullmatch(r"\d+:\d+", fields[0]):
                place = fields[0]
            if kind in ("type", "enum"):
                declare("type", place, fields[1])
            elif kind == "case":
                declare("case", place, fields[1])
                if not fields[1].startswith(cases):
                    problems.append(f"{path}:{place}: case {fields[1]} should start with {' or '.join(cases)}")
            elif kind == "fn":
                declare("fn", place, fields[1])
                if not fields[1].startswith(functions) and fields[1] not in exceptions:
                    problems.append(f"{path}:{place}: function {fields[1]} should start with {functions}")
        # A part's cases can be used before the line that declares them.
        for kind, *fields in items:
            if fields and re.fullmatch(r"\d+:\d+", fields[0]):
                place = fields[0]
            if kind in ("field", "param"):
                other(place, fields[0])
            elif kind == "ex_lambda":
                for name in fields[1].split(","):
                    other(place, name)
            elif kind == "pat_bind" and fields[1] not in declared:
                other(place, fields[1])
    if problems:
        sys.exit("\n".join(problems))
    return (
        f"{counts['type']} types, {counts['case']} cases and {counts['fn']} functions in {len(paths)} parts have their part's "
        f"prefix and no clashes, and {counts['other']} other names don't look like cases"
    )


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    print(check(sys.argv[1:]))
