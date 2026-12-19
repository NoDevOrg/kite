import Foundation

enum Emitter: String {
  case c = "emit-c", header = "emit-header", swift = "emit-swift", typescript = "emit-ts"
}

func compile(_ path: String, emitter: Emitter) -> Bool {
  do {
    let user = try Parser(readSource(path)).parseProgram()
    var program = try Parser(Array(Prelude.source.utf8)).parseProgram()
    program.merge(user)
    if let issue = Checker(program: program).check().first {
      throw KiteError(message: issue.message, loc: issue.loc)
    }
    let layout = try Layout(user)
    guard !user.fns.isEmpty else {
      throw KiteError(message: "expected a function", loc: Loc(line: 1, col: 1))
    }
    // Nothing reaches stdout until every function has passed the same checks.
    let signatures = try user.fns.map { try Signature($0, in: layout) }
    let byName = Dictionary(uniqueKeysWithValues: signatures.map { ($0.fn.name, $0) })
    var calls: [String: Set<String>] = [:]
    let functions = try signatures.map { signature in
      let compiler = FunctionCompiler(layout, signature, byName)
      let output = try compiler.emit(emitter)
      calls[signature.fn.name] = compiler.calls
      return output
    }
    var active = Set<String>()
    var finished = Set<String>()
    func visit(_ name: String) throws {
      if finished.contains(name) { return }
      guard active.insert(name).inserted else {
        throw KiteError(message: "recursive call to \(name)", loc: byName[name]!.fn.loc)
      }
      for next in calls[name, default: []].sorted() { try visit(next) }
      active.remove(name)
      finished.insert(name)
    }
    for fn in user.fns { try visit(fn.name) }
    let declarations = emitter == .c
      ? layout.cRecords + "\n" + signatures.map { $0.cDeclaration + ";" }.joined(separator: "\n")
      : layout.declarations(emitter)
    print(([declarations] + functions).filter { !$0.isEmpty }.joined(separator: "\n"))
    return true
  } catch let error as KiteError {
    FileHandle.standardError.write(Data("\(path):\(error.loc): error: \(error.message)\n".utf8))
  } catch {
    FileHandle.standardError.write(Data("\(path): \(error)\n".utf8))
  }
  return false
}

private final class FunctionCompiler {
  let layout: Layout
  let signature: Signature
  let functions: [String: Signature]
  var calls = Set<String>()

  init(_ layout: Layout, _ signature: Signature, _ functions: [String: Signature]) {
    self.layout = layout
    self.signature = signature
    self.functions = functions
  }

  private var bindings: [String: Term] = [:]
  private var nextMatch = 0
  private var nextFold = 0
  private var nextArithmetic = 0

  private func constructor(_ name: String, args: [Arg]?, expected: CompiledType?, at site: Loc) throws -> Term? {
    let type: String
    if Layout.preludeCases.contains(name) {
      guard case .sum(let context) = expected else {
        throw KiteError(message: "\(name) needs a concrete Option or Result type", loc: site)
      }
      type = context
    } else if let declared = layout.constructors[name] {
      type = declared
    } else {
      return nil
    }
    let variants = layout.sums[type]!
    guard let index = variants.firstIndex(where: { $0.name == name }) else {
      throw KiteError(message: "\(name) is not a case of \(type)", loc: site)
    }
    var value = "0"
    if let payload = variants[index].payload {
      guard let args, args.count == 1, args[0].label == nil else {
        throw KiteError(message: "\(name) needs one positional value", loc: site)
      }
      let term = try lower(args[0].value, at: site)
      guard term.type == .scalar(payload) else {
        throw KiteError(message: "\(name) needs \(payload.name)", loc: site)
      }
      value = term.code
    } else if args != nil {
      throw KiteError(message: "\(name) takes no value", loc: site)
    }
    return (.sum(type), "(struct kite_sum){ \(index), \(value) }")
  }

