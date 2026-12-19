typealias Builtin = (_ args: [Value], _ named: [String: Value], _ loc: Loc) throws -> Value

indirect enum Value {
  case unit
  case int(Int)
  case string(String)
  case bool(Bool)
  case list([Value])
  case tuple([Value])
  /// Fields are kept in declaration order, so equality and printing don't depend on how a literal was written.
  case record(String, [(String, Value)])
  case variant(String, [Value])
  case constructor(String, Int)
  case closure(Closure)
  case builtin(String, Builtin)
  case method(Value, String)
  case effect(Effect)
  /// A state plus the effects the host should run, built by `state.then(effect)`.
  case next(Value, [Effect])
  case app(App)
  case module(String)
  case dict(Dict)
  /// A set is a Dict whose values are all unit.
  case set(Dict)
}

/// An immutable map that keeps insertion order. Keys are hashed by their printed form.
struct Dict {
  private(set) var order: [String] = []
  private(set) var entries: [String: (key: Value, value: Value)] = [:]

  var keys: [Value] { order.map { entries[$0]!.key } }
  var values: [Value] { order.map { entries[$0]!.value } }

  func get(_ key: Value) -> Value? { entries[render(key)]?.value }

  mutating func set(_ key: Value, _ value: Value) {
    let hash = render(key)
    if entries[hash] == nil { order.append(hash) }
    entries[hash] = (key, value)
  }

  mutating func remove(_ key: Value) {
    let hash = render(key)
    if entries.removeValue(forKey: hash) != nil { order.removeAll { $0 == hash } }
  }
}

struct Effect {
  let kind: String
  let args: [Value]
  /// The case that wraps the host's response into an action.
  let on: Value?
}

final class Closure {
  let params: [String]
  let body: Expr
  private let strongEnv: Env?
  private weak var weakEnv: Env?

  init(params: [String], body: Expr, env: Env) {
    self.params = params
    self.body = body
    strongEnv = env
  }

  private init(params: [String], body: Expr, weakEnv: Env) {
    self.params = params
    self.body = body
    strongEnv = nil
    self.weakEnv = weakEnv
  }

  /// The scope the lambda was made in. Nil only if a weak copy outlived it, which `Env`
  /// prevents by handing out strong copies on lookup.
  var env: Env? { strongEnv ?? weakEnv }
  var isWeak: Bool { strongEnv == nil }

  /// A copy that doesn't keep its scope alive, for storing in that same scope. Without it,
  /// `let f = x -> x + n` makes a scope and a closure that hold each other forever.
  func weakened() -> Closure {
    guard let env else { return self }
    return Closure(params: params, body: body, weakEnv: env)
  }
}

/// A running core inside a test: its current state and the effects it is waiting on.
final class App {
  var state: Value
  var pending: [Effect] = []
  /// How many of `pending`, from the front, a test has already checked with expect_effect.
  var asserted = 0
  /// Updates that failed and were rolled back, oldest first, until a test checks them.
  var failures: [KiteError] = []

  init(state: Value) {
    self.state = state
  }
}

// MARK: Equality

func equal(_ a: Value, _ b: Value) -> Bool {
  switch (a, b) {
  case (.unit, .unit): return true
  case (.int(let x), .int(let y)): return x == y
  case (.string(let x), .string(let y)): return x == y
  case (.bool(let x), .bool(let y)): return x == y
  case (.list(let x), .list(let y)), (.tuple(let x), .tuple(let y)):
    return x.count == y.count && zip(x, y).allSatisfy { equal($0, $1) }
  case (.record(let t, let x), .record(let u, let y)):
    return t == u && x.count == y.count && zip(x, y).allSatisfy { $0.0 == $1.0 && equal($0.1, $1.1) }
  case (.variant(let n, let x), .variant(let m, let y)):
    return n == m && x.count == y.count && zip(x, y).allSatisfy { equal($0, $1) }
  case (.constructor(let n, _), .constructor(let m, _)): return n == m
  case (.effect(let x), .effect(let y)): return matches(x, y)
  case (.next(let s, let x), .next(let t, let y)):
    return equal(s, t) && x.count == y.count && zip(x, y).allSatisfy { matches($0, $1) }
  case (.app(let x), .app(let y)): return x === y
  case (.module(let x), .module(let y)): return x == y
  case (.dict(let x), .dict(let y)), (.set(let x), .set(let y)):
    return x.entries.count == y.entries.count
      && x.entries.allSatisfy { hash, entry in y.entries[hash].map { equal(entry.value, $0.value) } ?? false }
  default: return false
  }
}

/// Natural order for sorting: Ints, Strings and Bools, and Lists and tuples of those compared element by element.
func compare(_ a: Value, _ b: Value) -> Int? {
  switch (a, b) {
  case (.int(let x), .int(let y)): return x < y ? -1 : x > y ? 1 : 0
  case (.string(let x), .string(let y)): return x < y ? -1 : x > y ? 1 : 0
  case (.bool(let x), .bool(let y)): return x == y ? 0 : x ? 1 : -1
  case (.list(let x), .list(let y)), (.tuple(let x), .tuple(let y)):
    for (p, q) in zip(x, y) {
      guard let c = compare(p, q) else { return nil }
      if c != 0 { return c }
    }
    return x.count < y.count ? -1 : x.count > y.count ? 1 : 0
  default: return nil
  }
}

