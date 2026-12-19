import Foundation

/// `kite emit-program`: prints a whole program, tests included, as one C file to compile with
/// `runtime/kite.c`. The code here only orders runtime calls and assigns slots. What an
/// operation does, and every message, belongs to the runtime.
///
/// This file will be ported to Kite and its output compared byte for byte, so it sticks to
/// string building over the AST in source order.
func compileProgram(_ path: String) -> Bool {
  do {
    let user = try Parser(readSource(path)).parseProgram()
    var program = try Parser(Array(Prelude.source.utf8)).parseProgram()
    program.merge(user)
    if let issue = Checker(program: program).check().first {
      throw KiteError(message: issue.message, loc: issue.loc)
    }
    print(try ProgramCompiler(program, user: user, path: path).emit(), terminator: "")
    return true
  } catch let error as KiteError {
    FileHandle.standardError.write(Data("\(path):\(error.loc): error: \(error.message)\n".utf8))
  } catch {
    FileHandle.standardError.write(Data("\(path): \(error)\n".utf8))
  }
  return false
}

/// A name a scope declares, and the slot that holds it.
private struct Variable {
  let name: String
  let slot: Int
  /// The slot holds a cell that lambdas share, not the value.
  let cell: Bool
  /// False for a cell whose declaration the block hasn't reached. Only lambdas can see those.
  var declared: Bool
}

/// One place a name may live, as seen from the function being written.
private struct Found {
  /// The slot as a C expression, `t[3]` or `c[0]`.
  let slot: String
  let cell: Bool
  let declared: Bool
}

/// The C function being written: a Kite function, a lambda or a test.
private final class Frame {
  let parent: Frame?
  /// Names that some lambda in this top-level declaration reads.
  let lambdaNames: Set<String>
  var scopes: [[Variable]] = []
  /// What a lambda copies from its parent when it's made, as C expressions there.
  var captures: [String] = []
  var code = ""
  var indent = "  "
  /// One more than the highest slot used so far.
  var high = 1

  init(parent: Frame?, lambdaNames: Set<String>) {
    self.parent = parent
    self.lambdaNames = lambdaNames
  }

  func line(_ text: String) { code += indent + text + "\n" }

  func capture(_ expression: String) -> String {
    if let i = captures.firstIndex(of: expression) { return "c[\(i)]" }
    captures.append(expression)
    return "c[\(captures.count - 1)]"
  }
}

private final class ProgramCompiler {
  private let program: Program
  private let user: Program
  private let path: String
  private let caseNames: Set<String>
  /// Cases without a payload, which are values rather than constructors.
  private let plainCases: Set<String>
  private let fnNames: Set<String>
  private var frame = Frame(parent: nil, lambdaNames: [])
  /// Labels of the loops around the current statement, innermost last.
  private var loops: [Int] = []
  private var loopCount = 0
  private var lambdaCount = 0
  private var strings: [String] = []
  /// Keyed by bytes, because Swift calls some Strings with different bytes equal.
  private var stringIndex: [[UInt8]: Int] = [:]
  private var names: [String] = []
  private var knownNames: Set<String> = []
  private var prototypes = ""
  private var functions = ""

  private static let builtins = [
    "min": "k_min", "max": "k_max", "abs": "k_abs", "range": "k_range", "dict": "k_dict", "set": "k_empty_set",
  ]
  private static let ops = [
    "==": "K_EQ", "!=": "K_NE", "<": "K_LT", ">": "K_GT", "<=": "K_LE", ">=": "K_GE",
    "+": "K_ADD", "-": "K_SUB", "*": "K_MUL", "/": "K_DIV", "%": "K_REM",
  ]

  init(_ program: Program, user: Program, path: String) {
    self.program = program
    self.user = user
    self.path = path
    caseNames = Set(program.enums.flatMap { $0.cases.map(\.name) })
    plainCases = Set(program.enums.flatMap { $0.cases.filter { $0.arity == 0 }.map(\.name) })
    fnNames = Set(program.fns.map(\.name))
  }

