final class Env {
  enum Assignment { case done, notVar, captured, unknown }

  private var values: [String: Value] = [:]
  private var mutable: Set<String> = []
  private let parent: Env?
  /// The scope a function call creates. Assignment can't reach past it, so a lambda can read
  /// the vars around it but not change them.
  private let isCall: Bool

  init(parent: Env?, isCall: Bool = false) {
    self.parent = parent
    self.isCall = isCall
  }

  func lookup(_ name: String) -> Value? {
    var env: Env? = self
    while let scope = env {
      if let value = scope.values[name] {
        // A stored lambda holds this scope weakly; give callers a strong copy, so one that
        // escapes, say by being returned, keeps its scope alive.
        if case .closure(let c) = value, c.isWeak, let captured = c.env {
          return .closure(Closure(params: c.params, body: c.body, env: captured))
        }
        return value
      }
      env = scope.parent
    }
    return nil
  }

  /// What to keep in this scope for `value`: a lambda that captured this very scope is
  /// stored weakly to avoid a reference cycle. Globals live for the whole run, so they skip it.
  private func storable(_ value: Value) -> Value {
    guard parent != nil, case .closure(let c) = value, !c.isWeak, c.env === self else { return value }
    return .closure(c.weakened())
  }

  func define(_ name: String, _ value: Value, mutable isMutable: Bool = false) {
    values[name] = storable(value)
    if isMutable { mutable.insert(name) } else { mutable.remove(name) }
  }

  func assign(_ name: String, _ value: Value) -> Assignment {
    update(name) { $0 = value }
  }

  /// Changes a var where it lives. The value is moved out of the scope while `body` runs, so a
  /// list or dict that nothing else references is updated in place instead of copied. If `body`
  /// throws, the var keeps whatever `body` left in it; callers check before they mutate.
  func update(_ name: String, _ body: (inout Value) throws -> Void) rethrows -> Assignment {
    var env: Env? = self
    var crossedCall = false
    while let scope = env {
      if scope.values[name] != nil {
        guard scope.mutable.contains(name) else { return .notVar }
        if crossedCall { return .captured }
        var value = scope.values.removeValue(forKey: name)!
        defer { scope.values[name] = scope.storable(value) }
        try body(&value)
        return .done
      }
      crossedCall = crossedCall || scope.isCall
      env = scope.parent
    }
    return .unknown
  }
}

/// Control flow that unwinds through Swift's error path. Loops catch break and continue;
/// function calls catch return, which `?` also uses.
enum Signal: Error {
  case breakLoop(Loc)
  case continueLoop(Loc)
  case returnValue(Value, Loc)
}

/// A test ran out of its own budget. Unlike an ordinary trap, this ends the test even when it
/// happens inside an update, which would otherwise be rolled back.
struct TestAbort: Error {
  let error: KiteError
}

struct Limits {
  var steps = 10_000_000
  /// Smaller than a test's, so a runaway update fails and rolls back while its test goes on.
  var updateSteps = 1_000_000
  var memoryBytes = 256 << 20
  var items = 1_000_000
}

struct Edit {
  let range: Range<Int>
  let text: String
}

/// A tree-walking interpreter. The core is pure, so this is the whole runtime: effects are
/// values handed to the host, and in tests the host is `App`.
final class Interpreter {
  let globals = Env(parent: nil)
  /// Apps started by the running test. The runner fails the test if any still has pending
  /// effects or unchecked failures.
  var apps: [App] = []
  /// Snapshot rewrites, when `recordSnapshots` is set. No two have bytes in common.
  var edits: [Edit] = []
  /// What the file will say for each `expect` that has run, by its `insertAt`, when `recordSnapshots` is set.
  private var settled: [Int: String] = [:]
  var recordSnapshots = false
  let limits: Limits

  private let fields: [String: [String]]
  private let caseNames: Set<String>
  private static let methods: Set<String> = [
    "with", "then", "append", "map", "filter", "send", "expect_effect", "respond", "expect_failure",
    "at", "set", "slice", "reverse", "fold", "sort", "sort_by", "contains", "join",
    "chars", "lower", "is_alnum", "to_int", "to_string", "get", "has", "remove", "keys", "values",
    "enumerated", "entries", "or", "or_err", "first", "last", "drop_last", "any", "all", "sum",
    "add", "items", "bytes", "decode_utf8",
  ]
  /// Methods that never call user code, so `x = x.method(...)` can update `x` in place.
  private static let inPlaceMethods: Set<String> = ["append", "set", "drop_last", "remove", "add"]
  private static let maxDepth = 100_000
  private var depth = 0

  // MARK: Budgets

  private struct Budget {
    let what: String
    let flag: String
    let stepLimit: Int
    let stepStart: Int
    /// Heap in use at this budget's first memory sample. Sampling costs about 50 µs, so a
    /// budget doesn't take one until it has run 4096 steps or is about to build a big value.
    var heapBase: Int?
    /// The first step past the budget. With the largest --max-steps that's past the last Int, so it stops there.
    var deadline: Int {
      let (end, overflow) = (stepStart + 1).addingReportingOverflow(stepLimit)
      return overflow ? Int.max : end
    }
  }
  /// Rough bytes per item, for charging a big value before it's built.
  private static let bytesPerItem = 48
  /// Items built since the last memory sample. Sampling again after 65,536 of them keeps a
  /// loop of medium-sized allocations from outgrowing the budget between step samples.
  private var unsampledItems = 0
  private var steps = 0
  private var stepDeadline = Int.max
  private var budgets: [Budget] = []
  private var lastLoc = Loc(line: 1, col: 1)

