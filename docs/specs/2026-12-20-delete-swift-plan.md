# Kite without Swift: plan

Goal: Kite builds, checks and installs with a C compiler and no Swift, and every check that compared with the Swift build can still fail. The design is in [2026-12-20-delete-swift-design.md](2026-12-20-delete-swift-design.md).

Architecture: a module `tools/pins.py` holds the pins and the choice of reference. Each of the six comparing tools runs the driver first and asks that module what to compare the result with: the other build's result when `KITE_REFERENCE` names one, and the pin in any case. `bootstrap-check.sh` builds its driver from the seed's kite when the reference isn't the Swift build. The first pull request (`pin-reference`) adds all of that and the pins, recorded from Swift. The second (`delete-swift`) deletes Swift and what only Swift needed.

Global constraints:

- No change to `compiler/`, `runtime/`, `seed/compiler.c`, the language or `trials/`.
- Scripts that run without Swift stay POSIX `sh`. `install.sh` becomes one of them.
- Commit messages are plain sentences and end with the co-author line. One commit per task.
- Every check runs in the foreground with a timeout, and its status is read without a pipe.
- No private names in code, docs, commits or pull requests.

Review focus:

- Can a pinned group still fail? A pin compared with its own output, a key that includes the output, or a mismatch that the tool swallows would pass anything.
- Paths in the output: is every temporary path and the checkout replaced, and nothing else?
- Inputs left without a pin on purpose: is the rule by name narrow enough that a new fixture can't slip into it?
- The record mode: can two groups write one file, or can recording with a reference leave pins of the driver?

## Changes from review

gpt-6.3-astra reviewed the design and this plan against the code at `ce6fed3`. This section wins over the tasks below.

1. `namecheck.py` runs before the driver exists. Without Swift, `bootstrap-check.sh` exports `KITE` as the seed's kite first, and as the driver once it is built. The interpreter groups take their expected outputs from the driver, not from an older seed.
2. Some groups require the reference to succeed where the driver traps: `parsecheck limits` and `nesting`, `diagcheck limits`, `typedcheck limits`. Those requirements run only with a reference. Without one, the driver has to trap where it traps today, and `typedcheck limits` says which command traps instead of reading it from Swift's sizes.
3. A file's name goes into its key unless it is a number, which the tools give inputs by their position. Such a file's full path becomes a word in the output. Any other file keeps its name, and only its folder becomes a word, so the escaped spellings in JSON and C stay in the pin. A folder with a quote, a backslash or a character outside ASCII would keep its escaped form, and CI's folders have none.
4. A group invocation owns its pin file: `record` and its two shares are three files, so records that run side by side never write one file. One `Pins` object per file collects across batches.
5. In record mode with a reference, the reference's result is pinned, and a group whose builds disagree fails before it writes. `KITE_REFERENCE` unset and no Swift build is an error in the first pull request. Only `KITE_REFERENCE=` with nothing compares with the pins alone.
6. `randomcheck.py` and `algocheck.py` take `KITE` and default to it in the second pull request. `program-check.sh` exports it as an absolute path.
7. The Debian jobs install Git before the checkout, since `lexcheck.py` runs `git ls-files`, and the sanitizer runtime for Clang. The Android job no longer removes the Swift image.
8. The design overstated the `interpreter` groups. Those of the lexer, the parser, the checker and the emitter run every tracked file. Those of the typed compiler and the test host run written-out sources. The table says so. The two spellings in `testcheck errors` keep the driver's half without Swift.
9. `typedcheck tokens` edits only the typed fixtures, `examples/rules.kite` and inputs in the tool, so it gets pins. The other random edits draw from the whole corpus, so a change to a tracked file changes many of them, not all.
10. The census is by message where several places can't be told apart, and by function and occurrence where the Kite code makes that easy. The pull request says where it is weaker than the Swift census.
11. Not done: tests of the pins module by themselves. The breaks of each part, and one each of a pin file, a status, stderr and a recorded file, show that the module fails.

## First pull request: `pin-reference`

### 1. The pins module

`tools/pins.py`, new. It reads `KITE_REFERENCE` (default: the Swift build at `.build/release/kite` if it exists; empty for none) and `KITE_PINS` (`check` or `record`), and has:

- `key(args, cwd)`: SHA-256 of the command words, where each word that is a file is replaced by the SHA-256 of its bytes. 16 hex digits.
- `normalized(result, args, cwd)`: stdout and stderr with each file argument's full path replaced by `<input>` and its folder by `<folder>`, and the checkout by `<root>`, longest first; then SHA-256 of stdout, stderr and status, 16 hex digits.
- `class Pins(tool, group)`: loads `fixtures/pins/<tool>/<group>.txt`. `expect(label, args, result, cwd=None, pinned=True)` takes the driver's result, runs the reference when there is one, records or checks the pin, and returns the result to compare the driver's with. `pinned=False` skips the pin. `finish()` writes the file in record mode, or exits with 1 when any pin failed, after printing up to five: the label, the saved input and new output, and how to record or compare with another build. `note()` gives the clause for the summary line: how many outputs matched their pins and how many had none on purpose.
- `COMPILER_INPUT(name)`: whether a label names one of the compiler's own sources.

Checked by the groups in task 2.

### 2. `lexcheck.py` and `parsecheck.py`

`lexcheck.Comparison` and `reference()` go through `Pins`. `random` passes `pinned=False`. `files` passes `pinned=False` for `compiler/`. `limits` keeps its requirement that Swift lexes the inputs only with the Swift reference. `in_interpreter` and `calls_in_interpreter` take the expected outputs from the driver and run `kite test` with `KITE`, which `bootstrap-check.sh` sets to the driver when there is no Swift. `parsecheck.py` uses `lexcheck.Comparison`, so it follows. Its `random` passes `pinned=False`.