  func emit() throws -> String {
    var statics = ""
    for type in program.types {
      let fields = type.fields.map { name($0) + ", " }.joined()
      statics += "static KName *const fields_\(type.name)[] = {\(fields)NULL};\n"
      statics += "const KRecord kr_\(type.name) = {\"\(type.name)\", \(type.fields.count), fields_\(type.name)};\n"
    }
    // The runtime defines the prelude's cases.
    for decl in user.enums {
      for c in decl.cases { statics += "const KCase kc_\(c.name) = {\"\(c.name)\", \(c.arity)};\n" }
    }
    for fn in user.fns {
      let code = "kf_\(fn.name)"
      statics += "KFn \(code)_value = K_FUNCTION(\(code), \(fn.params.count));\n"
      try function(code, params: fn.params, body: .block(fn.body), frame: Frame(parent: nil, lambdaNames: lambdaNames(fn.body)))
    }
    var tests = ""
    for (i, test) in user.tests.enumerated() {
      try function("kt_\(i)", params: [], body: .block(test.body), frame: Frame(parent: nil, lambdaNames: lambdaNames(test.body)))
      tests += "  {\(string(test.name)), kt_\(i)},\n"
    }
    var out = "// Generated by kite emit-program. Compile it with runtime/kite.c.\n#include \"kite.h\"\n\n"
    out += "KStr k_path = K_STRING(\(literal(path)));\n"
    for name in names { out += "KName kn_\(name) = {\"\(name)\", 0};\n" }
    for (i, text) in strings.enumerated() { out += "KStr ks_\(i) = K_STRING(\(literal(text)));\n" }
    out += prototypes + statics + functions
    out += "\nconst KTest k_tests[] = {\n\(tests)  {NULL, NULL},\n};\n"
    out += "const int k_test_count = \(user.tests.count);\n"
    return out
  }

  // MARK: Names and constants

  private func unsupported(_ what: String, _ loc: Loc) -> KiteError {
    KiteError(message: "emit-program can't compile \(what) yet; run this file with kite test", loc: loc)
  }

  private func string(_ text: String) -> String {
    let bytes = Array(text.utf8)
    if let i = stringIndex[bytes] { return "&ks_\(i)" }
    stringIndex[bytes] = strings.count
    strings.append(text)
    return "&ks_\(strings.count - 1)"
  }

  private func name(_ text: String) -> String {
    if knownNames.insert(text).inserted { names.append(text) }
    return "&kn_\(text)"
  }

  /// A C string literal. `?` is escaped so that no trigraph can form, and other bytes as three
  /// octal digits, which a following digit can't extend.
  private func literal(_ text: String) -> String {
    var out = "\""
    for byte in text.utf8 {
      switch byte {
      case 34, 63, 92: out += "\\" + String(UnicodeScalar(byte))
      case 32...126: out += String(UnicodeScalar(byte))
      default: out += "\\" + String(byte / 64) + String(byte / 8 % 8) + String(byte % 8)
      }
    }
    return out + "\""
  }

  private func at(_ loc: Loc) -> String { "\(loc.line), \(loc.col)" }

  /// `t[d]`, recorded as used.
  private func slot(_ d: Int) -> String {
    if d >= frame.high { frame.high = d + 1 }
    return "t[\(d)]"
  }

  // MARK: Scopes

  /// The cells and variable that `name` can refer to in `frame`, innermost first. A lambda can
  /// run after a block it sits in has declared more names, so `late` adds cells that are still
  /// empty. The list ends with a declared variable, or runs out when the name is global.
  private func variables(_ name: String, in frame: Frame, late: Bool) -> [Found] {
    var found: [Found] = []
    for scope in frame.scopes.reversed() {
      for variable in scope where variable.name == name && (variable.declared || late) {
        found.append(Found(slot: "t[\(variable.slot)]", cell: variable.cell, declared: variable.declared))
        if variable.declared { return found }
      }
    }
    guard let parent = frame.parent else { return found }
    return found + variables(name, in: parent, late: true).map {
      Found(slot: frame.capture($0.slot), cell: $0.cell, declared: $0.declared)
    }
  }

  /// A C expression for the value of `name`. The caller has to copy it to keep it.
  private func value(_ name: String, _ loc: Loc) throws -> String {
    var out = ""
    var close = ""
    for variable in variables(name, in: frame, late: false) {
      if variable.declared {
        return out + (variable.cell ? "*k_cell(\(variable.slot))" : variable.slot) + close
      }
      out += "k_first(\(variable.slot), "
      close += ")"
    }
    return out + (try global(name, loc)) + close
  }

