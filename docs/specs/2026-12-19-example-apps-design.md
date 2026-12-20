# Example apps design

> Since [the deletion of Swift](2026-12-20-delete-swift-design.md), the Swift sources this design names are gone, and the checks compare with pins in `fixtures/pins/` instead.

Date: 2026-12-19. Plan: [2026-12-19-example-apps-plan.md](2026-12-19-example-apps-plan.md).

## Why

Kite claims that one rule can run on every client. `rules-check.sh` proves it with command-line callers. Nobody can open an app and watch a compiled Kite rule decide something, and nobody can copy a working build for their platform.

## What exists

`examples/rules.kite` decides a checkout button. `kite emit-c`, `emit-header`, `emit-swift` and `emit-ts` turn it into C and typed callers. `rules-check.sh` calls the result from Swift natively and from Node as WebAssembly. The interpreter runs the three tests in the file.

## What the host sees

- A scalar result is exported as `kite_<name>`. A record result has one export per field, `kiter_<index>_<name>`, in declaration order. `rules.kite` exports `kiter_0_summary`, `kiter_1_summary`, `kiter_2_summary`, `kiter_0_checkout_button`, `kiter_1_checkout_button` and `kite_room_left`. `problem` returns an enum with a payload, so it stays private.
- A list argument becomes `const long long *data, int count`. Each record takes one 64-bit slot per field, in declaration order. A null pointer is allowed when the count is zero.
- A record argument becomes one argument per field. `Option<Card>` takes two, an absent flag (1 means absent) and a tag.
- The Swift and TypeScript bindings carry enum case names and field names. **The C header carries neither.** A C caller sees `int s0, int s1, int s2, long long s3` and has to know which is which.

## Decisions

1. Five apps show the same checkout button: iOS, macOS, Android, Linux and web. The rule decides the label and the disabled state on every change. There is no app core, no effect and no HTTP. (user)
2. SwiftUI for iOS and macOS from one source tree. Compose with a hand-written JNI shim for Android. GTK 4 in C for Linux. A static page with no framework for the web. (user)
3. Everything lives under `examples/apps/`, with one folder per platform and one README. (user)
4. `examples/apps/generate.sh <folder>` builds `kite` and writes the generated files. Every platform's build calls it. Generated files are ignored by Git. (user)
5. `KITE=<path>` makes `generate.sh` use an existing binary. The Android and web CI jobs need this, because they run on a runner without the pinned Swift image. They build `kite` inside `swift:6.2` with a static Swift standard library. (my call)
6. `generate.sh` also writes `rules_names.h` for the two C hosts. An awk script takes the enum cases, the field order and the argument order of `checkout_button` from the generated Swift binding and writes them as C names. Without this file a C host must write tag numbers and argument order by hand, and reordering `rules.kite` would silently change what the app does. This stays in the example's build script and is not a C binding emitter: it covers only what these two apps use. (my call)
7. The expected answers are in one table, `examples/apps/cases/cases.txt`. Each platform's test reads it and goes through the same cart code as its UI. `apps-check.sh` appends each row to a copy of `rules.kite` as a Kite test and runs the interpreter, so the table can't disagree with the interpreter. (user for the shared table, my call for the format and the interpreter check)
8. Each cart has three lines with a quantity from 0 to 9 and a stock state. The app passes only lines with a quantity above zero. The rule blocks a cart on any sold-out line, whatever its quantity, and a line with no items isn't in the cart. (my call)
9. The Apple project is an XcodeGen `project.yml` with one app target for both destinations. A package alone can't produce an iOS app. (my call)
10. Android tests run on an emulator in CI. They load the library the NDK built, from the installed APK, so they cover the same binary the app uses. They don't cover arm64, because the CI emulator is x86_64. The app builds `arm64-v8a` and `x86_64`. (my call)
11. One UI test on iOS and one on Android change a control and read the button, because nobody can see those screens from the Linux machine this was built on. The web job loads the page in headless Chrome. The Linux job starts the app under a virtual display. (my call)
12. Gradle, Java and XcodeGen are pinned in `mise.toml` files inside the platform folders. Pinning them at the root would make the existing CI jobs install them. (my call)
13. `.github/workflows/apps.yml` runs one job per platform and calls `apps-check.sh <platform>`. The interpreter check runs after the Linux app's tests, so a changed rule shows up as a failing app test and not only as a failing table. (user for the workflow, my call for the order)
14. Reordering the fields of an input record stops the Apple app from compiling, and the app leaves it that way. Swift's memberwise initializers take arguments in declaration order, so `KiteLine(quantity: 2, stock: .inStock)` becomes an error when `stock` moves first. The owner expected every reordering to pass after regeneration. This one can't without an initializer that `emit-swift` doesn't write, and the compiler is out of scope. The failure is a compile error that names the argument, so it can't show a buyer a wrong answer. (my call, reported to the owner)

