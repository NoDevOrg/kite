# Kite without Swift

## Why

Every command of `kite` now works in the build that a C compiler makes from the seed, and the checks compare it byte for byte with the Swift build. The owner has approved the last step of the bootstrap: delete the Swift sources, so that Kite is built, checked and used with a C compiler and no Swift. `install.sh` should install the `kite` from the seed, too. It runs `swift build` today.

The deletion is the easy part. Almost every check compares the Kite build with the Swift build, which is the one reference that was written independently. Once Swift is gone, each of those checks needs something else to compare with, or it can't fail. This design says what replaces the reference for each check, and which checks lose their second opinion.

## What exists

- `bootstrap-check.sh` compiles `compiler/` into a driver and runs six Python tools, in about 60 groups. Each tool runs a command of the Swift `kite` and of the driver on many inputs and compares stdout, stderr and the exit status: `lexcheck.py` (`dump-tokens`), `parsecheck.py` (`dump-ast`), `diagcheck.py` (`check`), `emitcheck.py` (`emit-program`), `typedcheck.py` (the four `emit-` commands) and `testcheck.py` (`test`, with app cores, `--record` and budgets). A run of all the plain groups calls the Swift build about 41,000 times: 17,000 inputs that the tools write out, 12,000 random edits of the tracked `.kite` files, 10,000 random programs made from a seed alone, and 3,000 runs inside the Swift interpreter.
- Each tool also has an `interpreter` group, which runs the Kite source of its part inside `kite test` and compares the result with the reference's output.
- Six places read `Sources/kite/*.swift` to take a census: every place in `Parser.swift` that can fail, every place in `Checker.swift` that reports, every kind of node that `AstDump.swift` prints, every runtime name that `ProgramCompiler.swift` writes, every message of `Interpreter.swift` and `Runner.swift`, and every throw in the typed compiler. Each tool fails when a place has no source that reaches it.
- `program-check.sh`, `expect-check.sh`, `check.sh` and the typed scripts use the Swift `kite` as the interpreter and the emitter. `program-check.sh` compares the Swift interpreter with programs compiled by the Swift emitter. `typed-check.sh` and its five scripts take `KITE`, and `check.sh` runs them with both builds.
- `seed-check.sh` needs no Swift. It already pins numbers in the script: the `cksum` of all the reports of the compiled programs and of what the typed compiler prints for five files. `emitcheck.py sample` compares with `fixtures/emitted.c`. These are pins already, and they stay.
- CI has 12 jobs in `ci.yml`. The Linux ones run in the `swift:6.2` image, except `Linux seed, no Swift`, which runs in `debian:13` and first proves that no Swift is on the machine. `apps.yml` builds `kite` with Swift in three of its four jobs. On `main` at `ce6fed3` the slowest job took 12m22s.

## Decisions

1. **Two pull requests (owner).** `pin-reference` adds everything that the checks need to run without Swift, while Swift is still there to prove it. `delete-swift`, stacked on it, deletes the Swift sources, the Swift build and the modes that compare with it.

2. **Pins replace the reference (my call for the form).** A pin is the SHA-256 of one output, cut to 16 hex digits, under a key that is the SHA-256 of the command, its flags and the bytes of its input. The output is stdout, stderr and the exit status, with the time left out as today, and with the path of the input and of the checkout replaced by fixed words, so that a pin holds on every machine and for any temporary folder. A tool keeps the pins of one group in `fixtures/pins/<tool>/<group>.txt`, one line per input: the key, the pin, and a short label that names the input. The lines keep the order of the inputs, so a diff shows which inputs changed and where they are.

   Pins of whole outputs, or one `cksum` per group as `seed-check.sh` has, were the other forms. Whole outputs would be many megabytes: the dumps of the tracked files alone are larger than the seed. One `cksum` per group is a small diff, but when it fails nobody can tell which of 3,000 inputs changed. The pins of one input each come to about 27,000 lines. `.gitattributes` marks the folder as generated, so GitHub folds it in a review, and a later change shows one line for each input whose output it changed.