  init(program: Program, limits: Limits = Limits()) {
    self.limits = limits
    fields = Dictionary(program.types.map { ($0.name, $0.fields) }, uniquingKeysWith: { first, _ in first })
    caseNames = Set(program.enums.flatMap { $0.cases.map(\.name) })
    for decl in program.enums {
      for c in decl.cases {
        globals.define(c.name, c.arity == 0 ? .variant(c.name, []) : .constructor(c.name, c.arity))
      }
    }
    for fn in program.fns {
      globals.define(fn.name, .closure(Closure(params: fn.params, body: .block(fn.body), env: globals)))
    }
    globals.define("http", .module("http"))
    globals.define(
      "start",
      .builtin("start", { [unowned self] args, named, loc in
        guard args.count == 1, named.isEmpty else {
          throw KiteError(message: "start takes one argument, the initial state", loc: loc)
        }
        let app = App(state: args[0])
        self.apps.append(app)
        return .app(app)
      }))
    globals.define(
      "range",
      .builtin("range", { [unowned self] args, named, loc in
        guard args.count == 2, named.isEmpty, case .int(let from) = args[0], case .int(let to) = args[1] else {
          throw KiteError(message: "range takes (from, to) and counts from up to, not including, to", loc: loc)
        }
        guard from < to else { return .list([]) }
        let (size, overflow) = to.subtractingReportingOverflow(from)
        try self.checkSize(overflow ? Int.max : size, "range(\(from), \(to))", loc)
        try self.allocated(size, loc)
        return .list((from..<to).map { .int($0) })
      }))
    defineEmpty("dict", .dict(Dict()), hint: "add entries with .set(key, value)")
    defineEmpty("set", .set(Dict()), hint: "add items with .add(item)")
    defineIntBuiltin("min", arity: 2) { ints, _ in Swift.min(ints[0], ints[1]) }
    defineIntBuiltin("max", arity: 2) { ints, _ in Swift.max(ints[0], ints[1]) }
    defineIntBuiltin("abs", arity: 1) { ints, loc in
      guard ints[0] != Int.min else { throw KiteError(message: "integer overflow in abs", loc: loc) }
      return Swift.abs(ints[0])
    }
  }

  private func defineEmpty(_ name: String, _ empty: Value, hint: String) {
    globals.define(
      name,
      .builtin(name, { args, named, loc in
        guard args.isEmpty, named.isEmpty else {
          throw KiteError(message: "\(name)() takes no arguments; \(hint)", loc: loc)
        }
        return empty
      }))
  }

  private func defineIntBuiltin(_ name: String, arity: Int, _ body: @escaping ([Int], Loc) throws -> Int) {
    globals.define(
      name,
      .builtin(name, { args, named, loc in
        let ints = args.compactMap { arg -> Int? in
          if case .int(let n) = arg { return n }
          return nil
        }
        guard ints.count == arity, args.count == arity, named.isEmpty else {
          throw KiteError(message: "\(name) takes \(arity) Int(s)", loc: loc)
        }
        return .int(try body(ints, loc))
      }))
  }

  /// Runs `body` under a fresh step and memory budget. Budgets nest: an update inside a test
  /// counts against both.
  func withBudget<T>(_ what: String, isUpdate: Bool = false, _ body: () throws -> T) throws -> T {
    let budget = Budget(
      what: what, flag: isUpdate ? "--max-update-steps" : "--max-steps",
      stepLimit: isUpdate ? limits.updateSteps : limits.steps, stepStart: steps, heapBase: nil)
    budgets.append(budget)
    stepDeadline = Swift.min(stepDeadline, budget.deadline)
    defer {
      budgets.removeLast()
      stepDeadline = budgets.map(\.deadline).min() ?? Int.max
    }
    return try body()
  }

  private func tick() throws {
    steps &+= 1
    guard steps >= stepDeadline || steps & 4095 == 0 else { return }
    for (i, budget) in budgets.enumerated() where steps - budget.stepStart > budget.stepLimit {
      try fail(i, "\(budget.what) ran out of steps: it took more than \(budget.stepLimit) (\(budget.flag))")
    }
    if steps & 4095 == 0 { try checkMemory() }
  }

  /// Checks the heap against every budget, counting `adding` bytes about to be allocated. An
  /// overrun is blamed on the innermost budget, since that's the code running now: inside an
  /// update, rolling it back frees what it built.
  private func checkMemory(adding: Int = 0) throws {
    guard !budgets.isEmpty else { return }
    let heap = heapBytesInUse()
    var over = false
    for i in budgets.indices {
      guard let base = budgets[i].heapBase else {
        budgets[i].heapBase = heap
        continue
      }
      over = over || heap + adding - base > limits.memoryBytes
    }
    if over {
      let i = budgets.count - 1
      try fail(i, "\(budgets[i].what) needed more than \(limits.memoryBytes >> 20) MB of memory (--max-memory)")
    }
  }

  /// The outermost budget belongs to the test, so running it out ends the test. An inner
  /// budget belongs to an update, which can be rolled back.
  private func fail(_ budgetIndex: Int, _ message: String) throws -> Never {
    let error = KiteError(message: message, loc: lastLoc)
    if budgetIndex == 0 { throw TestAbort(error: error) }
    throw error
  }

  /// Counts `count` newly built items toward the next memory sample.
  private func allocated(_ count: Int, _ loc: Loc) throws {
    unsampledItems &+= count
    guard unsampledItems >= 65_536 else { return }
    unsampledItems = 0
    lastLoc = loc
    try checkMemory()
  }

  private func checkSize(_ count: Int, _ what: String, _ loc: Loc) throws {
    if count >= 16_384 && count <= limits.items {
      lastLoc = loc
      try checkMemory(adding: count * Interpreter.bytesPerItem)
    }
    guard count > limits.items else { return }
    throw KiteError(
      message: "\(what) would hold \(count) items; a value can hold at most \(limits.items) (--max-items)",
      loc: loc)
  }

