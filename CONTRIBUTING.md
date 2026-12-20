# Contributing

Kite is an early spike and the language still changes. Open an issue before starting a large change, such as new syntax or a new compiler feature, so we can agree on the design first. Small fixes and documentation corrections can go straight to a pull request.

## Set up

Follow "Build" in the [README](README.md), then run the full check:

```sh
mise install
./check.sh
```

CI runs the same checks on macOS and Linux, split into jobs. `./check.sh` with the names of parts, such as `./check.sh lexer checker`, checks those parts of the compiler that is written in Kite. `lexer-sanitized` and so on run a part with the sanitizers, and `interpreter-files-1` to `-4` compare the reports of whole files, each with a quarter of the sets of flags. `host` runs app cores, `--record` and `watch`, and `record-sanitized-1` and `-2` run `--record` with the sanitizers, each on half of the files. `./seed-check.sh` checks the `kite` that a C compiler builds from the seed, and `./check.sh programs` everything else. Linux runs these in sixteen jobs, which [ci.yml](.github/workflows/ci.yml) lists, and macOS in five. The seed job on Linux runs twice, with GCC and with Clang, in a container without Swift. Two more jobs run `./dist-check.sh`, which builds the release archives. A pull request needs all of them to pass. Keep each job under 7 minutes, because GitHub's machines can take almost twice as long from one run to the next.

## Rules for a change

- **Every example runs as a test.** Code shown in [REFERENCE.md](REFERENCE.md) and the README has to pass `kite test` as written. Run it before you commit it.
- **Keep the counts in step.** `check.sh` holds the number of tests in each example file. Change the count when you add or remove a test.
- **Read what `--record` wrote.** `kite test --record` fills in missing expected values and replaces wrong ones, so a bug can be recorded as the expected answer. Check the diff before you commit it.
- **A change to the typed compiler needs a check on both hosts.** Its checks call each compiled function from Swift natively and from Node as WebAssembly. Add your case to the matching script, or add a script and call it from `check.sh`.
- **A message or a built-in lives in two places.** The interpreter and `runtime/kite.c` have to agree, and so does `compiler/interpreter.kite`. Add a passing test to `fixtures/programs.kite` and one to `fixtures/failures.kite` for each new message. For the test host, use `fixtures/apps.kite`, `fixtures/rollback.kite` when an update fails, and `fixtures/app-failures.kite`.
- **A change to the runtime needs many random programs.** `check.sh` runs `tools/randomcheck.py` with one seed. Run it with other seeds before you open the pull request, and teach it any new operation.
- **A change to the interpreter is made twice.** `Interpreter.swift` and `compiler/interpreter.kite` have to give the same report under every budget, so they count the same steps in the same order. `tools/testcases.py` has a pinned source for each message in `Interpreter.swift` and `Runner.swift`, the steps that small programs and updates take, what a failed update leaves behind, and the bytes that `--record` writes. `tools/testcheck.py` fails when a message has no source. A change to how a list, Dict or Set changes in place needs a loop in `GROWTH`, which fails when the work grows with the square of the size. `fixtures/interpreter.kite` takes tests of the language whose value is worth comparing.
- **A change to the lexer, the parser, the checker or the emitter is made twice.** `Sources/kite/Lexer.swift` and `compiler/lexer.kite` have to print the same tokens and the same errors, and `Parser.swift` and `compiler/parser.kite` the same tree and errors. A new field or case in `AST.swift` also goes in `AstDump.swift`. `Checker.swift` and `compiler/checker.kite` have to print the same diagnostics in the same order. So does the prelude, which is in `Runner.swift` and in `check_prelude`. `ProgramCompiler.swift` and `compiler/emitter.kite` have to print the same C, and `fixtures/emitted.c` holds the C of one sample, so change that file too when the C changes. `tools/parsecheck.py` needs a source for each place in `Parser.swift` that can fail, and `tools/diagcheck.py` one for each place in `Checker.swift` that reports. `tools/emitcheck.py` needs a small source for each kind of node and each runtime name that `ProgramCompiler.swift` writes. Sort what comes out of a Swift set or dictionary before it reaches the output, because its order changes from run to run. `bootstrap-check.sh` compares the two, and checks that the compiler compiles itself to the same C. It also holds the number of `.kite` files in the repository and of tests in `compiler/`, so change those counts when you add or remove one.
- **A change to `runtime/` or `compiler/main.c` has to build for WebAssembly too.** `dist-check.sh` builds every archive twice, runs the ones that can run on the machine, and fails if two builds differ. The WebAssembly build has its own branches under `#ifdef __wasi__`, so build and run it after a change to threads, files, signals or `setjmp`. Never put a date, a time or a path in a binary.
- **A change under `compiler/` needs a new seed.** Run `./seed/update.sh` and commit `seed/compiler.c` with the change. It needs only a C compiler, and goes on until the compiler prints the C that it was built from, also when you change the emitter's own output. Never edit the seed by hand. If the old seed can't compile the new code, or no longer fits `runtime/`, build the Swift `kite` first and run `./seed/update.sh .build/release/kite`. `bootstrap-check.sh` and `seed-check.sh` fail on a stale seed.
- **`seed-check.sh` has numbers of its own.** It holds how many tests pass and fail in each example, fixture and trial core and in `compiler/`, the number of `.kite` files and of errors in them, the `cksum` of all the reports, and the counts and `cksum` of the two reports that differ from the compiled program's because of a step budget. It prints the new number when one is wrong. Change it once `program-check.sh` and `bootstrap-check.sh` pass.
- **Scripts that run without Swift stay POSIX `sh`.** `build.sh`, `seed-check.sh`, `seed/` and `tools/small-programs.sh` may use a C compiler and a shell, and no jq, mise or Python, except for the last step of `seed-check.sh`.
- **Code in `compiler/` follows its conventions.** The [lexer's design](docs/specs/2026-12-19-kite-lexer-design.md) lists them. Enum cases and functions have a prefix for their part, because the parts are joined into one program. `tools/namecheck.py` checks the names.
- **A change to the language needs a line in the reference.** `REFERENCE.md` is the only page an agent gets, so anything it doesn't say, an agent has to guess.
- **`--record` and `watch` run on copies.** A check or a script that uses them copies the file to a temporary folder first, and stops each `watch` that it starts, also when it fails.
- **Leave `trials/` as it is.** Those folders record what an agent was given and what it wrote on that date.

## License

Kite is licensed under the Apache License 2.0. By opening a pull request you agree to license your contribution under the same terms.