3. **Two settings choose what the driver is compared with (my call).** `KITE_REFERENCE` names another build of `kite` to run on the same inputs. `KITE_PINS` is `check`, the default, or `record`. With a reference the tools compare the driver with it, as today, and also check each output against its pin. Without one, the driver's output is compared with its pin alone. In the first pull request the default reference is the Swift build, so CI proves on both systems that Swift, the Kite build and the pins agree. `KITE_REFERENCE=` with nothing runs without Swift. After the second pull request there is no default reference.

   The reference stays useful without Swift. When a pin fails, a contributor builds `kite` from the last commit with `tools/kite-at.sh` and runs the group with that build as the reference. The tool then prints the first line that differs for each input, as it does for Swift today.

4. **A contributor changes a pin on purpose with `KITE_PINS=record` (my call).** `KITE_PINS=record ./bootstrap-check.sh <parts>` writes the pin files of those parts from the reference's outputs, or from the driver's when there is no reference. In the first pull request the pins come from the Swift build. Recording runs the sanitized parts with the plain driver, because they record the same outputs. A failed pin names the inputs whose output changed, saves the new output, and says how to record. The diff of `fixtures/pins/` then shows each input whose output changed, and the pull request has to say why.

5. **What gets no pin (my call).** Three kinds of input change whenever other files change, so a pin of them would have to be recorded again with every change and would protect nothing:
   - The compiler's own sources, `compiler/*.kite` and the joined `compiler.kite`, and the functions that `typedcheck.py files` cuts out of them. They change with every change to the compiler. The fixed point, the compiler's 62 tests and the `interpreter` groups still check them.
   - Random edits of the tracked `.kite` files: `lexcheck random`, `parsecheck random`, `diagcheck random` and `tokens`, `emitcheck edits` and `tokens`. They draw from the whole corpus, so a new or changed `.kite` file changes many of the edits.
   - Inputs over the item limit, where the driver traps and Swift doesn't. The tools already check the trap's message.

   Random programs made from a seed alone do get pins: `diagcheck matches`, `emitcheck trees` and `typed`, `typedcheck programs` and `mutations`, and `testcheck random`. So does `typedcheck tokens`, which edits only the typed fixtures, `examples/rules.kite` and sources in the tool. Their inputs change only when the generator or those few files do. The owner expected random checks to have nothing to pin, and this keeps the 12,000 of them that can have one.

6. **Any other input without a pin fails (my call).** A new fixture, a new case in a tool or a changed example has no pin until someone records it. The check names it and says how to record. Recording on purpose is the point: the reviewer sees the new lines.

7. **Pairs of Kite implementations stay (owner).** Where two Kite implementations of one thing exist, the checks compare them, and that needs no Swift:
   - The interpreter in Kite against the programs that the emitter in Kite compiles: `program-check.sh`, `randomcheck.py`, `seed-check.sh`, the compiler's own tests and the five examples in `bootstrap-check.sh`, and `testcheck.py random`.
   - Each part compiled against the same part run inside the interpreter: the `interpreter` groups. Without Swift, the driver gives the expected output and its own `kite test` runs the part. Those of the lexer, the parser, the checker and the emitter run every tracked file, so they also cover the compiler's own sources, which have no pins. Those of the typed compiler and the test host run sources written out in the tools.
   - `algocheck.py` against its brute-force Python solutions.

8. **The generation check stays (owner).** The kite from the seed compiles `compiler/` to the seed, and the kite built from that C prints it again. `seed-check.sh` and `bootstrap-check.sh` keep this. Without Swift, `bootstrap-check.sh` builds its driver from what the seed's kite prints, where it now uses what the Swift build prints.

9. **The census reads the Kite parts (my call).** In the first pull request each tool takes a second census from the Kite source of its part: the messages that `parse_fail`, `parse_need` and the name helpers can give in `compiler/parser.kite`, the kinds of node that its dump prints, the messages of `check_report` in `compiler/checker.kite`, the runtime names in `compiler/emitter.kite`, the messages of `compiler/interpreter.kite`, and the throws of `compiler/typed.kite`. Each has to be reached by a case that the tool runs, or be on the list of those that can't be reached, with the reason. The Swift census goes with the Swift sources. A census by message is coarser than one by place where two places share a message, and the report says where.

10. **Sanitized runs of random programs keep their seeds and get pins of their own (my call).** `diagcheck matches 2000 2`, `emitcheck trees 500 2` and the others run other seeds under the sanitizers than the plain runs do, so that the sanitizers see other inputs. A random group keeps one pin file for each seed, such as `matches-2.txt`, and recording runs these groups with the plain driver. Their outputs are compared with pins too. The sanitized runs of random edits stay without pins, like the plain ones.

