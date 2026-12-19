import Foundation

let usage = """
  usage: kite check <file.kite> [--json]
         kite test <file.kite> [--json] [--quiet] [--record] [--max-failures N]
                   [--max-steps N] [--max-update-steps N] [--max-memory MB] [--max-items N]
         kite emit-c|emit-header|emit-swift|emit-ts <file.kite>
         kite emit-program <file.kite>
         kite dump-tokens|dump-ast <file.kite>
         kite watch <file.kite>
  """

struct Options {
  var json = false
  var quiet = false
  var record = false
  var maxFailures = 20
  var limits = Limits()
}

func parseOptions(_ args: ArraySlice<String>) -> Options? {
  var options = Options()
  var rest = args
  while let flag = rest.popFirst() {
    func number() -> Int? { rest.popFirst().flatMap { Int($0) }.flatMap { $0 >= 0 ? $0 : nil } }
    switch flag {
    case "--json": options.json = true
    case "--quiet": options.quiet = true
    case "--record": options.record = true
    case "--max-failures": guard let n = number() else { return nil }; options.maxFailures = n
    case "--max-steps": guard let n = number() else { return nil }; options.limits.steps = n
    case "--max-update-steps": guard let n = number() else { return nil }; options.limits.updateSteps = n
    case "--max-memory": guard let n = number() else { return nil }; options.limits.memoryBytes = n << 20
    case "--max-items": guard let n = number() else { return nil }; options.limits.items = n
    default: return nil
    }
  }
  return options
}

func readSource(_ path: String) throws -> [UInt8] {
  guard let data = FileManager.default.contents(atPath: path) else {
    throw KiteError(message: "can't read \(path)", loc: Loc(line: 1, col: 1))
  }
  return [UInt8](data)
}

func load(_ path: String) throws -> (source: [UInt8], program: Program) {
  let source = try readSource(path)
  var program = try Parser(Array(Prelude.source.utf8)).parseProgram()
  program.merge(try Parser(source).parseProgram())
  return (source, program)
}

extension String {
  func leftPad(_ width: Int) -> String { String(repeating: " ", count: Swift.max(0, width - count)) + self }
}

func milliseconds(_ duration: Duration) -> String {
  let (seconds, attoseconds) = duration.components
  return String(format: "%.2f ms", Double(seconds) * 1000 + Double(attoseconds) / 1e15)
}

func printDiagnostics(_ diagnostics: [Diagnostic], path: String, json: Bool) {
  guard json else {
    for d in diagnostics { print("\(path):\(d.loc): error: \(d.message)") }
    return
  }
  struct Item: Encodable {
    let file: String
    let line: Int
    let col: Int
    let message: String
  }
  let items = diagnostics.map { Item(file: path, line: $0.loc.line, col: $0.loc.col, message: $0.message) }
  let encoder = JSONEncoder()
  encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
  print(String(decoding: try! encoder.encode(items), as: UTF8.self))
}

func check(_ path: String, json: Bool) -> Bool {
  let clock = ContinuousClock()
  let started = clock.now
  do {
    let program = try load(path).program
    let diagnostics = Checker(program: program).check()
    printDiagnostics(diagnostics, path: path, json: json)
    if !json { print("\(diagnostics.count) error(s) in \(milliseconds(clock.now - started))") }
    return diagnostics.isEmpty
  } catch let error as KiteError {
    printDiagnostics([Diagnostic(loc: error.loc, message: error.message)], path: path, json: json)
    return false
  } catch {
    print("\(path): \(error)")
    return false
  }
}

func test(_ path: String, _ options: Options) -> Bool {
  let clock = ContinuousClock()
  let started = clock.now
  do {
    let (source, program) = try load(path)
    let diagnostics = Checker(program: program).check()
    guard diagnostics.isEmpty else {
      printDiagnostics(diagnostics, path: path, json: options.json)
      return false
    }
    let report = runTests(program, record: options.record, limits: options.limits)
    let elapsed = clock.now - started
    if !report.edits.isEmpty {
      try Data(apply(report.edits, to: source)).write(to: URL(fileURLWithPath: path))
    }
    if options.json {
      printJSON(report, path: path, elapsed: elapsed)
    } else {
      printText(report, path: path, elapsed: elapsed, options)
    }
    return report.results.allSatisfy { $0.failure == nil }
  } catch let error as KiteError {
    printDiagnostics([Diagnostic(loc: error.loc, message: error.message)], path: path, json: options.json)
    return false
  } catch {
    print("\(path): \(error)")
    return false
  }
}

