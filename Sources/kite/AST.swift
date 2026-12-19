indirect enum Expr {
  case int(Int)
  case string(String)
  case bool(Bool)
  case name(String, Loc)
  case list([Expr])
  case record(String, [(String, Expr)], Loc)
  case field(Expr, String, Loc)
  case call(Expr, [Arg], Loc)
  case binary(String, Expr, Expr, Loc)
  case not(Expr, Loc)
  case match(Expr, [Arm], Loc)
  case ifElse(Expr, Expr, Expr?, Loc)
  /// `if let pattern = subject { then } else { otherwise }`
  case ifLet(Pattern, Expr, Expr, Expr?, Loc)
  /// `xs[i]`, which fails when `i` is out of range.
  case index(Expr, Expr, Loc)
  case lambda([String], Expr, Loc)
  case block([Stmt])
  case tuple([Expr])
  /// `expr?`: unwraps ok or some, or returns the err or none from the enclosing function.
  case propagate(Expr, Loc)
}

struct Arg {
  let label: String?
  let value: Expr
}

struct Arm {
  let pattern: Pattern
  let body: Expr
}

indirect enum Pattern {
  case wildcard
  /// A bare name. It matches a payload-free case if one has that name, and binds otherwise.
  case bind(String, Loc)
  case variant(String, [Pattern], Loc)
  case int(Int)
  case string(String)
  case bool(Bool)
  case tuple([Pattern], Loc)
}

enum Stmt {
  case `let`(Pattern, Expr, Loc)
  case `var`(Pattern, Expr, Loc)
  /// `name = value`, or `name[i][j] = value` when the index list isn't empty.
  case assign(String, [Expr], Expr, Loc)
  case `for`(Pattern, Expr, [Stmt], Loc)
  /// Condition, cap, body. Running the body more than `cap` times is an error.
  case `while`(Expr, Expr, [Stmt], Loc)
  case `break`(Loc)
  case `continue`(Loc)
  case `return`(Expr, Loc)
  case expr(Expr)
  case expect(Expect)
}

struct Expect {
  let actual: Expr
  let expected: Expr?
  /// True when the expression is a comparison or a logical operation other than `==`.
  /// The test then needs it to be true, and nothing is ever written for it.
  let asserts: Bool
  /// The actual expression as written, for failure messages.
  let source: String
  /// Byte offset just past the actual expression, where a new snapshot is inserted.
  let insertAt: Int
  /// Bytes covering ` == expected`, replaced when re-recording.
  let replace: Range<Int>?
  let indent: String
  let loc: Loc
}

struct TypeDecl {
  let name: String
  let fields: [String]
  let fieldTypes: [TypeAnnotation]
  let generic: Bool
  let loc: Loc
}

struct EnumCase {
  let name: String
  let payloads: [TypeAnnotation]
  var arity: Int { payloads.count }
  let loc: Loc
}

struct EnumDecl {
  let name: String
  let cases: [EnumCase]
  let generic: Bool
  let loc: Loc
}

struct TypeAnnotation {
  let base: String
  let arguments: [TypeAnnotation]
  var spelling: String {
    if arguments.isEmpty { return base }
    return base + "<" + arguments.map(\.spelling).joined(separator: ", ") + ">"
  }
  let loc: Loc
}

struct FnDecl {
  let name: String
  let params: [String]
  let parameterTypes: [TypeAnnotation]
  let resultType: TypeAnnotation
  let body: [Stmt]
  let loc: Loc
}

struct TestDecl {
  let name: String
  let body: [Stmt]
  let loc: Loc
}

struct Program {
  var types: [TypeDecl] = []
  var enums: [EnumDecl] = []
  var fns: [FnDecl] = []
  var tests: [TestDecl] = []

  mutating func merge(_ other: Program) {
    types += other.types
    enums += other.enums
    fns += other.fns
    tests += other.tests
  }
}