11. **`emit-swift` stays, and its callers need a Swift compiler (owner).** The Apple example app and the binding checks compile and call what `emit-swift` prints with `swiftc`. That uses Swift for the output, not to build or check Kite. `binding-check.sh`, `fold-check.sh` and `rules-check.sh` call it where `swiftc` exists, which is on the macOS machines through Xcode. Where it doesn't, they skip the Swift caller and print a line that says so and why, and `typed-check.sh`'s summary says which callers ran. `--no-swift` goes, because the scripts find out for themselves.

12. **No Linux job keeps a Swift compiler (my call).** The bytes that `emit-swift` prints are pinned and the same on both systems, the macOS jobs and the Apple app compile and call them, and the people who use the bindings build Apple apps. One fewer toolchain lets every Linux job prove that it has no Swift. They run in `debian:13`, and `tools/no-swift.sh`, which `seed-check.sh --no-swift` used to hold, searches the whole file system after mise has installed its tools. Two jobs of `apps.yml` can't: Android needs the runner's KVM and the web page its Chrome, and the runner's image has a Swift. They build `kite` with `build.sh` and never call Swift.

13. **`install.sh` builds from the seed (owner).** It runs `./build.sh` into a temporary file and installs it to `$PREFIX/bin`, which is `~/.local/bin` by default. It needs a C compiler and a shell, and stays POSIX `sh`. CI installs to a temporary prefix and runs the installed `kite` on an example on both systems, in the second pull request in a container without Swift.

14. **Documented behaviour becomes the Kite build's (owner).** `REFERENCE.md` and `README.md` describe what the Kite build does where the builds differ, and no behaviour changes to match Swift. The report lists each documented change for the owner.

15. **The seed and the language don't change (owner).** Neither pull request changes what `compiler/` or `runtime/` do. The second rewords the comment at the top of each part, of `compiler/main.c` and of `runtime/kite.c`, which named a Swift file as the reference, and keeps every line where it was. `./seed/update.sh` then finds the seed current after one round, at the same 1,513,527 bytes. `trials/` stays as it is.

## The checks after the second pull request

| Check | Compared with |
|---|---|
| `lexcheck`, `parsecheck`, `diagcheck`, `emitcheck`, `typedcheck`, `testcheck`: the groups of written-out inputs and of tracked files outside `compiler/` | their pins |
| the same tools on the compiler's own sources | nothing but the status and the tool's own rules; the `interpreter` groups and the fixed point cover them |
| random programs from a seed: `matches`, `trees`, `typed`, `programs`, `mutations`, `testcheck random`, and `typedcheck tokens` | their pins; `testcheck random` also against the compiled programs |
| random edits: `lexcheck random`, `parsecheck random`, `diagcheck random` and `tokens`, `emitcheck edits` and `tokens` | **nothing.** They check the status, the sanitizers and the tool's own rules, such as the form of each error |
| the `interpreter` groups | the compiled part: every tracked file for the lexer, the parser, the checker and the emitter, and sources in the tools for the typed compiler and the test host |
| the census | the cases of the tool, by message |
| `program-check.sh`, `randomcheck.py`, the examples and the compiler's tests | the interpreter in Kite against the emitter in Kite |
| `algocheck.py` | brute force in Python |
| `seed-check.sh` | the fixed point and its own pinned counts and `cksum`s |
| `expect-check.sh`, `watchcheck.py`, `compiler-check.sh`, the typed scripts | what the scripts write out |

## Known traps

