# The lexer in Kite: plan

Goal: the compiled `compiler/lexer.kite` prints the same bytes and exits with the same status as `kite dump-tokens`, on every `.kite` file in the repository, on files that fail to lex, and on random edits. The design is in [2026-12-19-kite-lexer-design.md](2026-12-19-kite-lexer-design.md).

## Constraints

- `bytes()` and `decode_utf8()` are the only additions to the language.
- The typed modes and the output of `emit-program` don't change.
- `trials/` is read and never written. `examples/apps/`, `apps-check.sh` and its workflow belong to another change.
- The scripts run on macOS's bash 3.2 and on Linux.

## Review focus

UTF-8 repair in C against Swift, ownership across the trap target in `k_call_strings`, byte offsets and columns after escapes, and checks that can't fail.

## Changes from review

A different model, gpt-6.3-astra, reviewed the spec and plan against the source. This section wins over the tasks below.

Accepted:

- `calls.c` recurses too deep only in the plain build, and checks for leaks only around calls that return.
- `k_call_strings` takes its own reference to the function. Without it the call frees a static object, which a prototype did. It sets the trap target before anything can trap, clears it at the end, copies the result before it lets go of the value, and ends the apps on every path.
- `KText.bytes` is a plain `char *`, so a caller can free it without a cast.
- The size limit applies to every value the lexer makes, not only to the source and the dump. Each way to reach it has a case.
- Three bytes can't finish a character of four, so the passing fixture adds sequences of four bytes after each class of first byte, and exact results for the boundaries.
- The error cases pin the whole output. The file group needs one `eof` token per file. The interpreter group pins its number of tests.
- `tools/lexcheck.py` finds the files itself, with `git -c safe.directory=<root> ls-files -z`, because a shell can hide a failing `git`. The script works in a container whose checkout belongs to another user.
- The runtime changed, so `tools/randomcheck.py` runs by hand with more seeds.
- `examples/language.kite` gets new lines in an existing test, so no count changes.
- The pinned dump comes with task 3.

Declined:

- Dropping the bare String return from `k_call_strings`. The task asks for a function that returns a String. The fixture has one.

Tasks 4 and 5 became one commit, because both are in `tools/lexcheck.py`.

## Tasks

### 1. Byte access

Files: `Sources/kite/Interpreter.swift`, `runtime/kite.c`, `fixtures/programs.kite`, `fixtures/failures.kite`, `examples/language.kite`, `tools/randomcheck.py`, `REFERENCE.md`.

`s.bytes()` takes no arguments and checks the item limit. `xs.decode_utf8()` takes no arguments, traps with `decode_utf8 needs a list of bytes, Ints from 0 to 255, found X` and checks the size of the result. The passing fixture decodes every sequence of three bytes from a set that covers each class of UTF-8 byte, and pins a checksum of the results. The random generator learns both members, with ASCII text.

Check: the new tests fail before the change. `program-check.sh` passes after it.

### 2. Calling Kite from C

Files: `runtime/kite.h`, `runtime/kite.c`, `fixtures/calls.kite`, `fixtures/calls.c`, `bootstrap-check.sh`, `check.sh`.

`k_call_strings`, `KITE_NO_MAIN`, and one helper that starts the large stack for both the tests and a call.

Check: `bootstrap-check.sh` builds and runs `calls.c` with and without sanitizers.

### 3. The reference dump

Files: `Sources/kite/TokenDump.swift`, `Sources/kite/main.swift`.

Check: a hand-written dump for a small file, pinned in `tools/lexcheck.py`.

### 4. The lexer and the driver

Files: `compiler/lexer.kite`, `compiler/main.c`, `tools/lexcheck.py`, `bootstrap-check.sh`.

Check: the files, errors, edges, interpreter and own-test groups of the design. Every error in the design's table, the unreadable file and the size limit have a case.

### 5. Random edits

Files: `tools/lexcheck.py`, `bootstrap-check.sh`.

The tool edits bytes of the tracked files from a seed and compares both lexers. It fails if the inputs didn't include a file that lexes and each of the errors. By hand, run a much larger pass.

### 6. Break each check once

In a copy of the repository: `<=` lexes as `<` and `=`, a column is one off, one error message changes, `decode_utf8` in the C runtime changes, and the pinned file count changes. `bootstrap-check.sh` has to exit 1 each time. Record the results in the design under "Checked".

### 7. Documentation

`README.md`, `REFERENCE.md` and `CONTRIBUTING.md`. Run every command and example shown.

### 8. Review and PR

`sol-loop` on the diff from `origin/program-host`, then a PR with that base. Read both CI logs for the summary lines.
