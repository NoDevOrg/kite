# Example apps plan

Spec: [2026-12-19-example-apps-design.md](2026-12-19-example-apps-design.md).

**Goal.** Five small apps whose checkout button is decided by compiled `examples/rules.kite`, each with a test that can fail.

**Architecture.** `generate.sh` writes `rules.c`, `rules.h`, `rules.swift`, `rules.ts` and `rules_names.h` into a platform's `generated/` folder. Each app has a small cart type that holds the controls' state and calls the rule. The UI reads the cart. The test reads `cases/cases.txt` and drives the same cart type.

**Constraints.** Don't touch `Sources/`, `check.sh`, the existing `*-check.sh`, `ci.yml`, `trials/` or the root `mise.toml`. Commit no generated file. Use `dev.kite.examples.checkout` as the identifier. Name no private product.

**Review focus.** The ABI facts in the spec, the JNI types, how each CI job gets `kite`, and whether each test can fail.

## Changes from review

GPT-6.3 Astra reviewed the plan against the code and confirmed the export names, record results, list passing, JNI types and ABI list. These changes win over the tasks below.

1. Reordering an input record's fields is a compile error in Swift. Checked here with `swiftc`. The reviewer suggested generating Swift factory functions. Declined: that is a second Swift emitter written in awk to hide a limit of the real one. Spec decision 14 records the limit, and task 8 expects that compile error.
2. The interpreter check filters out lines with quantity zero, as the apps do.
3. XcodeGen lists the generated files by name and the script phase declares them as outputs. Gradle makes every CMake task depend on generation. The Docker step mounts the checkout, sets `KITE` to an absolute path and runs the binary on the host before anything uses it.
4. The interpreter check is its own step after the Linux app's tests. In task 8, read each job's log for the failed cart assertion. `ci.yml` also runs `rules-check.sh`, which pins the same answers and a fixed field order, so it goes red too and isn't the verdict for these apps.
5. The Linux UI check sets the switch in code and asserts the button's label and sensitivity. `linux/window.c` builds the window so both the app and `linux/ui_test.c` can use it. Screenshots are extra.

A static `kite` from `swift:6.2` was built and run here on the arm64 host. CI does the same on x86_64.

## Case table

Columns separated by spaces: `name signedIn card lines items waiting blocked label disabled`. `card` is `none`, `cardValid` or `cardExpired`. `lines` is `-` or a list such as `2:inStock,3:backordered`. A `#` starts a comment line. The order limit is 10 in every app and every case. Rows cover each of the seven labels, the order of precedence, the boundary at 10 and 11 items, a sold-out line with quantity zero, an absent card, a blocked cart and an empty cart.

## Tasks

1. **Spec and plan.** Commit both after review.
2. **Generation and the interpreter check.** `examples/apps/generate.sh`, `examples/apps/names.awk`, `examples/apps/cases/cases.txt`, `apps-check.sh cases`, `.gitignore`. Check: the interpreter passes 3 tests plus one per row, and a wrong expected value fails. Commit.
3. **Web.** `web/index.html`, `web/cart.ts`, `web/main.ts`, `web/tsconfig.json`, `web/build.sh`, `web/test.mjs`, `apps-check.sh web`. `build.sh` takes the Wasm export list from `rules.h`. The test imports the same `dist/cart.js` and `dist/rules.wasm` the page loads. Check: Node test, then the page in a local Chromium. Commit.
4. **Linux.** `linux/cart.h`, `linux/cart.c`, `linux/main.c`, `linux/test.c`, `linux/Makefile`, `apps-check.sh linux`. `test.c` links `cart.o` and `rules.o` and needs no GTK. Check: `make test` here. GTK isn't installed here, so CI builds the app, starts it under Xvfb, clicks a control and takes a screenshot before and after. Commit.
5. **Apple.** `apple/project.yml`, `apple/Sources/*.swift`, `apple/Tests/CartTests.swift`, `apple/UITests/CheckoutUITests.swift`, `apple/mise.toml`, `apps-check.sh apple`. A script phase runs `generate.sh`, and a bridging header includes `rules.h`. Check: `xcodebuild test` for macOS and for an iPhone simulator, in CI only. The cart code and the generated binding also compile and run against the table here with `swiftc`. Commit.
6. **Android.** `android/settings.gradle.kts`, `android/build.gradle.kts`, `android/app/**`, `android/mise.toml`, `apps-check.sh android`. `rules_jni.c` exposes `caseNames`, `summary` and `checkoutButton`. Kotlin enums hold names only, and Kotlin looks up tags in the arrays `caseNames` returns. Check: CI runs `assembleDebug` and `connectedDebugAndroidTest` on an x86_64 emulator. The shim also compiles here against the JDK's `jni.h`. Commit.
7. **CI, README and root README section.** `.github/workflows/apps.yml`, `examples/apps/README.md`, one section in `README.md`. Read each job's log for test counts and artifacts. Commit.
8. **Break it.** Throwaway commits: change the signed-out label and see every platform's test fail, then reorder enum cases and record fields and see every platform pass. Restore, and record both in the spec.
9. **Code review, then the PR.**

## How each CI job gets `kite`

| Job | Runner | `kite` |
|---|---|---|
| Apple | `macos-26` | The Xcode script phase runs `swift build -c release` through `generate.sh`. |
| Linux | `ubuntu-latest`, container `swift:6.2` | `generate.sh` runs `swift build -c release`. |
| Web, Android | `ubuntu-latest` | A step runs `swift build -c release --static-swift-stdlib` in `docker run swift:6.2`, and `KITE` points to the result. |