  /// A value growing by one item in place. The item is already built, so there's nothing big
  /// to charge up front: check the item limit and count one item toward the next sample.
  /// Sampling here on every call made each append past 16,384 items cost a heap probe.
  private func checkGrowth(_ count: Int, _ what: String, _ loc: Loc) throws {
    guard count <= limits.items else {
      throw KiteError(
        message: "\(what) would hold \(count) items; a value can hold at most \(limits.items) (--max-items)",
        loc: loc)
    }
    try allocated(1, loc)
  }

  private func indexError(_ i: Int, _ count: Int, _ loc: Loc) -> KiteError {
    KiteError(message: "index \(i) is out of range for a list of \(count) item(s)", loc: loc)
  }

  // MARK: Statements

  func run(_ stmts: [Stmt], _ env: Env) throws -> Value {
    var last = Value.unit
    for stmt in stmts {
      last = .unit
      switch stmt {
      case .let(let pattern, let expr, let loc):
        try bind(pattern, try eval(expr, env), in: env, loc, what: "let")
      case .var(let pattern, let expr, let loc):
        try bind(pattern, try eval(expr, env), in: env, loc, what: "var", mutable: true)
      case .assign(let name, let path, let expr, let loc):
        lastLoc = loc
        try assign(name, path, expr, env, loc)
      case .for(let pattern, let itemsExpr, let body, let loc):
        let items = try eval(itemsExpr, env)
        guard case .list(let list) = items else {
          throw KiteError(
            message: "for needs a List, got \(render(items)); use s.chars() for a String, d.entries() for a Dict and s.items() for a Set",
            loc: loc)
        }
        loop: for item in list {
          let scope = Env(parent: env)
          try bind(pattern, item, in: scope, loc, what: "for")
          do {
            _ = try run(body, scope)
          } catch Signal.breakLoop {
            break loop
          } catch Signal.continueLoop {
            continue loop
          }
        }
      case .while(let condition, let capExpr, let body, let loc):
        guard case .int(let cap) = try eval(capExpr, env), cap >= 0 else {
          throw KiteError(message: "a while loop's cap must be an Int of 0 or more", loc: loc)
        }
        var iterations = 0
        loop: while true {
          guard case .bool(let keepGoing) = try eval(condition, env) else {
            throw KiteError(message: "while needs a Bool condition", loc: loc)
          }
          if !keepGoing { break }
          guard iterations < cap else {
            throw KiteError(message: "while loop at \(loc) hit its cap of \(cap) iterations", loc: loc)
          }
          iterations += 1
          do {
            _ = try run(body, Env(parent: env))
          } catch Signal.breakLoop {
            break loop
          } catch Signal.continueLoop {
            continue loop
          }
        }
      case .break(let loc):
        throw Signal.breakLoop(loc)
      case .continue(let loc):
        throw Signal.continueLoop(loc)
      case .return(let expr, let loc):
        throw Signal.returnValue(try eval(expr, env), loc)
      case .expr(let expr):
        last = try eval(expr, env)
      case .expect(let expectation):
        lastLoc = expectation.loc
        try check(expectation, env)
      }
    }
    return last
  }

  private func assign(_ name: String, _ path: [Expr], _ expr: Expr, _ env: Env, _ loc: Loc) throws {
    let outcome: Env.Assignment
    if path.isEmpty, case .call(.field(.name(let receiver, _), let method, _), let args, let callLoc) = expr,
      receiver == name, Interpreter.inPlaceMethods.contains(method), args.allSatisfy({ $0.label == nil })
    {
      // `x = x.append(v)` and friends: evaluate the arguments first, since they may read x.
      let values = try args.map { try eval($0.value, env) }
      outcome = try env.update(name) { try mutate(&$0, method, values, callLoc) }
    } else if path.isEmpty {
      outcome = env.assign(name, try eval(expr, env))
    } else {
      let indices = try path.map { try eval($0, env) }
      let value = try eval(expr, env)
      outcome = try env.update(name) { try setPath(&$0, indices[...], value, loc) }
    }
    switch outcome {
    case .done: break
    case .notVar: throw KiteError(message: "'\(name)' is not a var; declare it with var to assign it", loc: loc)
    case .captured: throw KiteError(message: "can't assign to '\(name)' inside a lambda", loc: loc)
    case .unknown: throw KiteError(message: "unknown name '\(name)'", loc: loc)
    }
  }

  /// Applies an in-place method to a value that has been moved out of its var. Each case checks
  /// everything that can fail before it changes anything.
  ///
  /// `target = .unit` before each change drops the enum's own reference, so the array or dict
  /// bound by `if case` is the only one left and Swift changes it without copying.
  private func mutate(_ target: inout Value, _ method: String, _ args: [Value], _ loc: Loc) throws {
    func arity(_ n: Int, _ shape: String) throws {
      guard args.count == n else { throw KiteError(message: "\(method) takes \(shape)", loc: loc) }
    }
    if case .list(var items) = target, ["append", "set", "drop_last"].contains(method) {
      switch method {
      case "append":
        try arity(1, "one item")
        try checkGrowth(items.count + 1, "this list", loc)
        target = .unit
        items.append(args[0])
      case "set":
        try arity(2, "(index, value)")
        guard case .int(let i) = args[0] else { throw KiteError(message: "set needs an Int index", loc: loc) }
        guard items.indices.contains(i) else { throw indexError(i, items.count, loc) }
        target = .unit
        items[i] = args[1]
      default:
        try arity(0, "no arguments")
        target = .unit
        if !items.isEmpty { items.removeLast() }
      }
      target = .list(items)
    } else if case .dict(var d) = target, ["set", "remove"].contains(method) {
      if method == "set" {
        try arity(2, "(key, value)")
        if d.get(args[0]) == nil { try checkGrowth(d.entries.count + 1, "this dict", loc) }
        target = .unit
        d.set(args[0], args[1])
      } else {
        try arity(1, "one key")
        target = .unit
        d.remove(args[0])
      }
      target = .dict(d)
    } else if case .set(var s) = target, ["add", "remove"].contains(method) {
      try arity(1, "one item")
      if method == "add" {
        if s.get(args[0]) == nil { try checkGrowth(s.entries.count + 1, "this set", loc) }
        target = .unit
        s.set(args[0], .unit)
      } else {
        target = .unit
        s.remove(args[0])
      }
      target = .set(s)
    } else {
      // Not one of the in-place combinations, like `xs = xs.remove(1)` on a List. The general
      // path reports the error or does the ordinary copy.
      target = try self.method(target, method, args, [:], loc)
    }
  }