  var fn: FnDecl { signature.fn }
  typealias Term = (type: CompiledType, code: String)

  func emit(_ emitter: Emitter) throws -> String {
    let inputs = signature.parameters
    let result = signature.result
    let body = try lower(.block(fn.body), expected: result, at: fn.loc)
    guard result == body.type else {
      throw KiteError(message: "expected \(result.name) result, found \(body.type.name)", loc: fn.loc)
    }
    if signature.outputs.isEmpty && emitter != .c { return "" }
    if emitter == .swift { return signature.swiftWrapper() }
    if emitter == .typescript { return signature.tsWrapper() }
    if emitter == .header { return signature.cExports(header: true) }
    let uses = inputs.indices.map { "  (void)p\($0);\n" }.joined()
    return "\(signature.cDeclaration) {\n\(uses)  return \(body.code);\n}\n" + signature.cExports(header: false)
  }

  private func match(_ subject: Term, _ arms: [Arm], expected: CompiledType?, at site: Loc) throws -> Term {
    let local = "subject\(nextMatch)"
    nextMatch += 1
    let variants = layout.sums[subject.type.name] ?? []
    let count: Int
    switch subject.type {
    case .sum: count = variants.count
    case .scalar(.bool): count = 2
    case .scalar(.tag(let name)): count = layout.tags.values.filter { $0.0 == .tag(name) }.count
    default: throw KiteError(message: "match needs Bool or an enum", loc: site)
    }
    var seen = Set<Int>()
    var branches: [(Int?, Term)] = []
    for arm in arms {
      let outer = bindings
      defer { bindings = outer }
      let tag: Int?
      switch arm.pattern {
      case .wildcard: tag = nil
      case .bool(let b) where subject.type == .scalar(.bool): tag = b ? 1 : 0
      case .variant(let name, let parts, _) where subject.type.isSum:
        guard let index = variants.firstIndex(where: { $0.name == name }),
              let payload = variants[index].payload, parts.count == 1 else {
          throw KiteError(message: "expected one payload in \(subject.type.name) pattern", loc: site)
        }
        tag = index
        switch parts[0] {
        case .wildcard: break
        case .bind(let binding, _) where layout.tags[binding] == nil &&
            layout.constructors[binding] == nil && !Layout.preludeCases.contains(binding):
          bindings[binding] = (.scalar(payload), "\(local).value")
        default: throw KiteError(message: "expected a binding or _", loc: site)
        }
      case .bind(let name, _) where subject.type.isSum:
        guard let index = variants.firstIndex(where: { $0.name == name && $0.payload == nil }) else {
          throw KiteError(message: "expected a payload-free case of \(subject.type.name)", loc: site)
        }
        tag = index
      case .bind(let name, _):
        guard let (type, index) = layout.tags[name], CompiledType.scalar(type) == subject.type else {
          throw KiteError(message: "expected a case of \(subject.type.name), found \(name)", loc: site)
        }
        tag = index
      default: throw KiteError(message: "unsupported pattern for \(subject.type.name)", loc: site)
      }
      if let tag, !seen.insert(tag).inserted {
        throw KiteError(message: "duplicate match case", loc: site)
      }
      let value = try lower(arm.body, expected: expected, at: site)
      if value.type.isList { throw KiteError(message: "unsupported list expression", loc: site) }
      if let first = branches.first, first.1.type != value.type {
        throw KiteError(message: "match arms have different types", loc: site)
      }
      branches.append((tag, value))
    }
    guard let (last, fallback) = branches.popLast(), last == nil || seen.count == count else {
      throw KiteError(message: "incomplete match", loc: site)
    }
    // Clang statement expressions keep the subject inside lazy &&, || and ?: branches.
    let test = subject.type.isSum ? "\(local).tag" : local
    var code = "({ \(subject.type.cType) \(local) = \(subject.code); (void)\(local); "
    for (tag, value) in branches {
      guard let tag else { throw KiteError(message: "wildcard must be last", loc: site) }
      code += "\(test) == \(tag) ? \(value.code) : "
    }
    return (fallback.type, code + fallback.code + "; })")
  }

