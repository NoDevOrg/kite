struct Diagnostic {
  let loc: Loc
  let message: String
}

/// What a block can see. Assignment follows lexical scope but stops at a lambda: vars declared
/// outside one can be read inside it and not assigned.
private struct Scope {
  var names: Set<String> = []
  var vars: Set<String> = []
  var captured: Set<String> = []
  var inLoop = false
  var inFunction = false

  mutating func declare(_ name: String, mutable: Bool) {
    names.insert(name)
    captured.remove(name)
    if mutable { vars.insert(name) } else { vars.remove(name) }
  }

  func enteringLambda(_ params: [String]) -> Scope {
    var inner = self
    inner.captured.formUnion(vars)
    inner.vars = []
    inner.inLoop = false
    inner.inFunction = true
    for param in params { inner.declare(param, mutable: false) }
    return inner
  }
}

/// Static checks that need no types: names resolve, assignments target vars, loop control sits
/// inside loops, record literals list exactly their declared fields, patterns name real cases,
/// and every match handles every case.
final class Checker {
  private let program: Program
  private var diagnostics: [Diagnostic] = []
  private var cases: [String: (enumName: String, arity: Int)] = [:]
  private var enums: [String: [EnumCase]] = [:]
  private var fields: [String: [String]] = [:]
  private var globals = Checker.builtins
  static let builtins: Set<String> = ["http", "start", "range", "dict", "set", "min", "max", "abs"]

  init(program: Program) {
    self.program = program
  }

  func check() -> [Diagnostic] {
    for type in program.types {
      if fields[type.name] != nil { report(type.loc, "type '\(type.name)' is declared twice") }
      fields[type.name] = type.fields
    }
    for decl in program.enums {
      if enums[decl.name] != nil { report(decl.loc, "enum '\(decl.name)' is declared twice") }
      enums[decl.name] = decl.cases
      for c in decl.cases {
        if let existing = cases[c.name] {
          report(c.loc, "case '\(c.name)' is already declared in \(existing.enumName); case names are global")
        } else {
          cases[c.name] = (decl.name, c.arity)
        }
        globals.insert(c.name)
      }
    }
    for fn in program.fns {
      if globals.contains(fn.name) { report(fn.loc, "'\(fn.name)' is already declared") }
      globals.insert(fn.name)
    }
    for fn in program.fns {
      var scope = Scope()
      scope.inFunction = true
      for param in fn.params {
        checkBinding(param, fn.loc)
        scope.declare(param, mutable: false)
      }
      checkBlock(fn.body, scope)
    }
    for test in program.tests { checkBlock(test.body, Scope()) }
    return diagnostics.sorted { ($0.loc.line, $0.loc.col) < ($1.loc.line, $1.loc.col) }
  }

  private func report(_ loc: Loc, _ message: String) {
    diagnostics.append(Diagnostic(loc: loc, message: message))
  }

  /// A variable named after a case would turn into that case inside a pattern, so it's refused.
  private func checkBinding(_ name: String, _ loc: Loc) {
    if cases[name] != nil { report(loc, "'\(name)' is a case name; pick another name for this variable") }
  }

  // MARK: Statements

  private func checkBlock(_ stmts: [Stmt], _ outer: Scope) {
    var scope = outer
    for stmt in stmts {
      switch stmt {
      case .let(let pattern, let expr, let loc), .var(let pattern, let expr, let loc):
        let isVar: Bool
        if case .var = stmt { isVar = true } else { isVar = false }
        checkExpr(expr, scope)
        if case .bind(let name, _) = pattern, cases[name] != nil {
          checkBinding(name, loc)
        } else if !irrefutable(pattern) {
          report(loc, "\(isVar ? "var" : "let") needs a pattern that always matches; use match for the others")
        }
        for name in bindings(pattern) { scope.declare(name, mutable: isVar) }
      case .assign(let name, let path, let expr, let loc):
        for index in path { checkExpr(index, scope) }
        checkExpr(expr, scope)
        if scope.vars.contains(name) {
          break
        } else if scope.captured.contains(name) {
          report(loc, "can't assign to '\(name)' inside a lambda; a lambda can read outer vars but not change them")
        } else if scope.names.contains(name) || globals.contains(name) {
          report(loc, "'\(name)' is not a var; declare it with var to assign it")
        } else {
          report(loc, "unknown name '\(name)'" + suggestion(name, scope.vars.sorted()))
        }
      case .for(let pattern, let items, let body, let loc):
        checkExpr(items, scope)
        if !irrefutable(pattern) { report(loc, "for needs a pattern that always matches") }
        var inner = scope
        inner.inLoop = true
        for name in bindings(pattern) {
          checkBinding(name, loc)
          inner.declare(name, mutable: false)
        }
        checkBlock(body, inner)
      case .while(let condition, let cap, let body, _):
        checkExpr(condition, scope)
        checkExpr(cap, scope)
        var inner = scope
        inner.inLoop = true
        checkBlock(body, inner)
      case .break(let loc), .continue(let loc):
        if !scope.inLoop { report(loc, "break and continue only work inside a for or while loop") }
      case .return(let expr, let loc):
        checkExpr(expr, scope)
        if !scope.inFunction { report(loc, "return only works inside a function") }
      case .expr(let expr):
        checkExpr(expr, scope)
      case .expect(let expectation):
        checkExpr(expectation.actual, scope)
        if let expected = expectation.expected { checkExpr(expected, scope) }
      }
    }
  }

