private let keywords: Set<String> = [
  "type", "enum", "fn", "test", "let", "var", "match", "if", "else", "true", "false", "expect",
  "for", "in", "while", "break", "continue", "return",
]

/// Recursive descent. Statements need no separators: an expression ends where the next token
/// can't continue it, and a `(` only continues a call when it sits on the same line.
final class Parser {
  private let src: [UInt8]
  private let tokens: [Token]
  private var pos = 0

  private static let levels: [[String]] = [
    ["||"], ["&&"], ["==", "!="], ["<", ">", "<=", ">="], ["+", "-"], ["*", "/", "%"],
  ]

  init(_ src: [UInt8]) throws {
    self.src = src
    tokens = try lex(src)
  }

  // MARK: Tokens

  private var peek: Token { tokens[pos] }
  private func peek(_ ahead: Int) -> Token { tokens[min(pos + ahead, tokens.count - 1)] }
  private var previous: Token { tokens[max(pos - 1, 0)] }

  @discardableResult private func advance() -> Token {
    let token = tokens[pos]
    if pos < tokens.count - 1 { pos += 1 }
    return token
  }

  private func at(_ text: String) -> Bool {
    peek.kind != .string && peek.kind != .eof && peek.text == text
  }

  private func eat(_ text: String) -> Bool {
    guard at(text) else { return false }
    advance()
    return true
  }

  @discardableResult private func expect(_ text: String) throws -> Token {
    guard at(text) else { throw error("expected '\(text)' but found \(describe(peek))") }
    return advance()
  }

  private func describe(_ token: Token) -> String {
    switch token.kind {
    case .eof: return "end of file"
    case .string: return "\"\(token.text)\""
    default: return "'\(token.text)'"
    }
  }

  private func error(_ message: String) -> KiteError {
    KiteError(message: message, loc: peek.loc)
  }

  private func ident() throws -> String {
    guard peek.kind == .ident, !keywords.contains(peek.text) else {
      throw error("expected a name but found \(describe(peek))")
    }
    return advance().text
  }

  private func typeName() throws -> String {
    guard peek.kind == .typeName else {
      throw error("expected a type name but found \(describe(peek))")
    }
    return advance().text
  }

  private func integer(_ token: Token) throws -> Int {
    guard let n = Int(token.text) else {
      throw KiteError(message: "integer literal \(token.text) is too large", loc: token.loc)
    }
    return n
  }

  // MARK: Declarations

  func parseProgram() throws -> Program {
    var program = Program()
    while peek.kind != .eof {
      if at("type") {
        program.types.append(try parseTypeDecl())
      } else if at("enum") {
        program.enums.append(try parseEnumDecl())
      } else if at("fn") {
        program.fns.append(try parseFn())
      } else if at("test") {
        program.tests.append(try parseTest())
      } else {
        throw error("expected 'type', 'enum', 'fn' or 'test' but found \(describe(peek))")
      }
    }
    return program
  }

  private func annotation() throws -> TypeAnnotation {
    let start = peek
    var arguments: [TypeAnnotation] = []
    if eat("(") {
      repeat { _ = try annotation() } while eat(",")
      try expect(")")
      let tuple = String(decoding: src[start.start..<previous.end], as: UTF8.self)
      return TypeAnnotation(base: tuple, arguments: [], loc: start.loc)
    }
    let name = try typeName()
    if eat("<") {
      repeat { arguments.append(try annotation()) } while eat(",")
      try expect(">")
    }
    return TypeAnnotation(base: name, arguments: arguments, loc: start.loc)
  }

  private func skipGenerics() throws {
    if eat("<") {
      repeat { _ = try typeName() } while eat(",")
      try expect(">")
    }
  }

  private func parseTypeDecl() throws -> TypeDecl {
    let loc = advance().loc
    let name = try typeName()
    let generic = at("<")
    try skipGenerics()
    try expect("{")
    var fields: [String] = []
    var types: [TypeAnnotation] = []
    while !at("}") {
      fields.append(try ident())
      try expect(":")
      types.append(try annotation())
      _ = eat(",")
    }
    try expect("}")
    return TypeDecl(name: name, fields: fields, fieldTypes: types, generic: generic, loc: loc)
  }