- **Paths in the output.** Errors and the C of `emit-program` hold the path of the input. The tools write most inputs to temporary folders as `<n>.kite`, so the path changes with the folder and with the position of the input. For those, the pin replaces the whole path with one word, so that a case added before another doesn't change its pin. `emitcheck text` and `diagcheck json` name files with quotes, backslashes and other characters on purpose. Their name is part of the key, and only their folder becomes a word, so the escaped spelling of the name stays in the pin. A temporary folder with such characters in its own name would keep its escaped spelling and break the pins. CI's folders have none.
- **Numbers that depend on the path.** A message about the item limit can count a String that holds the path, and the folders have other lengths on macOS and Linux. CI on both systems shows whether any pin differs.
- **The generators have to give the same inputs on every Python that CI runs.** CI runs Python 3.12 in the Swift image, 3.13 on Debian, and the runner's on macOS. The reviewer generated both seed sets of all six groups with Python 3.12 and 3.13 under three hash seeds and got the same inputs. Python 3.11 can't run `parsecheck.py` at all. CI on both systems shows a generator that differs.
- **Records run in parallel.** `bootstrap-check.sh` runs groups side by side. Each pin file is written whole, through a temporary file and a rename, so two runs that record the same group can't leave half a file.
- **A reference that isn't Swift.** `bootstrap-check.sh` checks that the Swift build prints the committed seed. A build from an older commit prints an older seed, so that check, and the usage of the reference, only run when the reference is the Swift build.
- **Determinism checks.** `diagcheck ties`, `emitcheck runs` and `typedcheck runs` run Swift 20 times, because its sets have another order in each process. Without Swift they run the driver 20 times.
- **What the Swift build alone did.** `lexcheck limits` and the other `limits` groups, and `parsecheck nesting`, require Swift to accept inputs over the driver's limits, and `testcheck errors` requires Swift to find a letter in its other spelling. Those requirements go with Swift. The driver's half of each stays: it traps, and it doesn't find the other spelling.
- **The driver isn't built when the names are checked.** `namecheck.py` reads the syntax tree of each part before `bootstrap-check.sh` builds its driver, so it uses the seed's kite.
- **CI's Debian jobs have no Git.** `actions/checkout` then downloads the files without `.git`, and `git ls-files` in the tools fails. The jobs install Git first, and the sanitizer runtime for Clang.

## Checks of this change

- The first pull request's CI runs every group with the Swift build as the reference and with the pins, on macOS and Linux. The job without Swift also runs some parts with pins alone.
- After the second pull request, `./check.sh` passes on a machine and in containers with no Swift at all, and each Linux job of CI first proves that no Swift is there.
- A pin that passes can fail. For each part, one change to the Kite implementation that keeps it compiling: the lexer, the parser, the checker, the emitter, the interpreter, the test host, the typed compiler and the runtime. Each has to make its group exit with 1 for the right reason, and pass again after the change is undone.
- The summary lines of every check script, per system, from `main`'s last run and from each pull request's, compared, with a reason for each line that goes or changes.
- Times of the CI jobs before and after.

## Non-goals

- No change to the language, the runtime, the seed or `trials/`.
- No new random checks to replace the second opinion that random edits lose.
- Windows.

## Checked

### The first pull request

Locally, on Linux arm64 with the Swift build:

- `./bootstrap-check.sh` passes with the Swift build as the reference and the pins, in 2m58s, and `KITE_REFERENCE= ./bootstrap-check.sh` passes with the pins alone, in 3m53s.
- `KITE_PINS=record ./bootstrap-check.sh` takes 1m37s, and two records in a row write the same files.
- `KITE_REFERENCE= ./bootstrap-check.sh lexer typed` passes in `debian:13` with no Swift, in 55 s.
- `KITE_PINS=off` without a reference exits with 1.

Each break below was one change to the Kite implementation that still compiles. `git diff` showed it before each run. The group ran against its pins alone, exited with 1 for the reason in the last column, and passed again after the change was undone.

| Part | Change | Group | What failed |
|---|---|---|---|
| lexer | `116 -> 9` to `116 -> 10` in `lex_string` | `lexcheck edges` | 1 of 1051 pins |
| parser | `parse_fail(p, i + 1, ...)` to `i` | `parsecheck errors` | the tool's own expected places. With a kite from the last commit as the reference, the first differing line of 5 of 213 inputs |
| parser | `"%" -> 6` to `5` | `parsecheck edges` | 6 of 2462 pins |
| checker | `distance < least` to `<=` | `diagcheck files` | 2 of 62 pins. `ties` failed by its own rule, and `nesting` and `json` passed |
| emitter | `k_int(INT64_C(` to `k_int((int64_t)INT64_C(` | `emitcheck errors` | 12 of 813 pins |
| interpreter | `%` by zero says `remainder by zero` | `testcheck fixtures`, `files-1-of-4` | 3 of 14 and 6 of 124 pins |
| test host | `"\n+ actual   "` to `"\n+ actual:  "` in `run_effect_error` | `testcheck record` | 4 of 824 pins |
| typed compiler | `"func call_"` to `"public func call_"` | `typedcheck scripts` | 5 of 432 pins |
| runtime | `if (first == 0xED) high = 0x9F` to `0xBF` in `kite.c` | `emitcheck text`, `lexcheck edges` | 5 of 576 and 1 of 1051 pins |
| census | the messages of `run_effect_error`, `run_failure_error` and `run_change_error` reworded, one at a time | `testcheck coverage` | the census names the helper's message that no case has |