  /// `xs[i][j] = value`: replaces one item, moving each level out of its parent first so that
  /// unshared lists change in place.
  private func setPath(_ target: inout Value, _ path: ArraySlice<Value>, _ value: Value, _ loc: Loc) throws {
    guard let first = path.first else {
      target = value
      return
    }
    guard case .list(var items) = target else {
      throw KiteError(message: "only list items can be assigned with [i], not items of \(render(target))", loc: loc)
    }
    guard case .int(let i) = first else { throw KiteError(message: "an index must be an Int", loc: loc) }
    guard items.indices.contains(i) else { throw indexError(i, items.count, loc) }
    target = .unit
    var element = items[i]
    items[i] = .unit
    defer {
      items[i] = element
      target = .list(items)
    }
    try setPath(&element, path.dropFirst(), value, loc)
  }

  private func bind(
    _ pattern: Pattern, _ value: Value, in env: Env, _ loc: Loc, what: String, mutable: Bool = false
  ) throws {
    var bindings: [(String, Value)] = []
    guard match(pattern, value, &bindings) else {
      throw KiteError(message: "\(what) pattern doesn't match \(render(value))", loc: loc)
    }
    for (name, bound) in bindings { env.define(name, bound, mutable: mutable) }
  }

  private func check(_ x: Expect, _ env: Env) throws {
    if x.asserts { return try assert(x, env) }
    let actual = try eval(x.actual, env)
    let expected = try x.expected.map { try eval($0, env) }
    let matches = expected.map { equal(actual, $0) } ?? false
    if recordSnapshots {
      let column = x.indent.count + "expect ".count + x.source.count + " == ".count
      let text = pretty(actual, indent: x.indent, column: column)
      // The file holds one value for each `expect`, however often it runs. Its first run settles it.
      if let first = settled[x.insertAt] {
        if first == text { return }
        throw KiteError(
          message: "expect \(x.source) gives different values, and --record can write only one"
            + "\n  first: \(first)\n  now:   \(text)", loc: x.loc)
      }
      let range = x.replace ?? x.insertAt..<x.insertAt
      // An `expect` inside the right side of another one has bytes in common with it. The first edit stays, and
      // the other `expect` fails as it would without --record.
      if matches || !edits.contains(where: { $0.range.lowerBound < range.upperBound && range.lowerBound < $0.range.upperBound }) {
        settled[x.insertAt] = text
        if !matches { edits.append(Edit(range: range, text: " == " + text)) }
        return
      }
    }
    if matches { return }
    guard let expected else {
      throw KiteError(
        message: "expect \(x.source) has nothing to compare with. Its value is\n  "
          + pretty(actual, indent: "  ", column: 2)
          + "\nadd == and the value you expect, or run kite test --record to write this one into the file",
        loc: x.loc)
    }
    throw KiteError(
      message: "expect \(x.source) failed\n" + diff(expected: expected, actual: actual), loc: x.loc)
  }

  /// A comparison names both sides when it fails. Each side is evaluated once.
  private func assert(_ x: Expect, _ env: Env) throws {
    var sides = ""
    let result: Value
    if case .binary(let op, let lhs, let rhs, let loc) = x.actual, op != "&&", op != "||" {
      let scope = Env(parent: env)
      let left = try eval(lhs, env)
      let right = try eval(rhs, env)
      scope.define(" left", left, mutable: false)
      scope.define(" right", right, mutable: false)
      result = try eval(.binary(op, .name(" left", loc), .name(" right", loc), loc), scope)
      sides = "\n  left:  \(render(left))\n  right: \(render(right))"
    } else {
      result = try eval(x.actual, env)
    }
    guard case .bool(let passed) = result else {
      throw KiteError(message: "expect \(x.source) needs a Bool, got \(render(result))", loc: x.loc)
    }
    if !passed { throw KiteError(message: "expect \(x.source) failed: it is false" + sides, loc: x.loc) }
  }

  // MARK: Expressions

