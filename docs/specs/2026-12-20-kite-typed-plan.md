# The typed compiler in Kite: plan

Goal: the `kite` that a C compiler builds from the seed prints for `emit-c`, `emit-header`, `emit-swift` and `emit-ts` the bytes that the Swift build prints, with the same errors and exit status. The design is in [2026-12-20-kite-typed-design.md](2026-12-20-kite-typed-design.md).

## Architecture

`typed_source(source, form)` parses and checks, then calls `typed_layout`, `typed_signature` for each function, `typed_function` for each body and `typed_recursion`. `typed_function` is a loop over a list of `TypedOp`. `typed_expr` turns one expression into ops. Most ops are general: `ty_build` puts texts around the last values, `ty_need` requires a type, `ty_fail` is an error in its turn. The bindings are pure functions of a signature and the layout.

## Constraints

- No change to the language, the runtime or what the Swift build prints. No Swift source is deleted.
- The conventions in the lexer's design. `seed-check.sh` and what it calls stay POSIX `sh` without jq, mise or Node.
- The scripts run on macOS's bash 3.2.
- Another branch rewrites `.github/workflows/ci.yml`, so edits there stay small.
- `trials/` isn't touched. No private names anywhere.

## Review focus

The order of errors. When each number is given out. What an expression gets as the expected type. Which messages are claimed to be out of reach. Checks that can't fail.

## Changes from review

A different model reviewed the design and this plan against the code. These points win over the tasks below.

1. `typed_source` makes no text before every body and the recursion have been checked. It built each function's C on the way, and a source of 1.5 KB trapped at the item limit where Swift reports an error in a later function.
2. The design now has the order inside record literals, calls and folds, the scope of the counters, and where the expected type goes. The draft already did all of it. The reviewer's programs are in the `errors` group.
3. The design lists four more differences between the builds: paths that aren't UTF-8, texts in between that are over the item limit, a full disk, and expressions that crash Swift.
4. The first update of the seed starts from the Swift build, because the committed seed has no `dump_c`.
5. `seed-check.sh` deletes its `kite`, so the CI step after it builds one again, with the same compiler.
6. The comparison says how many inputs compile, how many reach the typed compiler and how many it rejects, and fails if one of these is 0. It compares bytes in Python. It counts throwing places, not messages.
7. A function that is compared by itself takes only the types that it needs, so that another type of its file can't reject it first.
8. No `fixtures/typed/calls.c`. `compiler-check.sh` has a caller in C already, and needs neither mise nor Node. The rejected sources stay in the scripts.

Not taken: nothing. The reviewer's note that the checker can take exponential time is true of both builds and older than this change.

## Tasks

Each ends in a commit.

### 1. The part and the driver

Files: `compiler/typed.kite`, `compiler/main.c`, `seed/join.sh`, `seed/compiler.c`, `tools/namecheck.py`, `bootstrap-check.sh` (the part, the number of tests, the usage).

Types, layout, signatures, bodies, recursion, C, header, Swift and TypeScript, with tests in the file. Four rows in the driver's table in place of `swift_only`. Checked by the part's own tests and a first run of the scripts' sources through both builds.

### 2. The scripts take either build

Files: `compiler-check.sh`, `binding-check.sh`, `arithmetic-check.sh`, `fold-check.sh`, `rules-check.sh`, `typed-check.sh`, `fixtures/typed/`, `check.sh`, `examples/apps/generate.sh`.

Move the sources out of the scripts. Add `KITE`, `CC` and `--no-swift`. `check.sh` runs `typed-check.sh` with the Swift build and with the seed's. Checked by a run with each build, and a run of the web example with the seed's `kite`.

### 3. The comparison

Files: `tools/typedcheck.py`, `bootstrap-check.sh`, the lists of files in `tools/diagcheck.py` and `tools/emitcheck.py`.

The groups of the design, as `typed` and `typed-sanitized`.

### 4. The seed without Swift, and CI

Files: `seed-check.sh`, `.github/workflows/ci.yml`.

The typed step of `seed-check.sh` and its numbers. On Linux `typed` joins the job of the lexer and the parser, and `typed-sanitized` the sanitized one. On macOS both join the seed job, because the job of the lexer takes 8 to 11 minutes already. The Linux seed jobs get mise as a later step.

### 5. Break each check once

In a copy of the repository. Each break has to compile, and the script has to exit with 1 for the reason it was made for.

### 6. Documentation

`README.md`, `REFERENCE.md`, `CONTRIBUTING.md`, the lists in the lexer's design. Every command shown gets run.

### 7. Review and PR

`sol-loop` on the diff from `main`, then the PR. Read the CI logs for the summary lines.
