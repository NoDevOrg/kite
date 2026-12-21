#!/usr/bin/env bash
# Compiles the parts of the compiler that are written in Kite, and compares each with its pins in fixtures/pins and
# with a reference build. Also checks the calls from C that their drivers make.
#
# KITE_REFERENCE is the reference: the Swift build at .build/release/kite unless it names another kite, such as one
# that tools/kite-at.sh built. Set it to nothing to compare with the pins alone. KITE_PINS=record writes the pins of
# the groups that run, and recording runs the sanitized groups with the plain driver. See tools/pins.py.
#
# usage: ./bootstrap-check.sh [<part>|<part>-sanitized|interpreter-files-{1,2,3,4}|record-sanitized-{1,2}]...
#
# <part> is lexer, parser, checker, emitter, interpreter, typed or host. `host` is the interpreter on app cores, --record
# and watch. It runs what it is given, or everything. Every run starts with the steps that they share.
# Two comparisons are long, so they are split. `interpreter-files-1` to `-4` compare whole files, each with its
# share of the sets of flags. `record-sanitized-1` and `-2` have what `host-sanitized` leaves out, --record
# with the sanitizers, each on its share of the files.
set -euo pipefail
cd "$(dirname "$0")"
groups=(lexer parser checker emitter interpreter typed host)
groups+=(lexer-sanitized parser-sanitized checker-sanitized emitter-sanitized interpreter-sanitized typed-sanitized host-sanitized)
groups+=(interpreter-files-1 interpreter-files-2 interpreter-files-3 interpreter-files-4)
groups+=(record-sanitized-1 record-sanitized-2)
if [ "$#" = 0 ]; then set -- "${groups[@]}"; fi
for chosen in "$@"; do
  case " ${groups[*]} " in
    *" $chosen "*) ;;
    *) echo "usage: ./bootstrap-check.sh [$(IFS="|"; echo "${groups[*]}")]..." >&2; exit 2 ;;
  esac
done
chosen=" $* "
# wants <group>: whether this run has the group.
wants() { [[ "$chosen" == *" $1 "* ]]; }
# Put the tools pinned in mise.toml on PATH. The script changes directory later.
eval "$(mise env -s bash)"
root="$PWD"
swift="$root/.build/release/kite"
fail() { echo "bootstrap-check: $*" >&2; exit 1; }
if [ "${KITE_REFERENCE+set}" = set ]; then
  reference="$KITE_REFERENCE"
elif [ -f "$swift" ]; then
  reference="$swift"
else
  fail "there is no Swift build at $swift. Build it, or set KITE_REFERENCE= to compare with the pins alone"
fi
if [ -n "$reference" ]; then
  [ -f "$reference" ] || fail "KITE_REFERENCE names $reference, which isn't a file"
  reference="$(cd "$(dirname "$reference")" && pwd)/$(basename "$reference")"
fi
export KITE_REFERENCE="$reference" KITE_PINS="${KITE_PINS:-check}"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
# The kite that checks the parts and prints the C of the driver: the Swift build when it is the reference, and
# otherwise the kite built from the seed.
if [ -n "$reference" ] && [ "$reference" -ef "$swift" ]; then
  kite="$swift"
  printer="the Swift kite"
else
  kite="$work/seed-kite"
  CC=clang ./build.sh "$kite" > /dev/null || fail "kite doesn't build from the seed"
  printer="the seed's kite"
fi
# The tools run the parts of the compiler in this kite's interpreter until the driver is built.
export KITE="$kite"
cp fixtures/calls.kite fixtures/calls.c "$work"
# Each part uses only itself and the parts before it, so the files make one program in this order.
parts=(lexer parser checker emitter interpreter typed)
sources=()
for part in "${parts[@]}"; do
  sources+=("$root/compiler/$part.kite")
  cat "${sources[@]}" > "$work/up-to-$part.kite"
done
seed/join.sh "$work"
cd "$work"

cmp compiler.kite "up-to-$part.kite" || fail "seed/join.sh joins other parts, or in another order"

# Independent steps run side by side. `join` waits for all of them and fails if any did.
jobs=()
start() { "$@" & jobs+=($!); }
join() {
  local status=0 job
  for job in "${jobs[@]}"; do wait "$job" || status=1; done
  jobs=()
  [ "$status" = 0 ] || fail "a step above failed"
}