  func eval(_ expr: Expr, _ env: Env) throws -> Value {
    try tick()
    switch expr {
    case .int(let n): return .int(n)
    case .string(let s): return .string(s)
    case .bool(let b): return .bool(b)
    case .name(let name, let loc):
      guard let value = env.lookup(name) else {
        throw KiteError(message: "unknown name '\(name)'", loc: loc)
      }
      return value
    case .list(let items):
      let values = try items.map { try eval($0, env) }
      if values.count > 64 { try allocated(values.count, lastLoc) }
      return .list(values)
    case .record(let type, let given, let loc):
      guard let declared = fields[type] else { throw KiteError(message: "unknown type '\(type)'", loc: loc) }
      if let extra = given.first(where: { !declared.contains($0.0) }) {
        throw KiteError(message: "\(type) has no field '\(extra.0)'", loc: loc)
      }
      var values: [(String, Value)] = []
      for name in declared {
        guard let field = given.first(where: { $0.0 == name }) else {
          throw KiteError(message: "\(type) is missing field '\(name)'", loc: loc)
        }
        values.append((name, try eval(field.1, env)))
      }
      return .record(type, values)
    case .field(let object, let name, let loc):
      return try field(try eval(object, env), name, loc)
    case .call(let callee, let args, let loc):
      lastLoc = loc
      let function = try eval(callee, env)
      var positional: [Value] = []
      var named: [String: Value] = [:]
      for arg in args {
        let value = try eval(arg.value, env)
        if let label = arg.label { named[label] = value } else { positional.append(value) }
      }
      return try call(function, positional, named, loc)
    case .binary(let op, let lhs, let rhs, let loc):
      return try binary(op, lhs, rhs, env, loc)
    case .not(let operand, let loc):
      guard case .bool(let b) = try eval(operand, env) else {
        throw KiteError(message: "'!' needs a Bool", loc: loc)
      }
      return .bool(!b)
    case .match(let subject, let arms, let loc):
      let value = try eval(subject, env)
      for arm in arms {
        var bindings: [(String, Value)] = []
        if match(arm.pattern, value, &bindings) {
          let scope = Env(parent: env)
          for (name, bound) in bindings { scope.define(name, bound) }
          return try eval(arm.body, scope)
        }
      }
      throw KiteError(message: "no arm matched \(render(value))", loc: loc)
    case .ifElse(let condition, let then, let otherwise, let loc):
      guard case .bool(let b) = try eval(condition, env) else {
        throw KiteError(message: "if needs a Bool condition", loc: loc)
      }
      if b { return try eval(then, env) }
      guard let otherwise else { return .unit }
      return try eval(otherwise, env)
    case .ifLet(let pattern, let subject, let then, let otherwise, _):
      let value = try eval(subject, env)
      var bindings: [(String, Value)] = []
      if match(pattern, value, &bindings) {
        let scope = Env(parent: env)
        for (name, bound) in bindings { scope.define(name, bound) }
        return try eval(then, scope)
      }
      guard let otherwise else { return .unit }
      return try eval(otherwise, env)
    case .index(let base, let indexExpr, let loc):
      let container = try eval(base, env)
      let key = try eval(indexExpr, env)
      switch (container, key) {
      case (.list(let items), .int(let i)):
        guard items.indices.contains(i) else { throw indexError(i, items.count, loc) }
        return items[i]
      case (.list, _):
        throw KiteError(message: "a list index must be an Int, got \(render(key))", loc: loc)
      case (.string, _):
        throw KiteError(message: "Strings can't be indexed; index their characters with s.chars()[i]", loc: loc)
      case (.dict, _):
        throw KiteError(message: "Dicts can't be indexed; d.get(key) returns an Option", loc: loc)
      case (.tuple, _):
        throw KiteError(message: "tuples can't be indexed; read fields with t.0, t.1", loc: loc)
      default:
        throw KiteError(message: "\(render(container)) can't be indexed", loc: loc)
      }
    case .lambda(let params, let body, _):
      return .closure(Closure(params: params, body: body, env: env))
    case .block(let stmts):
      return try run(stmts, Env(parent: env))
    case .tuple(let items):
      return .tuple(try items.map { try eval($0, env) })
    case .propagate(let inner, let loc):
      let value = try eval(inner, env)
      if case .variant(let tag, let payload) = value {
        switch (tag, payload.count) {
        case ("ok", 1), ("some", 1): return payload[0]
        case ("err", 1), ("none", 0): throw Signal.returnValue(value, loc)
        default: break
        }
      }
      throw KiteError(message: "? needs a Result or an Option, got \(render(value))", loc: loc)
    }
  }

  private func match(_ pattern: Pattern, _ value: Value, _ bindings: inout [(String, Value)]) -> Bool {
    switch pattern {
    case .wildcard:
      return true
    case .bind(let name, _):
      if caseNames.contains(name) {
        guard case .variant(let actual, let payload) = value else { return false }
        return actual == name && payload.isEmpty
      }
      bindings.append((name, value))
      return true
    case .variant(let name, let subpatterns, _):
      guard case .variant(let actual, let payload) = value, actual == name,
        payload.count == subpatterns.count
      else { return false }
      for (subpattern, item) in zip(subpatterns, payload) {
        if !match(subpattern, item, &bindings) { return false }
      }
      return true
    case .int(let n):
      guard case .int(let m) = value else { return false }
      return m == n
    case .string(let s):
      guard case .string(let t) = value else { return false }
      return s == t
    case .bool(let b):
      guard case .bool(let c) = value else { return false }
      return b == c
    case .tuple(let subpatterns, _):
      guard case .tuple(let items) = value, items.count == subpatterns.count else { return false }
      for (subpattern, item) in zip(subpatterns, items) {
        if !match(subpattern, item, &bindings) { return false }
      }
      return true
    }
  }