/// Effects compare by kind and arguments. A missing `on:` on either side matches any callback,
/// so a test can write `http.get("/todos")` without naming the action that receives the response.
func matches(_ a: Effect, _ b: Effect) -> Bool {
  guard a.kind == b.kind, a.args.count == b.args.count,
    zip(a.args, b.args).allSatisfy({ equal($0, $1) })
  else { return false }
  if let x = a.on, let y = b.on { return equal(x, y) }
  return true
}

// MARK: Printing

/// Prints a value as kite source, so a snapshot can be pasted back into a test unchanged.
func render(_ value: Value) -> String {
  switch value {
  case .unit: return "()"
  case .int(let n): return String(n)
  case .string(let s): return quote(s)
  case .bool(let b): return String(b)
  case .list(let items): return "[" + items.map(render).joined(separator: ", ") + "]"
  case .tuple(let items): return "(" + items.map(render).joined(separator: ", ") + ")"
  case .record(let type, let fields):
    if fields.isEmpty { return "\(type) {}" }
    return "\(type) { " + fields.map { "\($0.0): \(render($0.1))" }.joined(separator: ", ") + " }"
  case .variant(let name, let payload):
    if payload.isEmpty { return name }
    return name + "(" + payload.map(render).joined(separator: ", ") + ")"
  case .constructor(let name, _): return name
  case .closure: return "<fn>"
  case .builtin(let name, _): return "<\(name)>"
  case .method(_, let name): return "<method \(name)>"
  case .effect(let effect): return renderEffect(effect)
  case .next(let state, let effects):
    return render(state) + effects.map { ".then(\(renderEffect($0)))" }.joined()
  case .app: return "<app>"
  case .module(let name): return name
  case .dict(let d):
    return "dict()" + zip(d.keys, d.values).map { ".set(\(render($0)), \(render($1)))" }.joined()
  case .set(let s):
    return "set()" + s.keys.map { ".add(\(render($0)))" }.joined()
  }
}

func renderEffect(_ effect: Effect) -> String {
  var parts = effect.args.map(render)
  if let on = effect.on { parts.append("on: \(render(on))") }
  return "\(effect.kind)(\(parts.joined(separator: ", ")))"
}

/// Like `render`, but breaks records and lists across lines once the flat form would run past
/// `width`. `column` is where the value starts on its first line.
func pretty(_ value: Value, indent: String, column: Int, width: Int = 80) -> String {
  let flat = render(value)
  if column + flat.count <= width { return flat }
  let inner = indent + "  "
  switch value {
  case .record(let type, let fields) where !fields.isEmpty:
    let lines = fields.map { name, field in
      inner + name + ": " + pretty(field, indent: inner, column: inner.count + name.count + 2, width: width) + ","
    }
    return "\(type) {\n" + lines.joined(separator: "\n") + "\n" + indent + "}"
  case .list(let items) where !items.isEmpty:
    let lines = items.map { inner + pretty($0, indent: inner, column: inner.count, width: width) + "," }
    return "[\n" + lines.joined(separator: "\n") + "\n" + indent + "]"
  case .variant(let name, let payload) where payload.count == 1:
    return name + "(" + pretty(payload[0], indent: indent, column: column + name.count + 1, width: width) + ")"
  default:
    return flat
  }
}

func quote(_ s: String) -> String {
  var out = "\""
  for ch in s {
    switch ch {
    case "\"": out += "\\\""
    case "\\": out += "\\\\"
    case "\n": out += "\\n"
    case "\t": out += "\\t"
    default: out.append(ch)
    }
  }
  return out + "\""
}

/// A line diff of two values, printed the way a snapshot would print them.
func diff(expected: Value, actual: Value) -> String {
  let a = pretty(expected, indent: "", column: 0, width: 60).split(separator: "\n").map(String.init)
  let b = pretty(actual, indent: "", column: 0, width: 60).split(separator: "\n").map(String.init)
  var lcs = Array(repeating: Array(repeating: 0, count: b.count + 1), count: a.count + 1)
  for i in stride(from: a.count - 1, through: 0, by: -1) {
    for j in stride(from: b.count - 1, through: 0, by: -1) {
      lcs[i][j] = a[i] == b[j] ? lcs[i + 1][j + 1] + 1 : max(lcs[i + 1][j], lcs[i][j + 1])
    }
  }
  var lines = ["- expected", "+ actual"]
  var i = 0
  var j = 0
  while i < a.count || j < b.count {
    if i < a.count, j < b.count, a[i] == b[j] {
      lines.append("  " + a[i])
      i += 1
      j += 1
    } else if i < a.count, j == b.count || lcs[i + 1][j] >= lcs[i][j + 1] {
      lines.append("- " + a[i])
      i += 1
    } else {
      lines.append("+ " + b[j])
      j += 1
    }
  }
  return lines.joined(separator: "\n")
}