cflags=(-std=c11 -Wall -Wextra -Werror -pthread -I "$root/runtime")
# build <output> <flags and files>: a plain build.
build() {
  local output="$1"
  shift
  clang "${cflags[@]}" -O2 "$@" "$root/runtime/kite.c" -o "$output"
}
# sanitize <output> <flags and files>: with the sanitizers. Clang's output shows only if it fails,
# because some linkers warn about the sanitizers' symbols.
sanitize() {
  local output="$1"
  shift
  clang "${cflags[@]}" -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all \
    "$@" "$root/runtime/kite.c" -o "$output" 2> "$output.err" || { cat "$output.err" >&2; return 1; }
}
leaks=1
if [ "$(uname)" = Darwin ]; then
  leaks=0
  echo "bootstrap-check: skipped leak detection, which Apple's clang doesn't support"
fi

# The names keep to their conventions, and each part needs only the ones before it.
export PYTHONDONTWRITEBYTECODE=1
names=$(python3 "$root/tools/namecheck.py" "${sources[@]}") || fail "a name in compiler/ breaks the conventions"
echo "bootstrap-check: $names"
for part in "${parts[@]}"; do
  "$kite" check "up-to-$part.kite" > checked.txt || { cat checked.txt >&2; fail "the parts up to $part.kite don't check"; }
done

"$kite" emit-program calls.kite > calls.gen.c
"$kite" emit-program compiler.kite > compiler.gen.c
# seed-check.sh compares the seed with what the kite built from it prints.
if wants emitter; then
  cmp "$root/seed/compiler.c" compiler.gen.c ||
    fail "seed/compiler.c isn't the C that $printer prints for compiler/. Run ./seed/update.sh and commit the seed. If that changes nothing, ProgramCompiler.swift and compiler/emitter.kite print different C"
  echo "bootstrap-check: $printer prints the committed seed, $(cksum < compiler.gen.c | awk '{ print $2 " bytes, cksum " $1 }')"
fi
start build calls -DKITE_NO_MAIN calls.gen.c calls.c
start sanitize calls.sanitized -DKITE_NO_MAIN calls.gen.c calls.c
start build tests compiler.gen.c
start build driver -DKITE_NO_MAIN compiler.gen.c "$root/compiler/main.c"
drivers=(./driver)
# This build takes longer than the others together, so only the runs that use it make it. Recording doesn't use it,
# because the sanitizers change no output.
sanitized=./driver.sanitized
if [ "$KITE_PINS" = record ]; then
  sanitized=./driver
elif [[ "$chosen" == *-sanitized* ]]; then
  drivers+=(./driver.sanitized)
  start sanitize driver.sanitized -DKITE_NO_MAIN compiler.gen.c "$root/compiler/main.c"
fi
join
# Without the Swift build, the driver's interpreter runs the parts of the compiler and the compiler's tests.
if [ "$kite" != "$swift" ]; then
  KITE="$PWD/driver"
  interpreter=./driver
else
  interpreter="$kite"
fi

# called <count> <command>: runs the calls and checks how many there were.
called() {
  local count="$1" status=0
  shift
  "$@" > called.txt || status=$?
  if [ "$status" != 0 ] || [ "$(cat called.txt)" != "$count calls, 0 wrong" ]; then
    cat called.txt >&2
    fail "$* should make $count calls and exit 0, but exited $status"
  fi
}
called 51 ./calls --deep
called 7 env ASAN_OPTIONS="detect_leaks=$leaks" ./calls.sanitized
# A trap leaves what its call held in memory.
called 35 env ASAN_OPTIONS=detect_leaks=0 ./calls.sanitized --traps
echo "bootstrap-check: 51 calls from C return, fail or trap as they should, also with the sanitizers"

# The compiler's own tests, in the interpreter and compiled.
tests=62
untimed() { grep -v '^  "milliseconds" : ' "$1"; }
"$interpreter" test compiler.kite --json > interpreted.json || { cat interpreted.json >&2; fail "a test fails in the interpreter"; }
./tests --json > compiled.json || { cat compiled.json >&2; fail "a test fails when compiled"; }
diff <(untimed interpreted.json) <(untimed compiled.json) || fail "the two reports differ"
jq -e --argjson n "$tests" '.passed == $n and .failed == 0 and .snapshots_written == 0' compiled.json >/dev/null ||
  fail "compiler/ should have $tests tests"
echo "bootstrap-check: $tests tests in compiler/ pass in the interpreter and compiled"

