# Prebuilt binaries and a WebAssembly build

The seed design left out prebuilt binaries, a release and a WebAssembly build. This adds all three, except for Windows.

## Decisions

1. **`dist.sh` builds from the seed with the pinned Zig.** The targets are macOS arm64 and x86_64, Linux arm64 and x86_64 (static, with musl), and `wasm32-wasi`. The flags are those of `cross-check.sh` plus `-O2 -s`, with warnings as errors. It writes `kite-<version>-<target>.tar.gz` and `SHA256SUMS`.
2. **The archives are reproducible.** `tar` sorts the names, sets the owner to 0 and the time to the last commit's, and `gzip -n` leaves out its own. Neither the binaries nor the archives hold a path, a date or a user name. Two builds give the same bytes, one of them from a copy of the sources in another folder.
3. **`install.sh` is unchanged.** There is no release to download from yet, so an opt-in path would point at nothing.
4. **The release workflow is its own file.** It starts by hand or on a tag that starts with `v`, builds on Linux, runs each archive on Linux x86_64, Linux arm64, macOS arm64 and macOS x86_64, and on a tag makes a draft release. Nothing publishes by itself.
5. **`dist-check.sh` has two jobs of its own in `ci.yml`, on Linux and macOS.** It builds ten binaries and takes three minutes, which put the two jobs of `check.sh programs` over seven minutes when it ran inside them. It builds twice, checks the sums, the files and the first bytes of each, and runs what the machine can run.

## WebAssembly

The three stops of the seed design were real, and each has a small answer.

- **`setjmp`.** `-mexception-handling -mllvm -wasm-enable-sjlj` turns it into WebAssembly exceptions and calls to `__wasm_setjmp`, `__wasm_setjmp_test` and `__wasm_longjmp`, which Zig's libc doesn't have. [runtime/wasm-setjmp.c](../../runtime/wasm-setjmp.c) is the answer, in a short file. It is a file of its own, because the compiler produces an invalid module when the file with the `setjmp` calls also defines these functions. `build.sh` takes it as `EXTRA`.
- **Threads.** `on_large_stack` calls the function when `__wasi__` is defined.
- **The stack.** The linker sets it to 64 MB (`-z stack-size`), and the runtime reads `__stack_low` and `__stack_high`, so the two can't disagree.
- **Files.** `main.c` has no `mkstemp`, `fchown` or `fchmod` for WASI, so it gets a counter-named temporary file and two no-ops. `signal.h` is left out. `--record` and `watch` work.

The engine needs the legacy exception opcodes, which Zig 0.15's LLVM emits. Node 24 and 25 run the module, and Node 22 crashes on it, so `kite.mjs` refuses to run there. A future engine that drops the legacy opcodes needs a Zig whose LLVM emits `exnref`.

The engine's own call stack is what limits recursion, not the 64 MB. A program that nests 99,990 calls runs under Node's default limit, and one that nests 200,000 fails with the message of the native build, "recursion is deeper than 100000 calls".

## Windows

It doesn't build, and nothing was tried past reading the errors. `main.c` uses `realpath`, `fchown`, `fchmod`, `fsync`, `mkstemp`, `st_mtim` and `SIGXFSZ`, which MinGW lacks or names differently. Standard output would also have to be set to binary mode, because the reports are compared byte for byte. No machine here runs Windows, so a port would need `windows-latest` in the workflow to be checked.

## Not checked

- The macOS binaries were built here and never run here. The first run is on the macOS runners of the release workflow and of CI.
- Linux x86_64 never ran on a machine here, which is arm64 without an emulator. The runners of the release workflow and of CI run it.