  // MARK: Expressions

  private func checkExpr(_ expr: Expr, _ scope: Scope) {
    switch expr {
    case .int, .string, .bool:
      break
    case .name(let name, let loc):
      if !scope.names.contains(name) && !globals.contains(name) {
        report(loc, "unknown name '\(name)'" + suggestion(name, scope.names.sorted() + globals.sorted()))
      }
    case .list(let items), .tuple(let items):
      for item in items { checkExpr(item, scope) }
    case .record(let type, let given, let loc):
      if let declared = fields[type] {
        let names = given.map { $0.0 }
        for field in declared where !names.contains(field) {
          report(loc, "\(type) is missing field '\(field)'")
        }
        for name in names where !declared.contains(name) {
          report(loc, "\(type) has no field '\(name)'" + suggestion(name, declared))
        }
      } else {
        report(loc, "unknown type '\(type)'" + suggestion(type, fields.keys.sorted()))
      }
      for (_, value) in given { checkExpr(value, scope) }
    case .field(let object, _, _):
      checkExpr(object, scope)
    case .call(let callee, let args, _):
      checkExpr(callee, scope)
      for arg in args { checkExpr(arg.value, scope) }
    case .binary(_, let lhs, let rhs, _):
      checkExpr(lhs, scope)
      checkExpr(rhs, scope)
    case .not(let operand, _):
      checkExpr(operand, scope)
    case .match(let subject, let arms, let loc):
      checkExpr(subject, scope)
      for (i, arm) in arms.enumerated() {
        if i < arms.count - 1 && irrefutable(arm.pattern) {
          var message = "this arm matches everything, so the arms after it never run"
          if case .bind(let name, _) = arm.pattern { message += suggestion(name, cases.keys.sorted()) }
          report(patternLoc(arm.pattern) ?? loc, message)
        }
        var inner = scope
        for name in bindings(arm.pattern) { inner.declare(name, mutable: false) }
        checkExpr(arm.body, inner)
      }
      let gaps = missing(arms.map { $0.pattern })
      if !gaps.isEmpty { report(loc, "match does not handle " + gaps.joined(separator: ", ")) }
    case .ifElse(let condition, let then, let otherwise, _):
      checkExpr(condition, scope)
      checkExpr(then, scope)
      if let otherwise { checkExpr(otherwise, scope) }
    case .ifLet(let pattern, let subject, let then, let otherwise, let loc):
      checkExpr(subject, scope)
      if irrefutable(pattern) { report(loc, "this pattern always matches, so write let instead of if let") }
      var inner = scope
      for name in bindings(pattern) { inner.declare(name, mutable: false) }
      checkExpr(then, inner)
      if let otherwise { checkExpr(otherwise, scope) }
    case .index(let base, let index, _):
      checkExpr(base, scope)
      checkExpr(index, scope)
    case .lambda(let params, let body, let loc):
      for param in params { checkBinding(param, loc) }
      checkExpr(body, scope.enteringLambda(params))
    case .block(let stmts):
      checkBlock(stmts, scope)
    case .propagate(let inner, let loc):
      checkExpr(inner, scope)
      if !scope.inFunction { report(loc, "? only works inside a function, where it can return early") }
    }
  }

  // MARK: Patterns

  /// Reports bad case names and arities, and returns the names the pattern binds.
  private func bindings(_ pattern: Pattern) -> [String] {
    switch pattern {
    case .bind(let name, _):
      return cases[name] != nil ? [] : [name]
    case .variant(let name, let subpatterns, let loc):
      if let c = cases[name] {
        if c.arity != subpatterns.count {
          report(loc, "\(name) carries \(c.arity) value(s) but the pattern has \(subpatterns.count)")
        }
      } else {
        report(loc, "unknown case '\(name)'" + suggestion(name, cases.keys.sorted()))
      }
      return subpatterns.flatMap { bindings($0) }
    case .tuple(let subpatterns, _):
      return subpatterns.flatMap { bindings($0) }
    default:
      return []
    }
  }