# The compiled parts against their pins and the reference. The number of .kite files that git tracks keeps an empty
# list from passing. Change it when you add or remove a file.
files=37
export ASAN_OPTIONS="detect_leaks=$leaks"
# group <tool> <label> <arguments>: runs one group and prints its line.
group() {
  local tool="$1" label="$2" line
  shift 2
  line=$(python3 "$root/tools/$tool.py" "$@") || { echo "$line" >&2; fail "$tool.py ${*:2} fails"; }
  echo "bootstrap-check: $label, $line"
}
lexer() {
  group lexcheck "lexer" ./driver files "$files"
  group lexcheck "lexer" ./driver errors
  group lexcheck "lexer" ./driver edges
  group lexcheck "lexer" ./driver limits
}
parser() {
  group parsecheck "parser" ./driver files "$files" compiler.kite
  group parsecheck "parser" ./driver errors
  group parsecheck "parser" ./driver edges
  group parsecheck "parser" ./driver nesting
  group parsecheck "parser" ./driver limits
  group parsecheck "parser" ./driver random 3000 1
}
checker() {
  group diagcheck "checker" ./driver ties
  group diagcheck "checker" ./driver files "$files" compiler.kite
  group diagcheck "checker" ./driver errors
  group diagcheck "checker" ./driver json
  group diagcheck "checker" ./driver matches 5000 1
  group diagcheck "checker" ./driver nesting
  group diagcheck "checker" ./driver limits
  group diagcheck "checker" ./driver random 2000 1
  group diagcheck "checker" ./driver tokens 3000 1
}
emitted() {
  group emitcheck "emitter" ./driver sample
  group emitcheck "emitter" ./driver runs
  group emitcheck "emitter" ./driver files "$files" compiler.kite
  group emitcheck "emitter" ./driver errors
  group emitcheck "emitter" ./driver constructs
  group emitcheck "emitter" ./driver text
  group emitcheck "emitter" ./driver nesting
  group emitcheck "emitter" ./driver limits
  group emitcheck "emitter" ./driver trees 2000 1
  group emitcheck "emitter" ./driver typed 60 1
  group emitcheck "emitter" ./driver edits 1000 1
  group emitcheck "emitter" ./driver tokens 1000 1
}
lexer_sanitized() {
  group lexcheck "lexer with sanitizers" "$sanitized" files "$files"
  group lexcheck "lexer with sanitizers" "$sanitized" errors
  group lexcheck "lexer with sanitizers" "$sanitized" random 400 1
}
parser_sanitized() {
  group parsecheck "parser with sanitizers" "$sanitized" files "$files" compiler.kite
  group parsecheck "parser with sanitizers" "$sanitized" errors
  group parsecheck "parser with sanitizers" "$sanitized" edges
  group parsecheck "parser with sanitizers" "$sanitized" random 2000 2
}
checker_sanitized() {
  group diagcheck "checker with sanitizers" "$sanitized" files "$files" compiler.kite
  group diagcheck "checker with sanitizers" "$sanitized" errors
  group diagcheck "checker with sanitizers" "$sanitized" json
  group diagcheck "checker with sanitizers" "$sanitized" matches 2000 2
  group diagcheck "checker with sanitizers" "$sanitized" random 500 2
}
# `limits` traps, which leaves memory behind, so it isn't here.
emitted_sanitized() {
  group emitcheck "emitter with sanitizers" "$sanitized" files "$files" compiler.kite
  group emitcheck "emitter with sanitizers" "$sanitized" errors
  group emitcheck "emitter with sanitizers" "$sanitized" constructs
  group emitcheck "emitter with sanitizers" "$sanitized" text
  group emitcheck "emitter with sanitizers" "$sanitized" nesting
  group emitcheck "emitter with sanitizers" "$sanitized" trees 500 2
  group emitcheck "emitter with sanitizers" "$sanitized" typed 10 101
  group emitcheck "emitter with sanitizers" "$sanitized" edits 300 2
}
typed() {
  group typedcheck "typed compiler" ./driver scripts
  group typedcheck "typed compiler" ./driver errors
  group typedcheck "typed compiler" ./driver runs
  group typedcheck "typed compiler" ./driver files "$files" compiler.kite
  group typedcheck "typed compiler" ./driver nesting
  group typedcheck "typed compiler" ./driver limits
  group typedcheck "typed compiler" ./driver programs 500 1
  group typedcheck "typed compiler" ./driver mutations 1500 1
  group typedcheck "typed compiler" ./driver tokens 500 1
}
typed_sanitized() {
  group typedcheck "typed compiler with sanitizers" "$sanitized" scripts
  group typedcheck "typed compiler with sanitizers" "$sanitized" errors
  group typedcheck "typed compiler with sanitizers" "$sanitized" programs 60 10001
  group typedcheck "typed compiler with sanitizers" "$sanitized" mutations 200 10001
}
interpreted() {
  local name
  for name in errors coverage steps limits memory names; do group testcheck "interpreter" ./driver "$name"; done
}
# App cores, --record and watch.
hosted() {
  local name
  for name in rollback updates record writes; do group testcheck "test host" ./driver "$name"; done
  group testcheck "test host" ./driver random 6 60 1
  group watchcheck "test host" ./driver
}
interpreted_files() { group testcheck "interpreter" ./driver files "$files" compiler.kite "$1" 4; }
interpreted_sanitized() {
  local name
  for name in fixtures errors steps names; do group testcheck "interpreter with sanitizers (leaks=$leaks)" "$sanitized" "$name"; done
}
hosted_sanitized() {
  local name
  for name in rollback updates writes; do group testcheck "test host with sanitizers (leaks=$leaks)" "$sanitized" "$name"; done
  group testcheck "test host with sanitizers (leaks=$leaks)" "$sanitized" random 2 60 101
}
# One run of limits.kite takes over a minute here, and it has nothing to record.
recorded_sanitized() {
  group testcheck "test host with sanitizers (leaks=$leaks), share $1 of 2" "$sanitized" record "$1" 2 fixtures/limits.kite
}
# The compiler compiles itself. $printer makes the C for the first driver, and that driver makes the C for the
# second one. All the C has to be the same. It holds the path of the source, so each step gets the same path.
fixed_point() {
  ./driver emit-program compiler.kite > second.c || fail "the driver doesn't emit the compiler"
  cmp compiler.gen.c second.c || fail "the Kite emitter's C for the compiler isn't what $printer prints"
  build second -DKITE_NO_MAIN second.c "$root/compiler/main.c" || fail "the Kite emitter's C doesn't build"
  ./second emit-program compiler.kite > third.c || fail "the driver that the compiler built doesn't emit it"
  cmp second.c third.c || fail "the compiler changes when it compiles itself"
  echo "bootstrap-check: the compiler compiles itself to the same $(wc -c < third.c | tr -d ' ') bytes of C, from $printer, from the driver built with that C, and from the driver built with its own"
}
# The examples, compiled by the Kite emitter, report what the interpreter does. One test in language.kite
# needs a step budget, which compiled programs don't have, so its lines are left blank.
example() {
  local name="$1" count="$2"
  sed '/^test "a runaway update/,/^}/s/.*//' "$root/examples/$name.kite" > "$name.kite"
  ./driver emit-program "$name.kite" > "$name.c" || fail "the driver doesn't emit $name.kite"
  build "$name" "$name.c" || fail "the Kite emitter's C for $name.kite doesn't build"
  "$interpreter" test "$name.kite" --json > "$name.interpreted.json" || fail "$name.kite fails in the interpreter"
  "./$name" --json > "$name.compiled.json" || fail "$name.kite fails when compiled"
  diff <(untimed "$name.interpreted.json") <(untimed "$name.compiled.json") || fail "the two reports on $name.kite differ"
  jq -e --argjson n "$count" '.passed == $n and .failed == 0 and .snapshots_written == 0' "$name.compiled.json" >/dev/null ||
    fail "$name.kite should have $count tests"
}
# The same numbers as in check.sh, less the runaway test.
examples() {
  example algorithms 9
  example effects 5
  example language 8
  example rules 3
  example todos 3
  echo "bootstrap-check: 28 tests in the five examples give the same report from the Kite emitter's C and in the interpreter"
}
# This one measures time, so it runs by itself. It's the first, because such a mistake slows the others down.
if wants interpreter; then group testcheck "interpreter" ./driver growth; fi
# Side by side, because many groups don't keep every core busy.
if wants emitter; then
  start fixed_point
  start examples
  start emitted
  start group emitcheck "emitter" "$root/compiler/lexer.kite" interpreter "$root/compiler/parser.kite" "$root/compiler/checker.kite" "$root/compiler/emitter.kite" "$files"