The review found that the census missed a message that starts on the line after `{` or after another statement, and one that follows a lambda. The last row and a fourth run, which moved the start of a message of `run_app_errors` into a `let` and reworded its end, were made after the fixes.

CI on `92bfb74`, runs 50688383011 and 50688382983, passed on every job. Each group of `bootstrap-check.sh` compared the driver with the Swift build and with the pins on macOS and on Linux, and `Linux seed, no Swift` also ran the lexer and the typed compiler with the pins alone.

| Job | `main` at `ce6fed3` | `92bfb74` |
|---|---|---|
| macOS compiler, lexer to test host, typed | 12m22s | 13m13s |
| macOS compiler, interpreter files, interpreter and test host with sanitizers | 11m30s | 7m03s |
| macOS compiler, lexer, parser and checker with sanitizers, record 2 | 9m46s | 9m53s |
| Linux compiler, lexer to test host, interpreter files 1 and 2 | 8m22s | 7m19s |
| Linux compiler, record, checker, typed and other sanitized parts | 8m06s | 12m29s |
| macOS compiler, emitter with sanitizers, record 1 | 7m34s | 8m31s |
| Linux compiler, sanitized emitter, interpreter and test host, interpreter files 3 and 4 | 6m24s | 7m43s |
| Archives on macOS | 4m59s | 5m01s |
| Linux seed, no Swift | 4m22s | 7m41s |
| macOS | 4m14s | 6m35s |
| Linux | 3m18s | 4m20s |
| Archives on Linux | 2m37s | 2m51s |
| Apps: iOS and macOS | 9m23s | 10m14s |
| Apps: Android | 5m39s | 5m07s |
| Apps: Linux | 1m40s | 1m36s |
| Apps: Web | 1m19s | 1m15s |

The machines were slower in that run. On `c941446`, before the review's fixes, which touch only the tools, the Linux record job took 8m05s and the slowest job 11m09s. In `92bfb74`'s Linux record job every group finished about 1.6 times later than in `c941446`'s, the first as much as the last. On macOS `seed-check.sh`, which neither commit changes, took 65 s against 45 s on `main`. `Linux seed, no Swift` has one more step: the lexer and the typed compiler against their pins alone took 2m31s.

The summary lines of every check script, per system, against `main`'s last run, 50673476363 and 50673476426:

- 154 lines gain a clause and nothing else: `; N outputs match their pins` (108), the same with `and N that change with the compiler or with the files have none` (32), and the second census, `They have the messages of N places in compiler/<part>.kite...` (12, for the parser, the checker and the typed compiler) and `So are the messages of...` (2, for the interpreter).
- The fixed point says `from the Swift kite` where it said `from the Swift emitter`, because the line now names whichever kite printed the C.
- One line is new: the typed compiler's limits from the pins-only run of `Linux seed, no Swift`, `an error after a function with more than 20000000 bytes of C`. Without Swift it can't name Swift's size.
- No line goes. Two lines of apt's `debconf` warnings differ in the version of Perl, which isn't a check.

### The second pull request

Locally, on Linux arm64:

- `KITE_PINS=record ./bootstrap-check.sh` with the Kite build takes 2m49s and changes none of the 28,008 pins.
- In `debian:13` with no Swift, `tools/no-swift.sh` passes. Then `./check.sh` passes, `PREFIX=/tmp/k ./install.sh` installs a `kite` that passes `examples/todos.kite`, and `./seed-check.sh --no-swift` passes, in 326 s together. The three binding scripts print `skipped the Swift caller, because there is no swiftc`.
- `./apps-check.sh linux` and `./apps-check.sh cases` pass, with `kite` built by `generate.sh`.
- `./seed/update.sh` finds the seed current after one round, after the comments in `compiler/` changed.
- With `build/kite` removed and no `KITE`, `compiler-check.sh` and `expect-check.sh` build it and pass. `install.sh` works with a space in `PREFIX` and leaves nothing behind when a step fails.

