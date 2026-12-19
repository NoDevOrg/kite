enum Prelude {
  static let source = """
    enum Result<T, E> { ok(T), err(E) }
    enum Option<T> { some(T), none }
    type HttpError { status: Int, message: String }
    """
}

struct TestResult {
  let name: String
  let failure: KiteError?
}

struct TestReport {
  var results: [TestResult] = []
  var edits: [Edit] = []
}

/// Runs every test under its own step and memory budget. A failure, whether an expect, a trap
/// or a budget, ends only its own test.
func runTests(_ program: Program, record: Bool, limits: Limits) -> TestReport {
  let interpreter = Interpreter(program: program, limits: limits)
  interpreter.recordSnapshots = record
  var report = TestReport()
  for test in program.tests {
    interpreter.apps = []
    do {
      _ = try interpreter.withBudget("test \(quote(test.name))") {
        try interpreter.run(test.body, Env(parent: interpreter.globals))
      }
      try checkApps(interpreter.apps, test)
      report.results.append(TestResult(name: test.name, failure: nil))
    } catch let error as KiteError {
      report.results.append(TestResult(name: test.name, failure: error))
    } catch let abort as TestAbort {
      report.results.append(TestResult(name: test.name, failure: abort.error))
    } catch Signal.returnValue(let value, let loc) {
      let message = "return or ? left the test early with \(render(value)); they only work inside a function"
      report.results.append(TestResult(name: test.name, failure: KiteError(message: message, loc: loc)))
    } catch Signal.breakLoop(let loc), Signal.continueLoop(let loc) {
      let message = "break and continue only work inside a loop"
      report.results.append(TestResult(name: test.name, failure: KiteError(message: message, loc: loc)))
    } catch {
      report.results.append(TestResult(name: test.name, failure: KiteError(message: "\(error)", loc: test.loc)))
    }
  }
  report.edits = interpreter.edits
  return report
}

/// Tests are exhaustive about what an app did: every effect is answered and every rolled-back
/// update is checked, so nothing an update asked for or tripped over goes unnoticed.
private func checkApps(_ apps: [App], _ test: TestDecl) throws {
  for app in apps {
    if !app.pending.isEmpty {
      let list = app.pending.map { "  " + renderEffect($0) }.joined(separator: "\n")
      throw KiteError(
        message: "the test ended with effects nobody handled:\n\(list)\ncheck each with app.expect_effect and answer it with app.respond",
        loc: test.loc)
    }
    if !app.failures.isEmpty {
      let list = app.failures.map { "  \($0.message) (at \($0.loc))" }.joined(separator: "\n")
      throw KiteError(
        message: "the test ended with failed updates nobody checked:\n\(list)\ncheck each with app.expect_failure(\"part of the message\")",
        loc: test.loc)
    }
  }
}

func apply(_ edits: [Edit], to source: [UInt8]) -> [UInt8] {
  var out = source
  for edit in edits.sorted(by: { $0.range.lowerBound > $1.range.lowerBound }) {
    out.replaceSubrange(edit.range, with: Array(edit.text.utf8))
  }
  return out
}
