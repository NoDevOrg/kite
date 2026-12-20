# The seed: building kite with only a C compiler

> Since [the deletion of Swift](2026-12-20-delete-swift-design.md), the Swift sources this design names are gone, and the checks compare with pins in `fixtures/pins/` instead.

## Why

The aim is a Kite that builds and runs without Swift. The [emitter](2026-12-19-kite-emitter-design.md) completed a compiler, written in Kite, that compiles itself to the same C. That C was thrown away after each run, so the first compiler still came from Swift. This change commits the C as a seed. Anyone with a C compiler can then build `kite` from it.

## What exists

- `bootstrap-check.sh` joins the four parts of `compiler/` and proves the fixed point on each run.
- `compiler/main.c` is the driver. It has `dump-tokens`, `dump-ast`, `check`, `check --json` and `emit-program`.
- `runtime/kite.c` and `runtime/kite.h` are the runtime. The README says that they need Clang. No check builds them with another compiler.
- `tools/algocheck.py` runs the Swift-built `kite` and `clang`, and takes no other.

## Decisions

1. **No language change, no change to what the emitter prints, no Swift source deleted (coordinator).** The interpreter, `kite test` and the typed mode are not ported.
2. **The seed is `seed/compiler.c` (my call).** It is what `emit-program` prints, byte for byte, for the joined source under the path `compiler.kite`. The name says what it is, because `runtime/kite.c` already exists. `.gitattributes` marks it as generated and stops git from changing its line ends. The emitter already prints a header comment.
3. **`seed/join.sh <folder>` is the only place with the order of the parts and the path (coordinator for one place, my call for the script).** It writes `<folder>/compiler.kite`. Everything that compiles the compiler runs in that folder and passes the path `compiler.kite`. `bootstrap-check.sh` uses it too.
4. **`seed/update.sh [kite]` regenerates the seed (coordinator).** See "Changing the compiler".
5. **`build.sh [output] [compiler.c]` builds `kite` (my call for the form).** The second argument is for the other scripts. It is a POSIX shell script, because a Makefile would need one more tool. It honours `CC`, with arguments in it, and `CFLAGS`, and writes `build/kite` unless told otherwise. `./build.sh ~/.local/bin/kite` installs it. `install.sh` still installs the Swift build.
6. **The binary names what it can't do (coordinator).** `test`, `watch`, `emit-c`, `emit-header`, `emit-swift` and `emit-ts` print one sentence on stderr and exit with 2.
7. **GCC and Clang, `-std=gnu11` (coordinator).** See "What the C needs".
8. **`seed-check.sh` needs a C compiler and a POSIX shell (coordinator for the contents, my call for `sh`).** Without Python it skips one step and says so. With `--no-swift` it first fails if there is a Swift on the machine.
9. **The Swift direction of the staleness check is in `bootstrap-check.sh` (my call).** That script already has the C from the Swift emitter, so it is one `cmp`, in the emitter part. The seed direction is in `seed-check.sh`.
10. **`cross-check.sh` is separate, and part of `./check.sh programs` (my call).** It needs the pinned Zig, and the job without Swift installs no mise.
11. **One checksum pins every report (my call).** The counts come first, for a clear message. Then `cksum` of all reports without their timing pins the text of each message and its place. `program-check.sh` compares the same reports with the interpreter's under Clang, so the checksum says that another compiler or C library changes none of them. The random programs of `program-check.sh` need the interpreter and stay there.
12. **No prebuilt binaries, no release, no Wasm build (coordinator).**

## What the C needs

The README said Clang. GCC 13 compiled the seed, the driver and the runtime with `-Wall -Wextra -Werror` at `-O0` to `-O3` before anything changed, and the reports of all fixtures were the same as the interpreter's.

GCC 14 and 15 needed one fix. They build the seed without a warning, but not the C for `failures.kite`. The inline functions of `kite.h` check a value's kind and then follow its pointer. Where GCC knows that the kind is an Int, it warns with `-Warray-bounds` about the branch that doesn't run. In 150 files, most of them random programs, GCC 14 warned about 17 and GCC 15 about 61. GCC 13 and 16 warned about none, and GCC 11 and 12 about none of the 18 that aren't random. A pragma turns that warning off for the inline functions of `kite.h`, and then none of the 150 has a warning. `kite.c` and the emitted code keep it. The emitted C didn't change.