  private func global(_ name: String, _ loc: Loc) throws -> String {
    if plainCases.contains(name) { return "k_case(&kc_\(name))" }
    if caseNames.contains(name) { return "k_constructor(&kc_\(name))" }
    if fnNames.contains(name) { return "k_fn(&kf_\(name)_value)" }
    if let builtin = ProgramCompiler.builtins[name] { return "k_builtin(&\(builtin))" }
    // That leaves start and http, which need the app host.
    throw unsupported("'\(name)'", loc)
  }

  /// A pointer to the var `name`. The checker has made sure that it's a var of this function.
  private func pointer(_ name: String) -> String {
    let variable = variables(name, in: frame, late: false)[0]
    return variable.cell ? "k_cell(\(variable.slot))" : "&\(variable.slot)"
  }

  /// Opens the scope of a statement list. Every name it declares that a lambda reads gets its
  /// cell now. Returns the first free slot.
  private func openScope(_ declared: [String], _ d: Int) -> Int {
    var scope: [Variable] = []
    var top = d
    for name in declared where frame.lambdaNames.contains(name) && !scope.contains(where: { $0.name == name }) {
      frame.line("\(slot(top)) = k_new_cell();")
      scope.append(Variable(name: name, slot: top, cell: true, declared: false))
      top += 1
    }
    frame.scopes.append(scope)
    return top
  }

  /// Names the value in slot `source`. Returns false when the value moved to another slot.
  private func declare(_ name: String, _ source: Int) -> Bool {
    let scope = frame.scopes.count - 1
    if let i = frame.scopes[scope].firstIndex(where: { $0.name == name }) {
      let variable = frame.scopes[scope][i]
      let target = variable.cell ? "k_cell(t[\(variable.slot)])" : "&t[\(variable.slot)]"
      frame.line("k_set(\(target), k_move(&\(slot(source))));")
      frame.scopes[scope][i].declared = true
      return false
    }
    frame.scopes[scope].append(Variable(name: name, slot: source, cell: false, declared: true))
    return true
  }

  private func declaredNames(_ stmts: [Stmt]) -> [String] {
    stmts.flatMap { stmt -> [String] in
      switch stmt {
      case .let(let pattern, _, _), .var(let pattern, _, _): return boundNames(pattern)
      default: return []
      }
    }
  }

  private func boundNames(_ pattern: Pattern) -> [String] {
    switch pattern {
    case .bind(let name, _): return caseNames.contains(name) ? [] : [name]
    case .variant(_, let items, _), .tuple(let items, _): return items.flatMap { boundNames($0) }
    default: return []
    }
  }

  // MARK: Functions

  private func function(_ code: String, params: [String], body: Expr, frame new: Frame) throws {
    let outer = frame
    let outerLoops = loops
    frame = new
    loops = []
    prototypes += "V \(code)(V *a, V *c);\n"
    // Parameters never change, so they need no cells. The last of two with one name wins.
    var scope: [Variable] = []
    for (i, param) in params.enumerated() {
      scope.removeAll { $0.name == param }
      scope.append(Variable(name: param, slot: i, cell: false, declared: true))
      _ = slot(i)
    }
    frame.scopes.append(scope)
    try expr(body, params.count)
    functions += "\nV \(code)(V *a, V *c) {\n  (void)a, (void)c;\n"
    functions += "  V t[\(frame.high)] = {{0}}, r;\n"
    if !params.isEmpty { functions += "  k_take(t, a, \(params.count));\n" }
    functions += frame.code
    functions += "  r = k_move(&t[\(params.count)]);\nret: __attribute__((unused));\n"
    functions += "  k_clear(t, 0, \(frame.high));\n  return r;\n}\n"
    frame = outer
    loops = outerLoops
  }

  /// Runs `body` inside a loop and clears every slot from `d` up after each round. `break` and
  /// `continue` jump to labels, so they may skip the code that empties the slots above `d`.
  private func loop(_ header: String, _ d: Int, _ body: () throws -> Void) rethrows {
    let outerHigh = frame.high
    frame.high = d + 1
    loopCount += 1
    let id = loopCount
    loops.append(id)
    frame.line(header)
    frame.indent += "  "
    try body()
    frame.line("next_\(id): __attribute__((unused));")
    frame.line("k_clear(t, \(d), \(frame.high));")
    frame.indent.removeLast(2)
    frame.line("}")
    frame.line("done_\(id): __attribute__((unused));")
    frame.line("k_clear(t, \(d), \(frame.high));")
    loops.removeLast()
    frame.high = max(frame.high, outerHigh)
  }