  private func parseEnumDecl() throws -> EnumDecl {
    let loc = advance().loc
    let name = try typeName()
    let generic = at("<")
    try skipGenerics()
    try expect("{")
    var cases: [EnumCase] = []
    while !at("}") {
      let caseLoc = peek.loc
      let caseName = try ident()
      var payloads: [TypeAnnotation] = []
      if eat("(") {
        while !at(")") {
          if peek.kind == .ident && peek(1).text == ":" {
            advance()
            advance()
          }
          payloads.append(try annotation())
          if !eat(",") { break }
        }
        try expect(")")
      }
      cases.append(EnumCase(name: caseName, payloads: payloads, loc: caseLoc))
      _ = eat(",")
    }
    try expect("}")
    return EnumDecl(name: name, cases: cases, generic: generic, loc: loc)
  }

  private func parseFn() throws -> FnDecl {
    let loc = advance().loc
    let name = try ident()
    try expect("(")
    var params: [String] = []
    var types: [TypeAnnotation] = []
    while !at(")") {
      params.append(try ident())
      try expect(":")
      types.append(try annotation())
      if !eat(",") { break }
    }
    try expect(")")
    try expect("->")
    return FnDecl(name: name, params: params, parameterTypes: types, resultType: try annotation(),
                  body: try parseBlock(), loc: loc)
  }

  private func parseTest() throws -> TestDecl {
    let loc = advance().loc
    guard peek.kind == .string else { throw error("expected the test's name as a string") }
    let name = advance().text
    return TestDecl(name: name, body: try parseBlock(), loc: loc)
  }

  // MARK: Statements

  private func parseBlock() throws -> [Stmt] {
    try expect("{")
    var stmts: [Stmt] = []
    while !at("}") {
      if peek.kind == .eof { throw error("expected '}' but found end of file") }
      stmts.append(try parseStmt())
    }
    advance()
    return stmts
  }

  private func parseStmt() throws -> Stmt {
    let loc = peek.loc
    if eat("let") {
      let pattern = try parsePattern()
      try expect("=")
      return .let(pattern, try parseExpr(), loc)
    }
    if eat("var") {
      let pattern = try parsePattern()
      try expect("=")
      return .var(pattern, try parseExpr(), loc)
    }
    if eat("for") {
      let pattern = try parsePattern()
      try expect("in")
      let items = try parseExpr()
      return .for(pattern, items, try parseBlock(), loc)
    }
    if eat("while") {
      let condition = try parseExpr()
      guard eat(","), eat("max") else {
        throw error("a while loop needs a cap on its iterations: while condition, max 1000 { ... }")
      }
      let cap = try parseExpr()
      return .while(condition, cap, try parseBlock(), loc)
    }
    if eat("break") { return .break(loc) }
    if eat("continue") { return .continue(loc) }
    if eat("return") { return .return(try parseExpr(), loc) }
    if at("expect") { return .expect(try parseExpect()) }
    let start = peek.start
    let expr = try parseExpr()
    let target = String(decoding: src[start..<previous.end], as: UTF8.self)
    if at("+=") || at("-=") || at("*=") {
      let op = peek
      throw KiteError(
        message: "kite has no '\(op.text)'; write \(target) = \(target) \(op.text.dropLast()) value", loc: op.loc)
    }
    guard at("=") else { return .expr(expr) }
    let assignLoc = advance().loc
    var path: [Expr] = []
    var base = expr
    while case .index(let inner, let i, _) = base {
      path.insert(i, at: 0)
      base = inner
    }
    switch base {
    case .name(let name, _):
      return .assign(name, path, try parseExpr(), loc)
    case .field(let record, let field, _):
      var name = "x"
      if case .name(let n, _) = record { name = n }
      throw KiteError(
        message: "fields can't be assigned; build a new record with \(name) = \(name).with(\(field): value)",
        loc: assignLoc)
    default:
      throw KiteError(message: "only a var, or an index of one like xs[i], can be assigned", loc: assignLoc)
    }
  }