/// Prints the first few failures in full, then where the rest failed, grouped by location, so
/// a thousand failures cost a reader the same as twenty.
func printText(_ report: TestReport, path: String, elapsed: Duration, _ options: Options) {
  let failures = report.results.compactMap { r in r.failure.map { (name: r.name, error: $0) } }
  if !options.quiet {
    for result in report.results where result.failure == nil { print("ok    \(result.name)") }
  }
  for failure in failures.prefix(options.maxFailures) {
    print("FAIL  \(failure.name)  (\(path):\(failure.error.loc))")
    for line in failure.error.message.split(separator: "\n") { print("      \(line)") }
  }
  let hidden = failures.dropFirst(options.maxFailures)
  if !hidden.isEmpty {
    // A failed expect is grouped by the function it calls, since each test's expect sits on its
    // own line. A trap is grouped by where it fired.
    func group(_ error: KiteError) -> (key: String, label: String) {
      let headline = String(error.message.split(separator: "\n").first ?? "")
      if headline.hasPrefix("expect "), let paren = headline.firstIndex(of: "(") {
        let call = String(headline[..<paren].dropFirst("expect ".count))
        return ("expect " + call, "expect \(call)(...) failed")
      }
      return ("\(error.loc)", "\(path):\(error.loc)  \(headline)")
    }
    var counts: [String: (label: String, count: Int)] = [:]
    var order: [String] = []
    for failure in hidden {
      let (key, label) = group(failure.error)
      if counts[key] == nil { order.append(key) }
      counts[key, default: (label, 0)].count += 1
    }
    let ranked = order.sorted { counts[$0]!.count > counts[$1]!.count }
    print("... \(hidden.count) more failure(s) not shown (--max-failures \(options.maxFailures)), grouped:")
    for key in ranked.prefix(10) {
      let entry = counts[key]!
      print("      \(String(entry.count).leftPad(5)) test(s)  \(entry.label)")
    }
    if ranked.count > 10 { print("      and \(ranked.count - 10) smaller group(s)") }
  }
  if !report.edits.isEmpty { print("wrote \(report.edits.count) snapshot(s) into \(path)") }
  print("\(report.results.count - failures.count) passed, \(failures.count) failed in \(milliseconds(elapsed))")
}

/// Every failure, untruncated, for tools.
func printJSON(_ report: TestReport, path: String, elapsed: Duration) {
  struct Failure: Encodable {
    let test: String
    let line: Int
    let col: Int
    let message: String
  }
  struct Summary: Encodable {
    let file: String
    let passed: Int
    let failed: Int
    let snapshotsWritten: Int
    let milliseconds: Double
    let failures: [Failure]
  }
  let failures = report.results.compactMap { r in
    r.failure.map { Failure(test: r.name, line: $0.loc.line, col: $0.loc.col, message: $0.message) }
  }
  let (seconds, attoseconds) = elapsed.components
  let summary = Summary(
    file: path, passed: report.results.count - failures.count, failed: failures.count,
    snapshotsWritten: report.edits.count, milliseconds: Double(seconds) * 1000 + Double(attoseconds) / 1e15,
    failures: failures)
  let encoder = JSONEncoder()
  encoder.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
  encoder.keyEncodingStrategy = .convertToSnakeCase
  print(String(decoding: try! encoder.encode(summary), as: UTF8.self))
}

/// Runs the tests again whenever the file's modification time changes. It never writes to the file.
func watch(_ path: String) -> Never {
  func modified() -> Date? {
    let file = URL(fileURLWithPath: path).resolvingSymlinksInPath().path
    return (try? FileManager.default.attributesOfItem(atPath: file))?[.modificationDate] as? Date
  }
  var seen: Date?
  while true {
    // The time from before the run, so that a change during the run gets one of its own.
    let now = modified()
    if now != seen {
      seen = now
      print("--- \(path)")
      _ = test(path, Options())
      fflush(stdout)
    }
    usleep(100_000)
  }
}

/// Deep recursion needs more than the default 8 MB stack, so the interpreter runs on its own thread.
func runOnLargeStack(_ body: @escaping () -> Bool) -> Never {
  // The semaphore orders the write before the read, so the box needs no lock.
  final class Outcome: @unchecked Sendable { var passed = false }
  let outcome = Outcome()
  let done = DispatchSemaphore(value: 0)
  let thread = Thread {
    outcome.passed = body()
    done.signal()
  }
  thread.stackSize = 1 << 30
  thread.start()
  done.wait()
  exit(outcome.passed ? 0 : 1)
}

let arguments = Array(CommandLine.arguments.dropFirst())
if let command = arguments.first, let emitter = Emitter(rawValue: command) {
  guard arguments.count == 2 else {
    FileHandle.standardError.write(Data((usage + "\n").utf8))
    exit(2)
  }
  runOnLargeStack { compile(arguments[1], emitter: emitter) }
}
guard arguments.count >= 2, let options = parseOptions(arguments.dropFirst(2)) else {
  print(usage)
  exit(2)
}
let path = arguments[1]
let printers = ["emit-program": compileProgram, "dump-tokens": dumpTokens, "dump-ast": dumpAst]
if let printer = printers[arguments[0]] {
  guard arguments.count == 2 else {
    FileHandle.standardError.write(Data((usage + "\n").utf8))
    exit(2)
  }
  runOnLargeStack { printer(path) }
}
switch arguments[0] {
case "check": runOnLargeStack { check(path, json: options.json) }
case "test": runOnLargeStack { test(path, options) }
case "watch": runOnLargeStack { watch(path) }
default:
  print(usage)
  exit(2)
}