  // MARK: Statements

  /// Runs a block and leaves its value in slot `d`.
  private func block(_ stmts: [Stmt], _ d: Int) throws {
    let first = openScope(declaredNames(stmts), d)
    let (top, hasValue) = try statements(stmts, first)
    frame.scopes.removeLast()
    if !hasValue { frame.line("\(slot(top)) = k_unit();") }
    if top > d { frame.line("k_leave(&t[\(d)], \(top - d));") }
  }

  /// Runs statements in the open scope. Returns the first slot above the scope's variables, and
  /// whether it holds the value of a last expression.
  private func statements(_ stmts: [Stmt], _ d: Int) throws -> (Int, Bool) {
    var top = d
    for (i, stmt) in stmts.enumerated() {
      switch stmt {
      case .let(let pattern, let expression, let loc):
        try expr(expression, top)
        top = try bind(pattern, "let", top, top + 1, loc)
      case .var(let pattern, let expression, let loc):
        try expr(expression, top)
        top = try bind(pattern, "var", top, top + 1, loc)
      case .assign(let name, let path, let expression, let loc):
        try assign(name, path, expression, top, loc)
      case .for(let pattern, let items, let body, let loc):
        try forLoop(pattern, items, body, top, loc)
      case .while(let condition, let cap, let body, let loc):
        try whileLoop(condition, cap, body, top, loc)
      case .break:
        frame.line("goto done_\(loops[loops.count - 1]);")
      case .continue:
        frame.line("goto next_\(loops[loops.count - 1]);")
      case .return(let expression, _):
        try expr(expression, top)
        frame.line("r = k_move(&t[\(top)]);")
        frame.line("goto ret;")
      case .expr(let expression):
        try expr(expression, top)
        if i == stmts.count - 1 { return (top, true) }
        frame.line("k_drop(&t[\(top)]);")
      case .expect(let expectation):
        try expect(expectation, top)
      }
    }
    return (top, false)
  }

  /// Matches the value in slot `d` and names its parts, using slots from `top` on. Returns the
  /// first free slot.
  private func bind(_ pattern: Pattern, _ what: String, _ d: Int, _ top: Int, _ loc: Loc) throws -> Int {
    let unused = top == d + 1 ? d : top
    if case .bind(let name, _) = pattern { return declare(name, d) ? top : unused }
    if case .wildcard = pattern {
      frame.line("k_drop(&t[\(d)]);")
      return unused
    }
    let tests = self.tests(pattern, "t[\(d)]")
    if !tests.isEmpty {
      frame.line("if (!(\(tests.joined(separator: " && ")))) k_no_match(t[\(d)], \"\(what)\", \(at(loc)));")
    }
    let next = bindParts(pattern, "t[\(d)]", top)
    frame.line("k_drop(&t[\(d)]);")
    return next
  }

  /// C conditions that hold when the value at `place` matches.
  private func tests(_ pattern: Pattern, _ place: String) -> [String] {
    switch pattern {
    case .wildcard:
      return []
    case .bind(let name, _):
      return caseNames.contains(name) ? ["k_is_case(\(place), &kc_\(name))"] : []
    case .variant(let name, let items, _):
      if items.isEmpty { return ["k_is_case(\(place), &kc_\(name))"] }
      var out = ["k_is_variant(\(place), &kc_\(name))"]
      for (i, item) in items.enumerated() { out += tests(item, "k_at(\(place), \(i))") }
      return out
    case .int(let n):
      return ["k_is_int(\(place), INT64_C(\(n)))"]
    case .bool(let b):
      return ["k_is_bool(\(place), \(b))"]
    case .string(let text):
      return ["k_is_string(\(place), \(string(text)))"]
    case .tuple(let items, _):
      var out = ["k_is_tuple(\(place), \(items.count))"]
      for (i, item) in items.enumerated() { out += tests(item, "k_at(\(place), \(i))") }
      return out
    }
  }

