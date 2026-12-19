# The seed: plan

Goal: `./build.sh` makes a working `kite` from committed C with only a C compiler, and CI proves it on a machine without Swift. The design is in [2026-12-19-kite-seed-design.md](2026-12-19-kite-seed-design.md).

## Constraints

- `seed/compiler.c` equals the compiler's output. Nothing edits it.
- No change to the language, the emitted C, the Swift sources or `install.sh`. `trials/`, `examples/apps/`, `apps-check.sh` and `apps.yml` stay untouched.
- `build.sh`, `seed/*.sh`, `seed-check.sh` and `tools/small-programs.sh` are POSIX `sh`. They also run under macOS and BusyBox.
- The counts of `program-check.sh` and `bootstrap-check.sh` don't change.
- Each CI job stays under 10 minutes, and `Linux front` gets nothing new.

## Review focus

Checks that can't fail. Failures that a background step or a pipe hides in `sh`, which has no `pipefail`. A way to a Swift toolchain in the job that claims to have none.

## Changes from review

A different model, gpt-6.3-astra, reviewed the spec and plan against the source. This section wins over the tasks below. It reproduced the three rounds after a change to the emitter's output, and found no local that a `longjmp` could spoil and nothing that depends on the byte order.

Accepted:

- The table of what the C needs claimed arrays of size 0 for programs without tests and records without fields. The emitter writes an empty entry there. The table is corrected, and has the assumptions about stacks, pointers and variable-length arrays that it left out.
- `algocheck.py` ignored the exit status of the program it runs. A report with 789 passed tests and status 3 passed. It now requires 0 without failures and 1 with them.
- The list of programs, each with its passed and failed tests and its exit status, is in `seed-check.sh` and not derived from the sources. A missing, empty or doubled count doesn't match. `calls.kite` has its own check in `bootstrap-check.sh`, and the random programs need the interpreter, so neither is in the list. The whole `language.kite` is, with its one failure.
- The search for Swift also finds links, and fails if it can't read everything.
- Agreement between rounds is not agreement with Swift. The design says so, and so does the message of `bootstrap-check.sh`.
- `cross-check.sh` runs in `./check.sh programs`, before that part ends. The Wasm attempt is a trial whose result goes into the design. Nothing of it is committed.

Declined:

- A container without a network, started by hand inside the job, in place of the job's `container`. GitHub mounts its tool cache, the checkout and the Docker socket into a job's container. The search covers every mounted folder, and nothing in `seed-check.sh` talks to Docker, so Swift could only come from a program that the search finds.
- A list of cumulative files from `seed/join.sh`. `bootstrap-check.sh` needs those for its own groups. It compares its last one with the joined file, so the two orders can't differ.
- Replacing the seed in one atomic step. The old one is in git.
- A fix for the type that one `va_arg` reads. It is harmless on every target, and the runtime changes here only where a compiler needs it.

## Tasks

Each ends in a commit.

### 1. The seed and its build

Files: `seed/join.sh`, `seed/update.sh`, `seed/compiler.c`, `build.sh`, `.gitattributes`, `.gitignore`, `compiler/main.c`, `bootstrap-check.sh`.

Owns the errors of `build.sh`, `seed/join.sh` and `seed/update.sh`, the sentence for commands that need Swift, and the Swift direction of the staleness check. Check: `./bootstrap-check.sh emitter`. `seed/update.sh` from the seed, from Swift, after a change to the emitter's output and from a seed that is too old.

### 2. The check without Swift

Files: `seed-check.sh`, `tools/small-programs.sh`, `program-check.sh`, `tools/algocheck.py`.

Owns the seed direction, `--no-swift` and the pinned counts. Check: the script with GCC and with Clang, and `program-check.sh` with unchanged counts.

### 3. Cross-compiling

Files: `cross-check.sh`, `check.sh`.

Four targets, and the host's own one runs. `./check.sh programs` runs it. `./check.sh` without an argument runs `seed-check.sh` and `cross-check.sh` too. Wasm by hand, for the design.

### 4. CI

Files: `.github/workflows/ci.yml`.

`Linux seed, no Swift` with GCC and with Clang, and `macOS seed, Swift installed`.

### 5. Documents

Files: `README.md`, `CONTRIBUTING.md`, the design, and the parts of older designs that this change makes wrong.

Building from the seed comes first. Every command shown runs as written. A search of the seed for paths, user names and host names. The run by hand in a container, each break of the task's list, and the times go into "Checked".

The non-goals need no task. The review checks that the diff has none of them.