  private func binary(_ op: String, _ lhs: Expr, _ rhs: Expr, _ env: Env, _ loc: Loc) throws -> Value {
    let a = try eval(lhs, env)
    if op == "&&" || op == "||" {
      guard case .bool(let x) = a else {
        throw KiteError(message: "'\(op)' needs Bool operands, got \(render(a))", loc: loc)
      }
      if op == "&&" && !x { return .bool(false) }
      if op == "||" && x { return .bool(true) }
      let b = try eval(rhs, env)
      guard case .bool = b else {
        throw KiteError(message: "'\(op)' needs Bool operands, got \(render(b))", loc: loc)
      }
      return b
    }
    let b = try eval(rhs, env)
    switch (op, a, b) {
    case ("==", _, _): return .bool(equal(a, b))
    case ("!=", _, _): return .bool(!equal(a, b))
    case ("+", .string(let x), .string(let y)):
      try checkSize(x.utf8.count + y.utf8.count, "this String", loc)
      try allocated((x.utf8.count + y.utf8.count) / 8, loc)
      return .string(x + y)
    case ("+", .list(let x), .list(let y)):
      try checkSize(x.count + y.count, "this list", loc)
      try allocated(x.count + y.count, loc)
      return .list(x + y)
    case (_, .string(let x), .string(let y)):
      switch op {
      case "<": return .bool(x < y)
      case ">": return .bool(x > y)
      case "<=": return .bool(x <= y)
      case ">=": return .bool(x >= y)
      default: break
      }
    case (_, .int(let x), .int(let y)):
      func checked(_ result: (partialValue: Int, overflow: Bool)) throws -> Value {
        guard !result.overflow else { throw KiteError(message: "integer overflow in \(x) \(op) \(y)", loc: loc) }
        return .int(result.partialValue)
      }
      switch op {
      case "+": return try checked(x.addingReportingOverflow(y))
      case "-": return try checked(x.subtractingReportingOverflow(y))
      case "*": return try checked(x.multipliedReportingOverflow(by: y))
      case "/", "%":
        guard y != 0 else { throw KiteError(message: "division by zero", loc: loc) }
        return try checked(op == "/" ? x.dividedReportingOverflow(by: y) : x.remainderReportingOverflow(dividingBy: y))
      case "<": return .bool(x < y)
      case ">": return .bool(x > y)
      case "<=": return .bool(x <= y)
      case ">=": return .bool(x >= y)
      default: break
      }
    default: break
    }
    throw KiteError(message: "can't apply '\(op)' to \(render(a)) and \(render(b))", loc: loc)
  }

  // MARK: Fields and calls

  private func field(_ value: Value, _ name: String, _ loc: Loc) throws -> Value {
    switch value {
    case .record(let type, let fields):
      if let field = fields.first(where: { $0.0 == name }) { return field.1 }
      if Interpreter.methods.contains(name) { return .method(value, name) }
      throw KiteError(
        message: "\(type) has no field '\(name)'; its fields are \(fields.map { $0.0 }.joined(separator: ", "))",
        loc: loc)
    case .list(let items) where name == "count":
      return .int(items.count)
    case .string(let s) where name == "count":
      return .int(s.count)
    case .dict(let d) where name == "count", .set(let d) where name == "count":
      return .int(d.entries.count)
    case .module("http"):
      switch name {
      case "get": return httpEffect("get", arity: 1)
      case "post": return httpEffect("post", arity: 2)
      default: throw KiteError(message: "http has no '\(name)'; it has get and post", loc: loc)
      }
    case .app(let app) where name == "state":
      return app.state
    case .tuple(let items) where Int(name) != nil:
      guard let i = Int(name), i < items.count else {
        throw KiteError(message: "a \(items.count)-tuple has no field .\(name)", loc: loc)
      }
      return items[i]
    default:
      guard Interpreter.methods.contains(name) else {
        throw KiteError(message: "\(render(value)) has no field '\(name)'", loc: loc)
      }
      return .method(value, name)
    }
  }

  private func httpEffect(_ name: String, arity: Int) -> Value {
    .builtin("http.\(name)", { args, named, loc in
      guard args.count == arity, named.keys.allSatisfy({ $0 == "on" }), case .string = args[0] else {
        let shape = arity == 1 ? "(url, on: action)" : "(url, body, on: action)"
        throw KiteError(message: "http.\(name) takes \(shape); on: is optional", loc: loc)
      }
      return .effect(Effect(kind: "http.\(name)", args: args, on: named["on"]))
    })
  }

  func call(_ function: Value, _ args: [Value], _ named: [String: Value], _ loc: Loc) throws -> Value {
    switch function {
    case .closure(let closure):
      guard named.isEmpty else {
        throw KiteError(message: "functions take positional arguments; drop the labels", loc: loc)
      }
      guard args.count == closure.params.count else {
        throw KiteError(message: "expected \(closure.params.count) argument(s), got \(args.count)", loc: loc)
      }
      depth += 1
      defer { depth -= 1 }
      guard depth < Interpreter.maxDepth else {
        throw KiteError(message: "recursion is deeper than \(Interpreter.maxDepth) calls", loc: loc)
      }
      guard let captured = closure.env else {
        throw KiteError(message: "internal error: a lambda outlived the scope it was made in", loc: loc)
      }
      let scope = Env(parent: captured, isCall: true)
      for (param, arg) in zip(closure.params, args) { scope.define(param, arg) }
      do {
        return try eval(closure.body, scope)
      } catch Signal.returnValue(let value, _) {
        return value
      } catch Signal.breakLoop(let at), Signal.continueLoop(let at) {
        throw KiteError(message: "break and continue only work inside a loop", loc: at)
      }
    case .constructor(let name, let arity):
      guard named.isEmpty, args.count == arity else {
        throw KiteError(message: "\(name) takes \(arity) value(s)", loc: loc)
      }
      return .variant(name, args)
    case .builtin(_, let body):
      return try body(args, named, loc)
    case .method(let receiver, let name):
      return try method(receiver, name, args, named, loc)
    default:
      throw KiteError(message: "\(render(function)) is not a function", loc: loc)
    }
  }