  /// Copies the named parts of a matched value into slots. Returns the first free slot.
  private func bindParts(_ pattern: Pattern, _ place: String, _ d: Int) -> Int {
    switch pattern {
    case .bind(let name, _):
      if caseNames.contains(name) { return d }
      frame.line("\(slot(d)) = k_dup(\(place));")
      return declare(name, d) ? d + 1 : d
    case .variant(_, let items, _), .tuple(let items, _):
      var top = d
      for (i, item) in items.enumerated() { top = bindParts(item, "k_at(\(place), \(i))", top) }
      return top
    default:
      return d
    }
  }

  private func assign(_ name: String, _ path: [Expr], _ expression: Expr, _ d: Int, _ loc: Loc) throws {
    if !path.isEmpty {
      for (i, index) in path.enumerated() { try expr(index, d + i) }
      try expr(expression, d + path.count)
      frame.line("k_set_index(\(pointer(name)), &t[\(d)], \(path.count), \(at(loc)));")
      return
    }
    if case .call(.field(.name(let receiver, _), let method, _), let args, let callLoc) = expression,
      receiver == name, ["append", "set", "drop_last", "remove", "add"].contains(method),
      !args.contains(where: { $0.label != nil })
    {
      _ = slot(d)
      for (i, arg) in args.enumerated() { try expr(arg.value, d + i) }
      frame.line("k_update(\(pointer(name)), \(self.name(method)), &t[\(d)], \(args.count), \(at(callLoc)));")
      return
    }
    try expr(expression, d)
    frame.line("k_set(\(pointer(name)), k_move(&t[\(d)]));")
  }

  private func forLoop(_ pattern: Pattern, _ items: Expr, _ body: [Stmt], _ d: Int, _ loc: Loc) throws {
    try expr(items, d)
    frame.line("k_for(t[\(d)], \(at(loc)));")
    let id = loopCount + 1
    try loop("for (int64_t n_\(id) = 0; k_next(t[\(d)], n_\(id), &t[\(d + 1)]); n_\(id)++) {", d + 1) {
      // The pattern's names and the body's share one scope.
      let first = openScope(boundNames(pattern) + declaredNames(body), d + 2)
      let top = try bind(pattern, "for", d + 1, first, loc)
      _ = try statements(body, top)
      frame.scopes.removeLast()
    }
    frame.line("k_drop(&t[\(d)]);")
  }

  private func whileLoop(_ condition: Expr, _ cap: Expr, _ body: [Stmt], _ d: Int, _ loc: Loc) throws {
    try expr(cap, d)
    let id = loopCount + 1
    frame.line("const int64_t cap_\(id) = k_cap(&t[\(d)], \(at(loc)));")
    try loop("for (int64_t n_\(id) = 0;; n_\(id)++) {", d) {
      // A break in the condition belongs to the loop around this one.
      let own = loops.removeLast()
      try expr(condition, d)
      loops.append(own)
      frame.line("if (!k_while(t[\(d)], n_\(id), cap_\(id), \(at(loc)))) break;")
      let first = openScope(declaredNames(body), d)
      _ = try statements(body, first)
      frame.scopes.removeLast()
    }
  }

  private func expect(_ x: Expect, _ d: Int) throws {
    let source = string(x.source)
    if x.asserts {
      if case .binary(let op, let lhs, let rhs, let loc) = x.actual, op != "&&", op != "||" {
        try expr(lhs, d)
        try expr(rhs, d + 1)
        frame.line("k_expect_op(&t[\(d)], \(ProgramCompiler.ops[op]!), \(at(loc)), \(source), \(at(x.loc)));")
      } else {
        try expr(x.actual, d)
        frame.line("k_expect_true(&t[\(d)], \(source), \(at(x.loc)));")
      }
      return
    }
    try expr(x.actual, d)
    if let expected = x.expected {
      try expr(expected, d + 1)
      frame.line("k_expect_equal(&t[\(d)], \(source), \(at(x.loc)));")
    } else {
      frame.line("k_expect_value(&t[\(d)], \(source), \(at(x.loc)));")
    }
  }

  // MARK: Expressions