  private func fold(_ receiver: Expr, _ args: [Arg], at site: Loc) throws -> Term {
    let list = try lower(receiver, at: site)
    guard case .list(let element) = list.type else { throw KiteError(message: "fold needs a list", loc: site) }
    guard args.count == 2, args.allSatisfy({ $0.label == nil }),
          case .lambda(let names, let expression, _) = args[1].value, names.count == 2 else {
      throw KiteError(message: "fold needs a seed and a two-parameter lambda", loc: site)
    }
    guard names[0] != names[1] else { throw KiteError(message: "expected distinct fold parameters", loc: site) }
    let seed = try lower(args[0].value, at: site)
    switch seed.type {
    case .scalar(.int): break
    case .record(let name) where layout.flatFields(name) != nil: break
    default: throw KiteError(message: "fold seed must be Int or a record", loc: site)
    }
    let id = nextFold
    nextFold += 1
    let outer = bindings
    defer { bindings = outer }
    let item: CompiledType
    let read: String
    if let fields = layout.flatFields(element) {
      item = .record(element)
      let slots = fields.enumerated().map { i, field in
        "(\(field.type.cType))(\(list.code)).data[(long long)i\(id) * \(fields.count) + \(i)]"
      }
      read = "{ \(slots.joined(separator: ", ")) }"
    } else {
      item = .scalar(.int)
      read = "(\(list.code)).data[i\(id)]"
    }
    bindings[names[0]] = (seed.type, "acc\(id)")
    bindings[names[1]] = (item, "item\(id)")
    let body = try lower(expression, at: site)
    guard body.type == seed.type else {
      throw KiteError(message: "fold body must match seed type \(seed.type.name)", loc: site)
    }
    let code = "({ \(seed.type.cType) acc\(id) = \(seed.code); " +
      "for (int i\(id) = 0; i\(id) < (\(list.code)).count; ++i\(id)) { " +
      "\(item.cType) item\(id) = \(read); (void)item\(id); " +
      "\(seed.type.cType) next\(id) = \(body.code); acc\(id) = next\(id); } acc\(id); })"
    return (seed.type, code)
  }