  private func method(
    _ receiver: Value, _ name: String, _ args: [Value], _ named: [String: Value], _ loc: Loc
  ) throws -> Value {
    func one() throws -> Value {
      guard args.count == 1, named.isEmpty else {
        throw KiteError(message: "\(name) takes one argument", loc: loc)
      }
      return args[0]
    }
    func none() throws {
      guard args.isEmpty, named.isEmpty else { throw KiteError(message: "\(name) takes no arguments", loc: loc) }
    }
    func two() throws -> (Value, Value) {
      guard args.count == 2, named.isEmpty else { throw KiteError(message: "\(name) takes two arguments", loc: loc) }
      return (args[0], args[1])
    }
    /// Slices clamp to the bounds instead of failing, like Python's.
    func bounds(_ count: Int) throws -> Range<Int> {
      guard case (.int(let from), .int(let to)) = try two() else {
        throw KiteError(message: "slice takes (from, to) Ints", loc: loc)
      }
      let lo = Swift.min(Swift.max(from, 0), count)
      return lo..<Swift.min(Swift.max(to, lo), count)
    }
    func option(_ value: Value?) -> Value {
      value.map { .variant("some", [$0]) } ?? .variant("none", [])
    }
    func predicate(_ f: Value, _ item: Value) throws -> Bool {
      guard case .bool(let result) = try call(f, [item], [:], loc) else {
        throw KiteError(message: "\(name)'s function must return a Bool", loc: loc)
      }
      return result
    }
    func effects() throws -> [Effect] {
      try args.map { arg in
        guard case .effect(let effect) = arg else {
          throw KiteError(message: "then takes effects like http.get(url, on: action), not \(render(arg))", loc: loc)
        }
        return effect
      }
    }

    switch (receiver, name) {
    case (.record(let type, let fields), "with"):
      guard args.isEmpty else {
        throw KiteError(message: "with takes labeled values: \(type).with(field: value)", loc: loc)
      }
      var updated = fields
      for (label, value) in named {
        guard let i = updated.firstIndex(where: { $0.0 == label }) else {
          throw KiteError(message: "\(type) has no field '\(label)'", loc: loc)
        }
        updated[i].1 = value
      }
      return .record(type, updated)
    case (.next(let state, let pending), "then"):
      return .next(state, pending + (try effects()))
    case (_, "then"):
      return .next(receiver, try effects())

    // Lists. The ones that grow or replace an item share their checks with the in-place path.
    case (.list(let items), "append"), (.list(let items), "set"), (.list(let items), "drop_last"):
      try allocated(items.count, loc)
      var copy = receiver
      try mutate(&copy, name, args, loc)
      return copy
    case (.dict, "set"), (.dict, "remove"), (.set, "add"), (.set, "remove"):
      var copy = receiver
      try mutate(&copy, name, args, loc)
      return copy
    case (.list(let items), "map"):
      let f = try one()
      try allocated(items.count, loc)
      return .list(try items.map { try call(f, [$0], [:], loc) })
    case (.list(let items), "filter"):
      let f = try one()
      try allocated(items.count, loc)
      return .list(try items.filter { try predicate(f, $0) })
    case (.list(let items), "any"):
      let f = try one()
      return .bool(try items.contains { try predicate(f, $0) })
    case (.list(let items), "all"):
      let f = try one()
      return .bool(try items.allSatisfy { try predicate(f, $0) })
    case (.list(let items), "sum"):
      try none()
      var total = 0
      for item in items {
        guard case .int(let n) = item else { throw KiteError(message: "sum needs a list of Ints", loc: loc) }
        let (next, overflow) = total.addingReportingOverflow(n)
        guard !overflow else { throw KiteError(message: "integer overflow in sum", loc: loc) }
        total = next
      }
      return .int(total)
    case (.list(let items), "at"):
      guard case .int(let i) = try one() else { throw KiteError(message: "at needs an Int index", loc: loc) }
      return option(items.indices.contains(i) ? items[i] : nil)
    case (.list(let items), "first"):
      try none()
      return option(items.first)
    case (.list(let items), "last"):
      try none()
      return option(items.last)
    case (.list(let items), "enumerated"):
      try none()
      try allocated(items.count, loc)
      return .list(items.enumerated().map { .tuple([.int($0.offset), $0.element]) })
    case (.list(let items), "slice"):
      return .list(Array(items[try bounds(items.count)]))
    case (.list(let items), "reverse"):
      try none()
      try allocated(items.count, loc)
      return .list(items.reversed())
    case (.list(let items), "fold"):
      let (initial, f) = try two()
      return try items.reduce(initial) { try call(f, [$0, $1], [:], loc) }
    case (.list(let items), "sort"):
      try none()
      try allocated(items.count, loc)
      return .list(try sortStable(items, keys: items, loc))
    case (.list(let items), "sort_by"):
      let f = try one()
      try allocated(items.count, loc)
      return .list(try sortStable(items, keys: items.map { try call(f, [$0], [:], loc) }, loc))
    case (.list(let items), "contains"):
      let wanted = try one()
      return .bool(items.contains { equal($0, wanted) })
    case (.list(let items), "join"):
      guard case .string(let separator) = try one() else {
        throw KiteError(message: "join takes a String separator", loc: loc)
      }
      let strings = try items.map { item -> String in
        guard case .string(let s) = item else {
          throw KiteError(message: "join needs a list of Strings, found \(render(item))", loc: loc)
        }
        return s
      }
      try checkSize(strings.reduce(0) { $0 + $1.utf8.count } + separator.utf8.count * strings.count, "this String", loc)
      return .string(strings.joined(separator: separator))

    case (.list(let items), "decode_utf8"):
      try none()
      try allocated(items.count, loc)
      let bytes = try items.map { item -> UInt8 in
        guard case .int(let n) = item, let byte = UInt8(exactly: n) else {
          throw KiteError(
            message: "decode_utf8 needs a list of bytes, Ints from 0 to 255, found \(render(item))", loc: loc)
        }
        return byte
      }
      // Each invalid part becomes U+FFFD. `decode_utf8` in runtime/kite.c does the same.
      let text = String(decoding: bytes, as: UTF8.self)
      try checkSize(text.utf8.count, "this String", loc)
      return .string(text)

    case (.variant(let tag, let payload), "or"):
      let fallback = try one()
      switch (tag, payload.count) {
      case ("some", 1), ("ok", 1): return payload[0]
      case ("none", 0), ("err", 1): return fallback
      default: throw KiteError(message: "or works on an Option or a Result, not \(render(receiver))", loc: loc)
      }
    case (.variant(let tag, let payload), "or_err"):
      let error = try one()
      switch (tag, payload.count) {
      case ("some", 1): return .variant("ok", payload)
      case ("none", 0): return .variant("err", [error])
      default: throw KiteError(message: "or_err turns an Option into a Result, not \(render(receiver))", loc: loc)
      }

    case (.string(let s), "chars"):
      try none()
      try allocated(s.utf8.count, loc)
      return .list(s.map { .string(String($0)) })
    case (.string(let s), "bytes"):
      try none()
      try checkSize(s.utf8.count, "this list", loc)
      try allocated(s.utf8.count, loc)
      return .list(s.utf8.map { .int(Int($0)) })
    case (.string(let s), "slice"):
      let chars = Array(s)
      return .string(String(chars[try bounds(chars.count)]))
    case (.string(let s), "lower"):
      try none()
      return .string(s.lowercased())
    case (.string(let s), "is_alnum"):
      try none()
      return .bool(!s.isEmpty && s.allSatisfy { $0.isLetter || $0.isNumber })
    case (.string(let s), "to_int"):
      try none()
      return option(Int(s).map { .int($0) })
    case (.int(let n), "to_string"):
      try none()
      return .string(String(n))

    case (.dict(let d), "get"):
      return option(d.get(try one()))
    case (.dict(let d), "has"), (.set(let d), "has"):
      return .bool(d.get(try one()) != nil)
    case (.dict(let d), "keys"), (.set(let d), "items"):
      try none()
      return .list(d.keys)
    case (.dict(let d), "values"):
      try none()
      return .list(d.values)
    case (.dict(let d), "entries"):
      try none()
      return .list(zip(d.keys, d.values).map { .tuple([$0, $1]) })

    case (.app(let app), "send"):
      try send(app, try one(), loc)
      return .unit
    case (.app(let app), "expect_effect"):
      try expectEffect(app, try one(), loc)
      return .unit
    case (.app(let app), "respond"):
      try respond(app, try one(), loc)
      return .unit
    case (.app(let app), "expect_failure"):
      try expectFailure(app, try one(), loc)
      return .unit
    default:
      throw KiteError(message: "\(render(receiver)) has no method '\(name)'", loc: loc)
    }
  }