  /// `expect a == b` compares two values. `expect a < b`, `expect a && b`, `expect a != b` and
  /// `expect !a` assert a Bool. Anything else is a snapshot of one value.
  private func parseExpect() throws -> Expect {
    let keyword = advance()
    let first = pos
    let actualStart = peek.start
    let whole = try parseBinary(level: 0)
    let wholeEnd = previous.end
    var actual = whole
    var expected: Expr?
    var asserts = false
    var actualEnd = wholeEnd
    var replace: Range<Int>?
    switch whole {
    case .binary("==", let lhs, let rhs, let loc):
      // The split is this comparison's own `==`. The right side can hold others.
      var depth = 0
      var split: Int?
      for k in first..<pos where tokens[k].kind == .symbol {
        switch tokens[k].text {
        case "(", "[", "{": depth += 1
        case ")", "]", "}": depth -= 1
        case "==" where depth == 0 && tokens[k].loc.line == loc.line && tokens[k].loc.col == loc.col: split = k
        default: break
        }
      }
      // `expect (a == b)` has no split to record at, so it asserts like any other Bool.
      guard let split else {
        asserts = true
        break
      }
      actual = lhs
      expected = rhs
      actualEnd = tokens[split - 1].end
      replace = actualEnd..<wholeEnd
    case .binary(let op, _, _, _) where ["||", "&&", "!=", "<", ">", "<=", ">="].contains(op):
      asserts = true
    case .not:
      asserts = true
    default:
      break
    }
    var lineStart = keyword.start
    while lineStart > 0 && src[lineStart - 1] != 10 { lineStart -= 1 }
    var indentEnd = lineStart
    while indentEnd < src.count && (src[indentEnd] == 32 || src[indentEnd] == 9) { indentEnd += 1 }
    return Expect(
      actual: actual,
      expected: expected,
      asserts: asserts,
      source: String(decoding: src[actualStart..<actualEnd], as: UTF8.self),
      insertAt: actualEnd,
      replace: replace,
      indent: String(decoding: src[lineStart..<indentEnd], as: UTF8.self),
      loc: keyword.loc
    )
  }

  // MARK: Expressions

  func parseExpr() throws -> Expr { try parseBinary(level: 0) }

  private func parseBinary(level: Int) throws -> Expr {
    if level == Parser.levels.count { return try parseUnary() }
    var lhs = try parseBinary(level: level + 1)
    while peek.kind == .symbol, Parser.levels[level].contains(peek.text) {
      let op = advance()
      let rhs = try parseBinary(level: level + 1)
      lhs = .binary(op.text, lhs, rhs, op.loc)
    }
    return lhs
  }

  private func parseUnary() throws -> Expr {
    if at("!") {
      let loc = advance().loc
      return .not(try parseUnary(), loc)
    }
    if at("-") {
      let loc = advance().loc
      return .binary("-", .int(0), try parseUnary(), loc)
    }
    return try parsePostfix()
  }

  /// `(a, b) -> body`: a parenthesized list of names followed by an arrow.
  private func atLambdaParams() -> Bool {
    guard at("(") else { return false }
    var k = 1
    while true {
      guard peek(k).kind == .ident else { return false }
      let separator = peek(k + 1)
      guard separator.kind == .symbol else { return false }
      if separator.text == ")" { return peek(k + 2).kind == .symbol && peek(k + 2).text == "->" }
      guard separator.text == "," else { return false }
      k += 2
    }
  }

  private func parsePostfix() throws -> Expr {
    var expr = try parsePrimary()
    while true {
      if at(".") {
        let loc = advance().loc
        guard peek.kind == .ident || peek.kind == .int else {
          throw error("expected a field or method name after '.'")
        }
        expr = .field(expr, advance().text, loc)
      } else if at("?") {
        expr = .propagate(expr, advance().loc)
      } else if at("[") && peek.loc.line == previous.loc.line {
        let loc = advance().loc
        let index = try parseExpr()
        try expect("]")
        expr = .index(expr, index, loc)
      } else if at("(") && peek.loc.line == previous.loc.line {
        let loc = peek.loc
        expr = .call(expr, try parseArgs(), loc)
      } else {
        return expr
      }
    }
  }

  private func parseArgs() throws -> [Arg] {
    try expect("(")
    var args: [Arg] = []
    while !at(")") {
      var label: String?
      if peek.kind == .ident && peek(1).kind == .symbol && peek(1).text == ":" {
        label = advance().text
        advance()
      }
      args.append(Arg(label: label, value: try parseExpr()))
      if !eat(",") { break }
    }
    try expect(")")
    return args
  }