  private func irrefutable(_ pattern: Pattern) -> Bool {
    switch pattern {
    case .wildcard: return true
    case .bind(let name, _): return cases[name] == nil
    case .tuple(let subpatterns, _): return subpatterns.allSatisfy { irrefutable($0) }
    default: return false
    }
  }

  private func patternLoc(_ pattern: Pattern) -> Loc? {
    switch pattern {
    case .bind(_, let loc), .variant(_, _, let loc), .tuple(_, let loc): return loc
    default: return nil
    }
  }

  private enum Head {
    case constructor(String, [Pattern])
    case literal
    case any
  }

  private func head(_ pattern: Pattern) -> Head {
    switch pattern {
    case .wildcard: return .any
    case .bind(let name, _): return cases[name] != nil ? .constructor(name, []) : .any
    case .variant(let name, let subpatterns, _): return .constructor(name, subpatterns)
    case .tuple(let subpatterns, _): return .constructor("()", subpatterns)
    case .bool(let b): return .constructor(b ? "true" : "false", [])
    case .int, .string: return .literal
    }
  }

  /// Every constructor of the type `name` belongs to, with its arity. Nil when the type has
  /// too many values to list, like Int and String.
  private func signature(of name: String, arity: Int) -> [(String, Int)]? {
    if name == "()" { return [("()", arity)] }
    if name == "true" || name == "false" { return [("false", 0), ("true", 0)] }
    guard let enumName = cases[name]?.enumName, let all = enums[enumName] else { return nil }
    return all.map { ($0.name, $0.arity) }
  }

  /// Values no row of the pattern matrix matches, each written as one pattern per column.
  /// This is the usefulness check from Maranget's "Warnings for pattern matching": specialize
  /// the matrix by each constructor of the first column's type, and recurse on what's left.
  private func uncovered(_ rows: [[Pattern]], width: Int) -> [[String]] {
    if width == 0 { return rows.isEmpty ? [[]] : [] }
    var first: (name: String, arity: Int)?
    for row in rows {
      if case .constructor(let name, let subpatterns) = head(row[0]) {
        first = (name, subpatterns.count)
        break
      }
    }
    if let first, let constructors = signature(of: first.name, arity: first.arity) {
      var out: [[String]] = []
      for (name, arity) in constructors {
        let specialized = rows.compactMap { row -> [Pattern]? in
          switch head(row[0]) {
          case .constructor(let n, let subpatterns) where n == name:
            let columns = subpatterns.count == arity ? subpatterns : Array(repeating: .wildcard, count: arity)
            return columns + row.dropFirst()
          case .any:
            return Array(repeating: .wildcard, count: arity) + row.dropFirst()
          default:
            return nil
          }
        }
        for witness in uncovered(specialized, width: arity + width - 1) {
          let args = witness.prefix(arity).joined(separator: ", ")
          let shown = name == "()" ? "(\(args))" : arity == 0 ? name : "\(name)(\(args))"
          out.append([shown] + witness.dropFirst(arity))
          if out.count >= 8 { return out }
        }
      }
      return out
    }
    let defaults = rows.compactMap { row -> [Pattern]? in
      if case .any = head(row[0]) { return Array(row.dropFirst()) }
      return nil
    }
    return uncovered(defaults, width: width - 1).map { ["_"] + $0 }
  }

  private func missing(_ patterns: [Pattern]) -> [String] {
    uncovered(patterns.map { [$0] }, width: 1).map { $0[0] }
  }

  /// The first of the closest candidates. They need an order of their own, because a set's changes
  /// from run to run.
  private func suggestion(_ name: String, _ candidates: [String]) -> String {
    let best = candidates
      .map { ($0, editDistance(name, $0)) }
      .filter { $0.1 > 0 && $0.1 <= 2 }
      .min { $0.1 < $1.1 }
    return best.map { "; did you mean '\($0.0)'?" } ?? ""
  }
}

func editDistance(_ a: String, _ b: String) -> Int {
  let a = Array(a)
  let b = Array(b)
  var previous = Array(0...b.count)
  for (i, x) in a.enumerated() {
    var current = [i + 1]
    for (j, y) in b.enumerated() {
      current.append(min(previous[j] + (x == y ? 0 : 1), previous[j + 1] + 1, current[j] + 1))
    }
    previous = current
  }
  return previous[b.count]
}