fi
if wants lexer-sanitized; then start lexer_sanitized; fi
if wants parser-sanitized; then start parser_sanitized; fi
if wants checker-sanitized; then start checker_sanitized; fi
if wants emitter-sanitized; then start emitted_sanitized; fi
if wants interpreter-sanitized; then start interpreted_sanitized; fi
if wants typed-sanitized; then start typed_sanitized; fi
if wants host; then start hosted; fi
if wants host-sanitized; then start hosted_sanitized; fi
for share in 1 2 3 4; do
  if wants "interpreter-files-$share"; then start interpreted_files "$share"; fi
done
for share in 1 2; do
  if wants "record-sanitized-$share"; then start recorded_sanitized "$share"; fi
done
if wants interpreter; then
  start interpreted
  start group testcheck "interpreter" ./driver interpreter "${sources[@]}"
fi
if wants typed; then
  start typed
  start group typedcheck "typed compiler" "${sources[0]}" interpreter "${sources[@]:1}"
fi
if wants lexer; then
  start lexer
  start group lexcheck "lexer" "$root/compiler/lexer.kite" interpreter "$files"
fi
if wants parser; then
  start parser
  start group parsecheck "parser" "$root/compiler/lexer.kite" interpreter "$root/compiler/parser.kite" "$files"