  private func lower(_ expr: Expr, expected: CompiledType? = nil, at loc: Loc) throws -> Term {
    switch expr {
    case .int(let n): return (.scalar(.int), "\(n)LL")
    case .bool(let b): return (.scalar(.bool), b ? "1" : "0")
    case .name(let name, let site):
      if let bound = bindings[name] { return bound }
      if let term = try constructor(name, args: nil, expected: expected, at: site) { return term }
      if let (type, tag) = layout.tags[name] { return (.scalar(type), String(tag)) }
      guard let index = fn.params.firstIndex(of: name) else {
        throw KiteError(message: "expected a parameter or case, found \(name)", loc: site)
      }
      return (signature.parameters[index], "p\(index)")
    case .field(let object, let field, let site):
      let value = try lower(object, at: site)
      guard case .record(let name) = value.type, let fields = layout.records[name],
            let index = fields.firstIndex(where: { $0.name == field }) else {
        throw KiteError(message: "unknown field \(value.type.name).\(field)", loc: site)
      }
      return (fields[index].type, "(\(value.code)).f\(index)")
    case .record(let name, let given, let site):
      guard let fields = layout.flatFields(name) else {
        throw KiteError(message: "only flat record literals are supported", loc: site)
      }
      guard fields.count == given.count,
            Set(given.map { $0.0 }).count == given.count else {
        throw KiteError(message: "unsupported record or duplicate fields in \(name)", loc: site)
      }
      let values = try fields.map { field -> String in
        guard let expr = given.first(where: { $0.0 == field.name })?.1 else {
          throw KiteError(message: "missing field \(name).\(field.name)", loc: site)
        }
        let value = try lower(expr, at: site)
        guard value.type == .scalar(field.type) else {
          throw KiteError(message: "\(name).\(field.name) needs \(field.type.name)", loc: site)
        }
        return value.code
      }
      return (.record(name), "(struct kt_\(name)){ \(values.joined(separator: ", ")) }")
    case .block(let statements):
      guard statements.count == 1, case .expr(let value) = statements[0] else {
        throw KiteError(message: "expected one expression per block", loc: loc)
      }
      return try lower(value, expected: expected, at: loc)
    case .not(let value, let site):
      let operand = try lower(value, at: site)
      guard operand.type == .scalar(.bool) else { throw KiteError(message: "! needs Bool", loc: site) }
      return (.scalar(.bool), "(!\(operand.code))")
    case .binary(let op, let lhs, let rhs, let site):
      let a = try lower(lhs, at: site)
      let b = try lower(rhs, at: site)
      let required: CompiledType
      switch op {
      case "==", "!=":
        guard case .scalar = a.type else { throw KiteError(message: "cannot compare records or payload enums", loc: site) }
        required = a.type
      case "+", "-", "<", ">", "<=", ">=": required = .scalar(.int)
      case "&&", "||": required = .scalar(.bool)
      default: throw KiteError(message: "unsupported operator \(op)", loc: site)
      }
      guard a.type == required, b.type == required else {
        throw KiteError(message: "\(op) needs two \(required.name) operands", loc: site)
      }
      if op == "+" || op == "-" {
        let local = "arithmetic\(nextArithmetic)"
        nextArithmetic += 1
        let builtin = op == "+" ? "__builtin_add_overflow" : "__builtin_sub_overflow"
        let check = "\(builtin)(\(a.code), \(b.code), &\(local))"
        return (.scalar(.int), "({ long long \(local); if (\(check)) __builtin_trap(); \(local); })")
      }
      return (.scalar(.bool), "(\(a.code) \(op) \(b.code))")
    case .ifElse(let condition, let yes, let otherwise, let site):
      guard let otherwise else { throw KiteError(message: "expected else", loc: site) }
      let test = try lower(condition, at: site)
      guard test.type == .scalar(.bool) else { throw KiteError(message: "if needs Bool", loc: site) }
      let a = try lower(yes, expected: expected, at: site)
      let b = try lower(otherwise, expected: expected, at: site)
      if a.type.isList { throw KiteError(message: "unsupported list expression", loc: site) }
      guard a.type == b.type else { throw KiteError(message: "branches have different types", loc: site) }
      return (a.type, "(\(test.code) ? \(a.code) : \(b.code))")
    case .match(let subject, let arms, let site):
      return try match(lower(subject, at: site), arms, expected: expected, at: site)
    case .call(.field(let receiver, "fold", _), let args, let site):
      return try fold(receiver, args, at: site)
    case .call(let callee, let args, let site):
      guard case .name(let name, _) = callee, !fn.params.contains(name), bindings[name] == nil else {
        throw KiteError(message: "expected a direct function call", loc: site)
      }
      if let term = try constructor(name, args: args, expected: expected, at: site) { return term }
      guard let target = functions[name] else {
        throw KiteError(message: "expected a direct function call", loc: site)
      }
      guard args.count == target.fn.params.count, args.allSatisfy({ $0.label == nil }) else {
        throw KiteError(message: "\(name) needs \(target.fn.params.count) positional arguments", loc: site)
      }
      calls.insert(name)
      let values = try zip(args, target.parameters).map { arg, expected in
        let value = try lower(arg.value, expected: expected, at: site)
        guard value.type == expected else {
          throw KiteError(message: "\(name) expected \(expected.name), found \(value.type.name)", loc: site)
        }
        return value.code
      }
      return (target.result, "impl_\(name)(\(values.joined(separator: ", ")))")
    default:
      throw KiteError(message: "unsupported expression in \(fn.name)", loc: loc)
    }
  }
}