  private func parsePrimary() throws -> Expr {
    let token = peek
    switch token.kind {
    case .int:
      advance()
      return .int(try integer(token))
    case .string:
      advance()
      return .string(token.text)
    case .typeName:
      advance()
      guard at("{") else {
        throw KiteError(
          message: "'\(token.text)' is a type; build a value with \(token.text) { field: value }",
          loc: token.loc)
      }
      return try parseRecord(token.text, token.loc)
    case .ident:
      switch token.text {
      case "true":
        advance()
        return .bool(true)
      case "false":
        advance()
        return .bool(false)
      case "match":
        return try parseMatch()
      case "if":
        return try parseIf()
      default:
        let name = try ident()
        if eat("->") { return .lambda([name], try parseExpr(), token.loc) }
        return .name(name, token.loc)
      }
    case .symbol:
      if atLambdaParams() {
        advance()
        var params: [String] = []
        repeat { params.append(try ident()) } while eat(",")
        try expect(")")
        try expect("->")
        return .lambda(params, try parseExpr(), token.loc)
      }
      if eat("(") {
        let first = try parseExpr()
        guard eat(",") else {
          try expect(")")
          return first
        }
        var items = [first]
        repeat { items.append(try parseExpr()) } while eat(",")
        try expect(")")
        return .tuple(items)
      }
      if eat("[") {
        var items: [Expr] = []
        while !at("]") {
          items.append(try parseExpr())
          if !eat(",") { break }
        }
        try expect("]")
        return .list(items)
      }
      if at("{") { return .block(try parseBlock()) }
      throw error("expected an expression but found \(describe(token))")
    case .eof:
      throw error("expected an expression but found end of file")
    }
  }

  private func parseRecord(_ type: String, _ loc: Loc) throws -> Expr {
    try expect("{")
    var fields: [(String, Expr)] = []
    while !at("}") {
      let name = try ident()
      try expect(":")
      fields.append((name, try parseExpr()))
      _ = eat(",")
    }
    try expect("}")
    return .record(type, fields, loc)
  }

  private func parseMatch() throws -> Expr {
    let loc = advance().loc
    let subject = try parseExpr()
    try expect("{")
    var arms: [Arm] = []
    while !at("}") {
      let pattern = try parsePattern()
      try expect("->")
      arms.append(Arm(pattern: pattern, body: try parseExpr()))
      _ = eat(",")
    }
    try expect("}")
    return .match(subject, arms, loc)
  }

  private func parseIf() throws -> Expr {
    let loc = advance().loc
    var binding: Pattern?
    if eat("let") {
      binding = try parsePattern()
      try expect("=")
    }
    let condition = try parseExpr()
    let then = Expr.block(try parseBlock())
    var otherwise: Expr?
    if eat("else") {
      if at("if") {
        otherwise = try parseIf()
      } else {
        otherwise = .block(try parseBlock())
      }
    }
    if let binding { return .ifLet(binding, condition, then, otherwise, loc) }
    return .ifElse(condition, then, otherwise, loc)
  }

  private func parsePattern() throws -> Pattern {
    let token = peek
    switch token.kind {
    case .int:
      advance()
      return .int(try integer(token))
    case .string:
      advance()
      return .string(token.text)
    case .ident where token.text == "true":
      advance()
      return .bool(true)
    case .ident where token.text == "false":
      advance()
      return .bool(false)
    case .ident where token.text == "_":
      advance()
      return .wildcard
    case .symbol where token.text == "-" && peek(1).kind == .int:
      advance()
      return .int(-(try integer(advance())))
    case .symbol where token.text == "(":
      advance()
      var items: [Pattern] = []
      repeat { items.append(try parsePattern()) } while eat(",")
      try expect(")")
      return items.count == 1 ? items[0] : .tuple(items, token.loc)
    case .ident:
      let name = try ident()
      guard eat("(") else { return .bind(name, token.loc) }
      var subpatterns: [Pattern] = []
      while !at(")") {
        subpatterns.append(try parsePattern())
        if !eat(",") { break }
      }
      try expect(")")
      return .variant(name, subpatterns, token.loc)
    default:
      throw error("expected a pattern but found \(describe(token))")
    }
  }
}