## Known traps

- `swift build` inside an Xcode script phase inherits `SDKROOT` for the simulator and builds for the wrong platform. The phase clears the environment first.
- `jlong` is `long` on 64-bit Android and the generated C takes `long long *`. The shim copies values into a `long long` array and never casts the pointer.
- An integer overflow in compiled Kite ends the process. Quantities stop at 9, so the apps can't reach it.
- Swift crashes when a binding and its binary disagree on an enum. The test compares names, so a wrong label fails instead of crashing.
- The rule blocks on a sold-out line with quantity zero and the app drops that line first. The interpreter check drops it too, with `filter`, so the table describes what the buyer chose.
- An empty or unreadable case table would pass a loop over zero rows. Every test fails if it reads no rows, and prints how many it read.

## Checks

| Check | Covers | Doesn't cover |
|---|---|---|
| Interpreter against the table | Expected values | Compiled code |
| Table test per platform | Cart code, binding or shim, compiled C | Drawing |
| UI test on iOS and Android | A control changes the button | Layout, real devices |
| Web page in headless Chrome | The page loads its module and shows the rule's answer | Other browsers |
| Linux app under Xvfb | The window builds, and changing a control changes the button's label and sensitivity | Wayland, a real desktop, pointer input |
| Rule changed on purpose | Each platform's test can fail | |
| Cases and fields reordered | Names survive regeneration | Input record fields in Swift, see decision 14 |

## Non-goals

A Kotlin or C binding emitter, changes to the language or compiler, signing, store packaging, arm64 Android tests and a full `update` core.

## Checked

Run numbers are GitHub Actions runs of the "Example apps" workflow.

**Passing rule.** Run 50457717257 passed all four jobs. All 16 rows passed on the web (Node), Linux, macOS, an iPhone 17 simulator and an Android 15 x86_64 emulator. The interpreter agreed with all 16. The iOS and Android UI tests passed, as did the 4 checks on the GTK window and the 3 on the page in Chrome. Job times were 79 s for web, 108 s for Linux, 159 s for Apple and 608 s for Android.

**Wrong rule.** Run 50458881117 gave a signed-out buyer the label `addCard`. All four jobs failed in the app's own test step. Web and Linux named the three signed-out rows, and the other 13 passed. The Apple and Android logs said only that the test failed, so `apps-check.sh` now prints the failure text. An earlier attempt failed Web and Android before any app test ran, because the step that builds `kite` tried it out on `rules.kite`. That step now uses `todos.kite`.

**Reordered rule.** Run 50458888769 reordered every enum's cases and every record's fields and passed all four jobs. `Cart.swift` needed its arguments reordered to compile, as decision 14 says. Without that edit, `swiftc` reports three errors, one per input record. Reordering only the enum cases and the result fields needs no edit: all 16 rows passed here with the unchanged `Cart.swift`.

**Seen by a person or an agent.** The web page in Chromium here, light and dark. The other four apps only in CI screenshots. The first macOS screenshot showed a window too short for the button, so the app now sets a default size.

**Not covered.** A real iPhone or Android device, arm64 Android at run time, pointer input on Linux, a UI test on macOS, and browsers other than Chrome.
