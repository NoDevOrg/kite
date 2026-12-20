#!/usr/bin/env bash
# Builds and tests the example apps. See the last lines for the names it takes.
set -euo pipefail
cd "$(dirname "$0")"
# Put the tools pinned in mise.toml on PATH.
eval "$(mise env -s bash)"
apps="$PWD/examples/apps"

# Runs every row of cases.txt through the interpreter, on a copy of the rule.
cases() {
  local kite="${KITE:-}" work rows
  if [ -z "$kite" ]; then
    swift build -c release
    kite="$PWD/.build/release/kite"
  fi
  work=$(mktemp -d)
  # shellcheck disable=SC2064 # Expand now, while the local is in scope.
  trap "rm -rf '$work'" EXIT
  cp examples/rules.kite "$work/cases.kite"
  awk '
    /^#/ || NF == 0 { next }
    NF != 9 { print "cases.txt:" FNR ": expected 9 columns, found " NF > "/dev/stderr"; exit 1 }
    {
      lines = ""
      count = $4 == "-" ? 0 : split($4, item, ",")
      for (i = 1; i <= count; i++) {
        split(item[i], part, ":")
        lines = lines (i > 1 ? ", " : "") "Line { quantity: " part[1] ", stock: " part[2] " }"
      }
      card = $3 == "none" ? "none" : "some(" $3 ")"
      print "test \"case " $1 "\" {"
      print "  let total = summary([" lines "].filter(line -> line.quantity > 0))"
      print "  expect total == Summary { items: " $5 ", waiting: " $6 ", blocked: " $7 " }"
      print "  expect checkout_button(Checkout {"
      print "    buyer: Buyer { signedIn: " $2 ", card: " card " }, items: total.items, blocked: total.blocked, limit: 10"
      print "  }) == Button { label: " $8 ", disabled: " $9 " }"
      print "}"
    }' "$apps/cases/cases.txt" >> "$work/cases.kite"
  rows=$(grep -c '^test "case ' "$work/cases.kite")
  "$kite" test "$work/cases.kite"
  "$kite" test "$work/cases.kite" --json > "$work/report.json"
  jq -e --argjson rows "$rows" '.failed == 0 and .passed >= $rows and $rows > 0' "$work/report.json" >/dev/null
  echo "the interpreter agrees with all $rows rows of cases.txt"
}

web() {
  "$apps/web/build.sh"
  node --test "$apps/web/test.mjs"
}

# Opens the page in headless Chrome and changes its controls.
web-page() {
  node "$apps/web/page-test.mjs"
}

# The table test needs no GTK. The app does, and the window test also needs a display.
linux() {
  make -C "$apps/linux" test
  make -C "$apps/linux" all
  GSK_RENDERER=cairo xvfb-run -a make -C "$apps/linux" ui-test
}

# Runs a scheme's tests, prints what failed, and fails if no test ran.
xcode_test() {
  local scheme=$1 destination=$2 results="$PWD/build/results/$3.xcresult" status=0
  echo "testing $scheme on $destination"
  xcodebuild test -quiet -project Checkout.xcodeproj -scheme "$scheme" -derivedDataPath build/derived \
    -destination "$destination" -resultBundlePath "$results" || status=$?
  xcrun xcresulttool get test-results summary --path "$results" > "$results.json"
  jq -r '.testFailures[]? | "FAIL \(.testName): \(.failureText)"' "$results.json"
  jq -e '"\(.passedTests) passed, \(.failedTests) failed, \(.skippedTests) skipped",
    (.passedTests > 0 and .failedTests == 0 and .skippedTests == 0)' "$results.json"
  return "$status"
}

apple() {
  local simulator="platform=iOS Simulator,name=${IPHONE:-iPhone 17}"
  cd "$apps/apple"
  eval "$(mise env -s bash)"
  rm -rf build/results
  mkdir -p build/results
  xcodegen
  xcode_test Checkout "platform=macOS,arch=arm64" macos
  xcode_test Checkout "$simulator" ios
  xcode_test CheckoutUI "$simulator" ios-ui
}

android() {
  cd "$apps/android"
  eval "$(mise env -s bash)"
  gradle --console=plain assembleDebug assembleDebugAndroidTest
  ls -l app/build/outputs/apk/debug/app-debug.apk
  unzip -l app/build/outputs/apk/debug/app-debug.apk | grep libcheckout.so
}

# Needs a running emulator or a connected device.
android-device() {
  local results=app/build/outputs/androidTest-results status=0 suites
  cd "$apps/android"
  eval "$(mise env -s bash)"
  rm -rf "$results"
  gradle --console=plain connectedDebugAndroidTest || status=$?
  grep -rhA 40 '<failure' "$results" --include='TEST-*.xml' || true
  # Fail if the run held no tests.
  suites=$(grep -rhoE '<testsuite .*' "$results" --include='TEST-*.xml')
  echo "$suites"
  grep -qE ' tests="[1-9][0-9]*" failures="0" errors="0" skipped="0"' <<<"$suites"
  return "$status"
}

case "${1:-}" in
  cases | web | web-page | linux | apple | android | android-device) "$1" ;;
  *) echo "usage: ./apps-check.sh cases|web|web-page|linux|apple|android|android-device" >&2; exit 2 ;;
esac