  /// Writes code that leaves the value of `expression` in slot `d`. Slot `d` and the ones above
  /// it are free.
  private func expr(_ expression: Expr, _ d: Int) throws {
    let target = slot(d)
    switch expression {
    case .int(let n):
      frame.line("\(target) = k_int(INT64_C(\(n)));")
    case .string(let text):
      frame.line("\(target) = k_dup(k_str(\(string(text))));")
    case .bool(let b):
      frame.line("\(target) = k_bool(\(b));")
    case .name(let name, let loc):
      frame.line("\(target) = k_dup(\(try value(name, loc)));")
    case .field(let object, let field, let loc):
      if field == "then" { throw unsupported("'.then'", loc) }
      try expr(object, d)
      frame.line("k_field(&\(target), \(name(field)), \(at(loc)));")
    case .call(let callee, let args, let loc):
      try call(callee, args, d, loc)
    case .binary(let op, let lhs, let rhs, let loc):
      try expr(lhs, d)
      if op == "&&" || op == "||" {
        let not = op == "||" ? "!" : ""
        frame.line("if (\(not)k_operand(\(target), \"\(op)\", \(at(loc)))) {")
        try indented {
          try expr(rhs, d)
          frame.line("k_operand(\(target), \"\(op)\", \(at(loc)));")
        }
        frame.line("}")
      } else {
        try expr(rhs, d + 1)
        frame.line("k_binary(&\(target), \(ProgramCompiler.ops[op]!), \(at(loc)));")
      }
    case .not(let operand, let loc):
      try expr(operand, d)
      frame.line("k_not(&\(target), \(at(loc)));")
    case .ifElse(let condition, let then, let otherwise, let loc):
      try expr(condition, d)
      frame.line("if (k_if(\(target), \(at(loc)))) {")
      try indented { try expr(then, d) }
      frame.line("} else {")
      try indented {
        if let otherwise { try expr(otherwise, d) } else { frame.line("\(target) = k_unit();") }
      }
      frame.line("}")
    case .block(let stmts):
      try block(stmts, d)
    case .list(let items):
      for (i, item) in items.enumerated() { try expr(item, d + i) }
      frame.line("k_list(&\(target), \(items.count));")
    case .tuple(let items):
      for (i, item) in items.enumerated() { try expr(item, d + i) }
      frame.line("k_tuple(&\(target), \(items.count));")
    case .index(let base, let index, let loc):
      try expr(base, d)
      try expr(index, d + 1)
      frame.line("k_index(&\(target), \(at(loc)));")
    case .lambda(let params, let body, _):
      lambdaCount += 1
      let code = "kl_\(lambdaCount)"
      let inner = Frame(parent: frame, lambdaNames: frame.lambdaNames)
      try function(code, params: params, body: body, frame: inner)
      for (i, capture) in inner.captures.enumerated() { frame.line("\(slot(d + i)) = k_dup(\(capture));") }
      frame.line("k_closure(&\(target), \(code), \(params.count), \(inner.captures.count));")
    case .record(let type, let given, _):
      let declared = program.types.first { $0.name == type }!.fields
      for (i, field) in declared.enumerated() { try expr(given.first { $0.0 == field }!.1, d + i) }
      frame.line("k_record(&\(target), &kr_\(type));")
    case .match(let subject, let arms, let loc):
      try expr(subject, d)
      for (i, arm) in arms.enumerated() {
        let tests = self.tests(arm.pattern, target)
        frame.line((i == 0 ? "" : "} else ") + "if (\(tests.isEmpty ? "true" : tests.joined(separator: " && "))) {")
        try indented { try matched(arm.pattern, arm.body, d) }
      }
      frame.line("} else {")
      indented { frame.line("k_no_arm(\(target), \(at(loc)));") }
      frame.line("}")
    case .ifLet(let pattern, let subject, let then, let otherwise, _):
      try expr(subject, d)
      frame.line("if (\(tests(pattern, target).joined(separator: " && "))) {")
      try indented { try matched(pattern, then, d) }
      frame.line("} else {")
      try indented {
        frame.line("k_drop(&\(target));")
        if let otherwise { try expr(otherwise, d) }
      }
      frame.line("}")
    case .propagate(let inner, let loc):
      try expr(inner, d)
      frame.line("if (k_try(&\(target), \(at(loc)))) {")
      indented {
        frame.line("r = k_move(&\(target));")
        frame.line("goto ret;")
      }
      frame.line("}")
    }
  }

