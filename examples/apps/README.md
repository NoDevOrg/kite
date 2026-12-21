# Example apps

Five small apps show the same checkout button. [examples/rules.kite](../rules.kite) decides its label and whether it is disabled, and each app calls the compiled rule whenever a control changes. The apps have no shared app core, no effects and no network.

| Folder | App | How it calls the rule |
|---|---|---|
| [apple](apple) | iOS and macOS, SwiftUI | The generated Swift binding and the compiled C |
| [android](android) | Android, Jetpack Compose | A hand-written JNI shim, [rules_jni.c](android/app/src/main/cpp/rules_jni.c), over C compiled by the NDK |
| [linux](linux) | Linux, GTK 4 in C | The generated header and the compiled C |
| [web](web) | A static page | The generated TypeScript binding and a WebAssembly module |

Every build runs [generate.sh](generate.sh), which builds `kite` from the seed with `build.sh` and writes the C, the header and the bindings into the app's `generated` folder. Git ignores that folder. Set `KITE` to the path of a built `kite` to skip building it. Rebuild that binary yourself when the compiler changes.

You need what "Build" in the [main README](../../README.md) lists, plus the tools below. Run the commands from the repository root.

## iOS and macOS

You need Xcode 26. [XcodeGen](https://github.com/yonaskolb/XcodeGen) writes the project from [project.yml](apple/project.yml).

```sh
cd examples/apps/apple
mise install
mise exec -- xcodegen
open Checkout.xcodeproj
```

Pick "My Mac" or a simulator and run. `./apps-check.sh apple` runs the tests on both. A real iPhone needs your own signing team.

## Android

You need the Android SDK with platform 37, NDK 29.0.14206865 and CMake, and `ANDROID_HOME` set. Google doesn't publish these build tools for Linux on arm64.

```sh
cd examples/apps/android
mise install
mise exec -- gradle installDebug
```

`installDebug` needs a device or a running emulator. So does `./apps-check.sh android-device`, which runs the tests.

## Linux

You need a C compiler, `make`, `pkg-config` and the GTK 4 development files (`libgtk-4-dev` on Debian and Ubuntu).

```sh
make -C examples/apps/linux
examples/apps/linux/build/checkout
```

`make -C examples/apps/linux test` runs the shared cases and needs no GTK. `./apps-check.sh linux` also tests the window, and needs `xvfb-run`.

## Web

```sh
mise install
examples/apps/web/build.sh
python3 -m http.server -d examples/apps/web
```

Open <http://localhost:8000>. `./apps-check.sh web` runs the shared cases in Node, and `./apps-check.sh web-page` loads the page in headless Chrome.

## Tests

[cases/cases.txt](cases/cases.txt) lists what a buyer chose and what the app must show. Each app's test reads it and calls the same cart code as the screen. `./apps-check.sh cases` runs the rows through the Kite interpreter, so change the table when you change the rule.

## What the bindings don't cover

The generated C header names neither enum cases nor arguments. [names.awk](names.awk) copies the names from the Swift binding into `rules_names.h` for the Android and Linux apps, so reordering the rule's cases or fields doesn't change what those apps mean. It covers only the functions these apps call.

Reordering the fields of `Line`, `Buyer` or `Checkout` stops the Apple app from compiling, because a Swift initializer takes its arguments in declaration order. Reorder the arguments in [Cart.swift](apple/Sources/Cart.swift) to match.