What the code uses beyond ISO C11:

| Use | Where | Needs |
|---|---|---|
| `{}` as the initializer of a flexible array member | `K_FUNCTION` in `kite.h` | GNU C. C23 allows `{}` but not for a flexible member |
| `__attribute__((unused))` after a label | the emitted C | GNU C |
| `__builtin_add_overflow`, `_sub_`, `_mul_`, `__builtin_clzll`, `__builtin_frame_address` | `kite.c` | GCC 5 or later, or Clang |
| arrays with a variable length | `k_call_labeled` in `kite.c` | C11 makes them optional. GCC and Clang have them |
| pthreads, `pthread_attr_setstacksize` with 1 GB, `clock_gettime` | `kite.c`, `main.c` | POSIX, 64-bit addresses. glibc, musl and macOS accept a stack of that size |
| a stack that grows down, and comparing a frame's address with a limit outside any object | `stack_floor` in `kite.c` | not defined by ISO C. Holds on every target here |
| a pointer in a `V` written as one struct pointer and read as `KObj *` | `kite.h` | all struct pointers with one form, and the head as the first member |
| `const char *` read with `va_arg` where a `char *` was passed | `run_http` and `trap` in `kite.c` | the same form for both, which every target here has |
| 8-bit bytes, ASCII, `int` of 32 bits or more, `int64_t` | throughout | every target here. Nothing depends on the byte order |

`-std=c11` works too, because both compilers accept the extensions in that mode without `-Wpedantic`. `-std=gnu11` says what is true, so the scripts here use it. The statement expressions that the README mentions belong to the typed mode.

`setjmp` follows the standard's rule. No local that changes after `setjmp` is read after the jump, except through a pointer to another object. The trap's target is a global, so one process runs one call at a time.

## Changing the compiler

`seed/update.sh` starts from the committed seed and needs only a C compiler. It builds a `kite`, lets it compile `compiler/`, builds the next `kite` from that C, and goes on until a `kite` prints the C that it was built from. Only then does it write the seed.

- No change to `compiler/` shows after one round.
- A change that leaves the emitter's output for old code alone takes two. The first round gives the new seed and the second confirms it.
- A change to what the emitter prints takes three. The first `kite` has the old emitter, so it prints the new source in the old form. The `kite` built from that has the new emitter and prints the new form, and the third round confirms it.

From the Swift build it takes two, because the Swift emitter already has the new form. It stops with an error after five rounds without agreement, and then the old seed stays.

The seed reproducing itself doesn't mean that Swift agrees. A change to `compiler/emitter.kite` that isn't made in `ProgramCompiler.swift` converges, and `bootstrap-check.sh` still fails. Its message names both causes.

The committed seed can also be too old. `compiler/` may use syntax that the seed doesn't know, or `runtime/` may have dropped a function that the seed calls. `build.sh` or the first round then fails, and the script says to start from the Swift build with `seed/update.sh .build/release/kite`. It goes through the same rounds. Once the Swift sources are gone, such a change takes two commits. The first teaches the compiler the feature and updates the seed, and the second uses it.

## Checks

**Stale or edited seed.** Two directions, and both name the command to run.

- `bootstrap-check.sh` compares the seed with what the Swift `kite emit-program` prints.
- `seed-check.sh` builds `kite` from the seed and compares the seed with what that `kite` prints for the current `compiler/`. Then it builds a second `kite` from that output and compares again.

An edit that changes no byte of the C, such as a comment at the end of a line, leaves the seed current. The seed direction alone can't find a seed that was made to reproduce itself with something added. The Swift direction can, as long as Swift is there.

**`seed-check.sh`**, with only the `kite` from the seed:

- the fixed point, with the size and `cksum` in the line it prints
- `kite check` on every `.kite` file in the checkout, with pinned numbers of files that are clean and of errors in the five that continue another file
- `kite check` on an error from the lexer, the parser and the checker, `check --json` on the one from the lexer, and `emit-program` on the one from the checker and on a missing file, with the whole output and the status pinned
- the five examples, the fixtures and generated sources of `program-check.sh`, the two trial cores and the compiler's own tests, each compiled, run, and compared with pinned counts and exit status, and then all reports with the checksum
- one sentence and status 2 for each command that needs Swift
- `tools/algocheck.py` with `KITE` set to the new binary, and `CC` and `CFLAGS` to its compiler and flags. The tool ignored the exit status of the program it runs, and now requires the one that fits the report