  /// Runs `body` with the names of `pattern` bound to parts of the value in slot `d`, and
  /// replaces that value with the result.
  private func matched(_ pattern: Pattern, _ body: Expr, _ d: Int) throws {
    frame.scopes.append([])
    let top = bindParts(pattern, "t[\(d)]", d + 1)
    try expr(body, top)
    frame.scopes.removeLast()
    frame.line("k_leave(&t[\(d)], \(top - d));")
  }

  private func indented(_ body: () throws -> Void) rethrows {
    frame.indent += "  "
    try body()
    frame.indent.removeLast(2)
  }

  /// The callee goes in slot `d`, the next slot is for the runtime, and the arguments follow.
  private func call(_ callee: Expr, _ args: [Arg], _ d: Int, _ loc: Loc) throws {
    _ = slot(d + 1)
    if case .field(let object, let field, let fieldLoc) = callee {
      if field == "then" { throw unsupported("'.then'", fieldLoc) }
      try expr(object, d)
      frame.line("k_member(&t[\(d)], \(name(field)), \(at(fieldLoc)));")
    } else {
      try expr(callee, d)
    }
    for (i, arg) in args.enumerated() { try expr(arg.value, d + 2 + i) }
    if args.contains(where: { $0.label != nil }) {
      let labels = args.map { $0.label.map { name($0) } ?? "NULL" }.joined(separator: ", ")
      frame.line("k_call_labeled(&t[\(d)], \(args.count), (KName *const[]){\(labels)}, \(at(loc)));")
    } else {
      frame.line("k_call(&t[\(d)], \(args.count), \(at(loc)));")
    }
  }

  // MARK: Names that lambdas read

  private func lambdaNames(_ stmts: [Stmt]) -> Set<String> {
    var found: Set<String> = []
    for stmt in stmts { collect(stmt, inLambda: false, &found) }
    return found
  }

  private func collect(_ stmt: Stmt, inLambda: Bool, _ found: inout Set<String>) {
    switch stmt {
    case .let(_, let expression, _), .var(_, let expression, _), .return(let expression, _), .expr(let expression):
      collect(expression, inLambda, &found)
    case .assign(_, let path, let expression, _):
      for index in path { collect(index, inLambda, &found) }
      collect(expression, inLambda, &found)
    case .for(_, let items, let body, _):
      collect(items, inLambda, &found)
      for inner in body { collect(inner, inLambda: inLambda, &found) }
    case .while(let condition, let cap, let body, _):
      collect(condition, inLambda, &found)
      collect(cap, inLambda, &found)
      for inner in body { collect(inner, inLambda: inLambda, &found) }
    case .break, .continue:
      break
    case .expect(let x):
      collect(x.actual, inLambda, &found)
      if let expected = x.expected { collect(expected, inLambda, &found) }
    }
  }

  private func collect(_ expression: Expr, _ inLambda: Bool, _ found: inout Set<String>) {
    switch expression {
    case .int, .string, .bool:
      break
    case .name(let name, _):
      if inLambda { found.insert(name) }
    case .list(let items), .tuple(let items):
      for item in items { collect(item, inLambda, &found) }
    case .record(_, let fields, _):
      for field in fields { collect(field.1, inLambda, &found) }
    case .field(let inner, _, _), .not(let inner, _), .propagate(let inner, _):
      collect(inner, inLambda, &found)
    case .call(let callee, let args, _):
      collect(callee, inLambda, &found)
      for arg in args { collect(arg.value, inLambda, &found) }
    case .binary(_, let lhs, let rhs, _), .index(let lhs, let rhs, _):
      collect(lhs, inLambda, &found)
      collect(rhs, inLambda, &found)
    case .match(let subject, let arms, _):
      collect(subject, inLambda, &found)
      for arm in arms { collect(arm.body, inLambda, &found) }
    case .ifElse(let condition, let then, let otherwise, _):
      collect(condition, inLambda, &found)
      collect(then, inLambda, &found)
      if let otherwise { collect(otherwise, inLambda, &found) }
    case .ifLet(_, let subject, let then, let otherwise, _):
      collect(subject, inLambda, &found)
      collect(then, inLambda, &found)
      if let otherwise { collect(otherwise, inLambda, &found) }
    case .lambda(_, let body, _):
      collect(body, true, &found)
    case .block(let stmts):
      for stmt in stmts { collect(stmt, inLambda: inLambda, &found) }
    }
  }
}