  private func sortStable(_ items: [Value], keys: [Value], _ loc: Loc) throws -> [Value] {
    let order = try items.indices.sorted { i, j in
      guard let c = compare(keys[i], keys[j]) else {
        throw KiteError(message: "can't sort: \(render(keys[i])) and \(render(keys[j])) don't compare", loc: loc)
      }
      return c != 0 ? c < 0 : i < j
    }
    return order.map { items[$0] }
  }

  // MARK: The test host

  /// Runs one action. If update fails for any reason, including running out of its budget,
  /// the action is dropped: the app keeps its state and effects, and the failure is recorded
  /// for the test to check, the way a real host would report it.
  private func send(_ app: App, _ action: Value, _ loc: Loc) throws {
    guard let update = globals.lookup("update") else {
      throw KiteError(message: "app.send needs a top-level fn update(state, action)", loc: loc)
    }
    do {
      let result = try withBudget("update(\(render(action)))", isUpdate: true) {
        try call(update, [app.state, action], [:], loc)
      }
      switch result {
      case .next(let state, let effects):
        app.state = state
        app.pending += effects
      case let state:
        app.state = state
      }
    } catch let failure as KiteError {
      app.failures.append(
        KiteError(message: "update(\(render(action))) failed and was rolled back: \(failure.message)", loc: failure.loc))
    }
  }

  private func expectFailure(_ app: App, _ arg: Value, _ loc: Loc) throws {
    guard case .string(let wanted) = arg else {
      throw KiteError(message: "expect_failure takes part of the failure's message, as a String", loc: loc)
    }
    guard let first = app.failures.first else {
      throw KiteError(message: "expected a failed update mentioning \(quote(wanted)), but every update succeeded", loc: loc)
    }
    guard first.message.contains(wanted) else {
      throw KiteError(
        message: "the next failed update doesn't mention \(quote(wanted))\n+ actual   \(first.message)", loc: loc)
    }
    app.failures.removeFirst()
  }

  private func expectEffect(_ app: App, _ arg: Value, _ loc: Loc) throws {
    guard case .effect(let wanted) = arg else {
      throw KiteError(message: "expect_effect takes an effect, like http.get(\"/todos\")", loc: loc)
    }
    guard app.asserted < app.pending.count else {
      throw KiteError(message: "expected \(renderEffect(wanted)) but no unchecked effects are pending", loc: loc)
    }
    let actual = app.pending[app.asserted]
    guard matches(wanted, actual) else {
      throw KiteError(
        message: "the next effect doesn't match\n- expected \(renderEffect(wanted))\n+ actual   \(renderEffect(actual))",
        loc: loc)
    }
    if actual.on == nil {
      app.pending.remove(at: app.asserted)
    } else {
      app.asserted += 1
    }
  }

  private func respond(_ app: App, _ response: Value, _ loc: Loc) throws {
    guard app.asserted > 0, let on = app.pending.first?.on else {
      throw KiteError(message: "nothing to respond to; check an effect with app.expect_effect first", loc: loc)
    }
    app.pending.removeFirst()
    app.asserted -= 1
    try send(app, try call(on, [response], [:], loc), loc)
  }
}