The generated sources move to `tools/small-programs.sh`, which both scripts run.

**`cross-check.sh`** runs `build.sh` with `zig cc` for x86_64 and aarch64, Linux with musl and macOS, and checks the kind of each file. The one that fits the host has to reproduce the seed.

**CI.** A job in `debian:13` with GCC and one with Clang run `./seed-check.sh --no-swift`. Neither installs mise. A macOS job runs `./seed-check.sh` with the system's compiler, where Swift is installed, as its name says. The six existing jobs stay. `cross-check.sh` goes into the two that run `./check.sh programs`, which have the most time left.

`--no-swift` prints what it finds for `swift` and `swiftc` on the PATH, then looks for programs and links named `swift`, `swiftc` or `swift-frontend` in the whole file system. That includes the folders that GitHub mounts from the runner, such as its tool cache. It also fails when it can't read a part of the file system.

## Errors

| What | Who reports it | Exit |
|---|---|---|
| the C compiler fails or doesn't exist | `build.sh` passes its message and status on | not 0 |
| more than two arguments for `build.sh`, more than one for `seed/update.sh`, not exactly one for `seed/join.sh` | the script, with its usage | 2 |
| the seed doesn't build, or can't compile `compiler/` | `seed/update.sh`, `seed-check.sh`, with the command that starts from Swift | 1 |
| no agreement after five rounds | `seed/update.sh` | 1 |
| the seed differs | `bootstrap-check.sh`, `seed-check.sh`, with the command | 1 |
| Swift is there with `--no-swift` | `seed-check.sh` | 1 |
| a command that needs Swift | `kite` | 2 |

## WebAssembly

A trial with Zig 0.15.2 and `wasm32-wasi`. Nothing of it was committed then, and [the design of 2026-12-20](2026-12-20-prebuilt-binaries-design.md) answers each stop. In the order in which they stop a build:

1. **`setjmp`.** Zig's `setjmp.h` for WASI refuses to compile without `-mllvm -wasm-enable-sjlj`. With it, the code needs `__wasm_setjmp`, `__wasm_longjmp` and `__wasm_setjmp_test`, which Zig's C library doesn't have, and an engine with WebAssembly exceptions.
2. **Threads.** The link fails without `pthread_create`, `pthread_join` and the functions for a thread's attributes. Zig has none of them for WASI, with or without `-pthread`. The runtime needs the thread only for its large stack, so a Wasm build would call the function directly.
3. **The stack.** 1 GB below the first frame is outside a 32-bit address space that starts with the stack, so `stack_floor` would wrap around. The linker has to set the stack's size, and the limit has to follow it. This is from reading the code, because no trial ran.

Files are no obstacle so far. `main.c` compiles, and with the threads replaced by stubs everything links except the three functions for `setjmp`. Reading a file at run time is untested.

## Checked

By hand on Linux on arm64 with 20 cores, unless it says otherwise. CI repeats the scripts on Linux and macOS.

**The seed.** 598,983 bytes, `cksum` 134906992. The Swift `kite`, the `kite` built from the seed, and the one built from that one's C print the same. It holds no path but `compiler.kite`, and no user or host name.

**In a container without Swift.** `debian:13`, with only the tracked files, the compiler, `libc6-dev` and, for GCC, Python.

| | GCC 14.2.0 | Clang 19.1.7 |
|---|---|---|
| `./build.sh` | 7.4 s | 3.3 s |
| size of `build/kite` | 694,496 bytes | 759,632 bytes |
| `./seed-check.sh --no-swift` | 20.7 s | 9.5 s, without `algocheck.py` |

Both exited with 0. The run with Clang was before the pragma in `kite.h`, which Clang doesn't see. Containers with GCC 15.3 and with Alpine's GCC 15.2 and musl also pass, and the checksum of the reports is the same in all of them. The seed alone also builds without warnings, and reproduces itself, with GCC 11.4 and 16.2 and Clang 14, 21 and 22.