The eight breaks of the first pull request, run again with no Swift code in the tree, fail the same pins: 1 of 1051, 6 of 2462, 2 of 62, 12 of 813, 3 of 14, 4 of 824, 5 of 432 and 5 of 576.

CI on `7d7b25d`, runs 50692269394 and 50692269446, passed on every job. The first push failed the Apple app: Xcode runs `generate.sh` without `SDKROOT`, and the `cc` on its PATH then finds no headers. The app's pre-build step now builds `kite` with `CC="xcrun --sdk macosx cc"`.

| Job | `main` at `ce6fed3` | `7d7b25d` |
|---|---|---|
| macOS compiler, lexer to test host, typed | 12m22s | 11m21s |
| macOS compiler, interpreter files, interpreter and test host with sanitizers | 11m30s | 8m07s |
| macOS compiler, lexer, parser and checker with sanitizers, record 2 | 9m46s | 8m09s |
| Linux compiler, lexer to test host, interpreter files 1 and 2 | 8m22s | 8m34s |
| Linux compiler, record, checker, typed and other sanitized parts | 8m06s | 11m09s |
| macOS compiler, emitter with sanitizers, record 1 | 7m34s | 5m17s |
| Linux compiler, sanitized emitter, interpreter and test host, interpreter files 3 and 4 | 6m24s | 6m01s |
| Archives on macOS | 4m59s | 2m46s |
| Linux seed, no Swift | 4m22s | 6m45s |
| macOS | 4m14s | 5m22s |
| Linux | 3m18s | 4m04s |
| Archives on Linux | 2m37s | 3m45s |
| Apps: iOS and macOS | 9m23s | 9m09s |
| Apps: Android | 5m39s | 4m55s |
| Apps: Linux | 1m40s | 2m40s |
| Apps: Web | 1m19s | 0m54s |

No job builds Swift any more. The two jobs over 10 minutes wait on one group: `checker, in the interpreter`, which runs `compiler/checker.kite` inside `kite test` on every tracked file. With Swift, the Swift build's interpreter ran it, and on `c941446`'s Linux record job it ended after 360 s. The driver's own interpreter takes 593 s for the same work. The typed compiler's `interpreter` group went from 153 s to 286 s the same way. Moving the checker to another job would take that group with it, so the jobs stay as they are.

The summary lines, per system, against `main`'s last run:

- 122 lines gain `; N outputs match their pins`, 28 of them with `and N that change with the compiler or with the files have none`.
- The groups with a census say `give the pinned ...` instead of `give the same ...`, and name the messages of `compiler/<part>.kite` instead of the places in `Parser.swift`, `Checker.swift` and the typed compiler in Swift.
- Random edits say `run, with no pins and no reference to compare with` instead of `give the same result`. Their counts moved a little, such as 98 instead of 97 edits with no errors, because the edits draw from the tracked files and the comments in `compiler/` changed.
- The lines that compared two builds no longer do. `10 programs run out of 32 MB in both builds` is now `10 programs run out of 32 MB`. The parser's nesting line drops `Swift parses them`. The typed compiler's limit says `more than 20000000 bytes` instead of Swift's 23958627. The test host compares `the interpreter and compiled, and the pinned one` instead of `both interpreters`. `run by the Swift interpreter` is now `run by the interpreter of KITE`. Two spellings of a letter `differ` instead of `differ only here`.
- The fixed point names `the seed's kite` instead of `the Swift emitter`, and `the seed's kite prints the committed seed` replaces `the Swift kite prints the committed seed`.
- The emitter's line counts 338493 bytes of source instead of 338729, from the shorter comments. The C is 1513527 bytes in both.
- Gone: the census of `Interpreter.swift` and `Runner.swift`, which the census of `compiler/interpreter.kite` replaces, and on Linux `typed-check: ... works from C, Swift, TypeScript and Node`.
- New on Linux: `binding-check`, `fold-check` and `rules-check: skipped the Swift caller, because there is no swiftc`, `typed-check` adds `and not from Swift, because there is no swiftc`, and `no-swift:` replaces `seed-check:` for the three lines of the absence proof. On macOS `typed-check` names `build/kite` instead of the Swift build.
- One timing line moves from run to run: the worst loop took 11 times as long for 8 times the rounds, against 9.
- The rest is apt's output in the containers: ImageMagick 7 in `debian:13` instead of 6 in the Swift image, and no `find: '/usr/lib/python3'`.