fi
if wants checker; then
  start checker
  start group diagcheck "checker" "$root/compiler/lexer.kite" interpreter "$root/compiler/parser.kite" "$root/compiler/checker.kite" "$files"
fi
join
usage() {
  local status=0
  "$@" > usage.txt 2>&1 || status=$?
  [ "$status" = 2 ] || fail "$* should exit with 2, not $status"
  grep -q "^usage: " usage.txt || fail "$* should print its usage"
}
# The driver prints all of its usage, on stderr.
driver_usage() {
  local status=0
  "$@" > usage.txt 2> usage.err || status=$?
  [ "$status" = 2 ] || fail "$* should exit with 2, not $status"
  [ ! -s usage.txt ] || fail "$* should print nothing on stdout"
  cat > wanted.err <<END
usage: $1 dump-tokens|dump-ast|emit-program <file.kite>
       $1 emit-c|emit-header|emit-swift|emit-ts <file.kite>
       $1 check <file.kite> [--json]
       $1 test <file.kite> [--json] [--quiet] [--record] [--max-failures N]
       $(printf '%*s' "${#1}" "")                  [--max-steps N] [--max-update-steps N] [--max-memory MB] [--max-items N]
       $1 watch <file.kite>
END
  diff wanted.err usage.err || fail "$* should print its usage on stderr"
}
# The Swift build prints its usage on stdout.
swift_usage() { if [ "$kite" = "$swift" ]; then usage "$swift" "$@"; fi; }
for command in dump-tokens dump-ast; do
  swift_usage "$command"
  swift_usage "$command" compiler.kite --json
  for driver in "${drivers[@]}"; do
    driver_usage "$driver" "$command"
    driver_usage "$driver" "$command" compiler.kite compiler.kite
  done
done
swift_usage emit-program
swift_usage emit-program compiler.kite compiler.kite
swift_usage emit-program compiler.kite --quiet
swift_usage emit-program compiler.kite --max-steps
swift_usage check
for command in emit-c emit-header emit-swift emit-ts; do
  swift_usage "$command"
  swift_usage "$command" compiler.kite --json
  for driver in "${drivers[@]}"; do
    driver_usage "$driver" "$command"
    driver_usage "$driver" "$command" compiler.kite --json
  done
done
for driver in "${drivers[@]}"; do
  driver_usage "$driver"
  driver_usage "$driver" compiler.kite
  driver_usage "$driver" dump compiler.kite
  driver_usage "$driver" check
  driver_usage "$driver" check compiler.kite --quiet
  driver_usage "$driver" check compiler.kite --json --json
  driver_usage "$driver" dump-ast compiler.kite --json
  driver_usage "$driver" emit-program
  driver_usage "$driver" emit-program compiler.kite compiler.kite
  driver_usage "$driver" emit-program compiler.kite --quiet
  driver_usage "$driver" test
  driver_usage "$driver" test compiler.kite compiler.kite
  driver_usage "$driver" test compiler.kite --max-steps
  driver_usage "$driver" test compiler.kite --max-items -1
  driver_usage "$driver" test compiler.kite --max-memory 1x
  driver_usage "$driver" test compiler.kite --record --max-failures 9223372036854775808
  driver_usage "$driver" test compiler.kite --max-update-steps
  driver_usage "$driver" test compiler.kite --max-update-steps -1
  driver_usage "$driver" watch
  driver_usage "$driver" watch compiler.kite --nope
done