Checked: `./bootstrap-check.sh lexer parser` with the Swift reference after recording, and with `KITE_REFERENCE=`.

### 3. `diagcheck.py`

`Comparison.one` runs the driver, then `Pins.expect` for each form. `ties` runs the reference or the driver 20 times. `random` and `tokens` pass `pinned=False`; `matches` keeps a pin file per seed.

### 4. `emitcheck.py`

`Comparison.one`, `runs`, `constructs` (the dump of each construct comes from the driver), `files`, `limits` and `interpreter`. `edits` and `tokens` pass `pinned=False`; `trees` and `typed` keep a file per seed. `sample` stays a comparison with `fixtures/emitted.c` and runs the reference only if there is one.

### 5. `typedcheck.py`

`Comparison.one` for the four commands, `runs`, `limits`, `files` (the functions cut out of `compiler/` get no pin), `interpreter`. `tokens` passes `pinned=False`; `programs` and `mutations` keep a file per seed.

### 6. `testcheck.py`

`Tests.one` and `Recording.one`. The driver runs first, then the reference on a fresh copy of the source for `--record`. The pin of a record covers the file it leaves, the report, stderr and the status. `errors` keeps the two spellings for the Swift reference only. `memory` and `growth` change nothing. `random` keeps a pin file per first seed. `files` keeps one per share.

### 7. `bootstrap-check.sh` and `tools/kite-at.sh`

`KITE_REFERENCE` defaults to the Swift build. When the reference is the Swift build, the script works as today. Otherwise it builds `kite` from the seed with `build.sh`, uses it for its own steps (the parts check, the C of `calls.kite` and of the compiler, the interpreter's run of the compiler's tests and of the examples), skips the check that the reference prints the seed and the reference's usage, and exports `KITE` as the driver. `KITE_PINS=record` runs the sanitized parts with the plain driver and refuses nothing else. `tools/kite-at.sh <revision>` builds `kite` from the seed, `compiler/main.c`, `runtime/` and `build.sh` of that revision with `git archive`, into a temporary folder, and prints its path.

Checked: a run with each reference, and `tools/kite-at.sh HEAD` as the reference.

### 8. The census of the Kite parts

Each tool adds a census of its Kite part beside the Swift one, as the design says, with a list of the messages that can't be reached and why. It runs with any reference. The Swift census runs only while `Sources/` exists.

Checked: each census fails when one case is taken out, and when a message is added to the Kite source in a copy.

### 9. Record the pins from Swift

`.gitattributes` marks `fixtures/pins/**` as generated and binary-safe. `KITE_PINS=record ./bootstrap-check.sh` with every part, then a run of every part with the Swift reference and one with `KITE_REFERENCE=`. `CONTRIBUTING.md` and `README.md` say what a pin is and how to record one.

### 10. CI

`ci.yml`: the job without Swift also runs `./bootstrap-check.sh lexer typed` with `KITE_REFERENCE=` after `typed-check.sh`. The other jobs need no change, because the Swift reference and the pins are the default.

### 11. Breaks, summary lines and the pull request

For each part and the runtime, one change in a copy, run with `KITE_REFERENCE=`, exit 1 for the right reason, undo, pass. The summary lines of CI compared with `main`'s. Times of the jobs. The spec's "Checked" section. Review with `sol-loop`, then the pull request against `main`.

## Second pull request: `delete-swift`

### 12. Delete the Swift build

`Sources/`, `Package.swift`, `.gitignore`'s `.build/` and `.swiftpm/` lines. `tools/pins.py` has no default reference. The tools lose the Swift census, the parts that only Swift did (the two spellings, the large inputs that Swift lexes), and the words "Swift" in their messages and summary lines, which say "the pinned" where they said "the same".

### 13. The scripts

- `check.sh`: builds `build/kite` from the seed, uses it for the examples and passes it on. No `swift build`.
- `bootstrap-check.sh`: no Swift branch.
- `program-check.sh`, `expect-check.sh`: `kite` is `build/kite`, which `check.sh` builds, or `KITE`.
- `typed-check.sh` and its five scripts: `KITE` defaults to `build/kite`. The Swift caller runs where `swiftc` exists and otherwise prints `skipped the Swift caller, because there is no swiftc`. `--no-swift` goes.
- `install.sh`: POSIX `sh`, builds with `build.sh` into a temporary file, installs to `$PREFIX/bin`.
- `examples/apps/generate.sh` and `apps-check.sh cases`: build `kite` with `build.sh` when `KITE` isn't set.
- `seed/update.sh` and `seed-check.sh`: no advice to start from the Swift build. The fallback is a kite built from an older seed, with `tools/kite-at.sh`.
- `mise.toml`: the comment.

### 14. CI

`ci.yml`: every Linux job runs in `debian:13`, installs GCC, Clang, Python and what mise needs, and first proves that no Swift is there with `seed-check.sh`'s test, moved into a small script that both use. `install.sh` runs on macOS and on Linux. No job installs a Swift toolchain. `apps.yml`: the Android and web jobs build `kite` with `build.sh`; the Linux job runs in `debian:13`. The Apple job stays as it is.

### 15. Documents

`README.md` and `REFERENCE.md` describe the one build and what it does where the Swift build differed. `CONTRIBUTING.md` loses the rules about making a change twice. `examples/apps/README.md`. A one-line note in the old specs where they would mislead about the reference or `install.sh`.

### 16. Proof and the pull request

`./check.sh` in a `debian:13` container with no Swift, all parts. The breaks again with the pins alone. The summary lines and times. Review with `sol-loop`, then the pull request against `pin-reference`.