With the address and undefined behavior sanitizers of GCC 13, the `kite` from the seed compiles the compiler and finds nothing.

**Cross-compiling.** Zig 0.15.2 builds and links all four targets without a warning. The sizes are 5.3 MB for x86_64 Linux, 4.7 MB for aarch64 Linux, and 0.6 MB for each macOS. The Linux files are static and have debug information. The aarch64 one reproduced the seed here. Nothing ran the others here.

**Each check broken once**, in copies of the repository. All exited with 1 unless the table says otherwise.

| Break | What noticed |
|---|---|
| a new first line in `lexer.kite`, seed not regenerated | both directions, with the command to run. After `./seed/update.sh` both pass |
| one letter of the seed's header comment | both directions |
| one letter of a message in the seed | both directions |
| the seed made from `./compiler.kite` | both directions |
| the parts joined in another order | both directions |
| a wrong count of passed tests, of failed tests, of files | `seed-check.sh` |
| another letter in a message of the runtime | `seed-check.sh`, by the checksum, with all counts right |
| `--no-swift` with Swift on the PATH | refused, with both paths |
| `--no-swift` with a link named `swiftc` outside the PATH | refused, with its path |
| status 1 for the commands that need Swift | `seed-check.sh` |
| a `case` that falls through | `seed-check.sh` with GCC. Clang passes |
| a variable assigned to itself | `seed-check.sh` with Clang. GCC passes |
| a call that only Linux has, `getrandom` | `cross-check.sh`, at the link for macOS. `build.sh` passes |
| a program that passes its tests and exits with 3 | `algocheck.py`, with 2 |

**`seed/update.sh`.**

- No change took one round, a new line two, and another header from the emitter three. After that last one `bootstrap-check.sh` failed, because the Swift emitter hadn't changed.
- With a runtime function renamed, the old seed didn't build. With a character that the language doesn't have, the old seed couldn't compile the source. Both printed the command that starts from Swift, and left the seed as it was.
- With the limit at two rounds, the header change stopped with an error and left the seed as it was.

**CI.** The three seed jobs passed on the first push: Debian 13 on x86_64 with GCC 14.2 and with Clang 19.1, and macOS on arm64 with Apple Clang 21. The size and `cksum` of the seed and the checksum of the reports are the same as here. Both Linux logs have `no swift on the PATH`, `no swiftc on the PATH` and the line for all folders. `cross-check.sh` also ran the x86_64 Linux file on Linux and the arm64 macOS file on macOS. Nothing has run the x86_64 macOS file.

The seed jobs took 1m35s with GCC, 1m23s with Clang and 19 s on macOS. The same job can take almost twice as long on another of GitHub's machines. `Linux emitter` went from 6m03s to 9m26s in that run, and every step of it was 1.8 times slower, the Swift build too, which this change doesn't touch. At that speed `Linux front` passes 10 minutes. It took 8m28s before, so it needs a split of its own, which isn't part of this change.

**What this doesn't cover.** The commands need a 64-bit host where the stack grows down. `check` in a seed-built `kite` is compared with Swift's only by `bootstrap-check.sh`, on a driver built from the same C with Clang. No compiler newer than the ones listed was tried, and a new one can bring new warnings. `build.sh` doesn't use `-Werror`, so those wouldn't stop it. A seed that reproduces itself and adds something would pass once no Swift is left to compare with.

## Code review

gpt-6.2-sol reviewed the diff from `kite-emitter` in two rounds and approved `a24273c`. All findings were accepted.

- `algocheck.py` ignored the `CFLAGS` that `seed-check.sh` hands to every other build. It uses them now.
- The design claimed a check of `check --json` that didn't exist. It exists now.
- The table of errors gave `build.sh` one argument, and it takes two. The list of error checks was vague. Both are corrected.

## Not in this change

- The interpreter, `kite test`, `kite watch` and the typed mode in Kite.
- Deleting Swift sources.
- Prebuilt binaries, a release, a Wasm build.
- A runtime in strict ISO C, or for MSVC or 32-bit targets.
- A change to the emitted C or to `install.sh`.
