// A record crosses the C boundary as one argument per field, in declaration order.
enum Scalar: Equatable {
  case int, bool, tag(String)

  var name: String {
    switch self {
    case .int: return "Int"
    case .bool: return "Bool"
    case .tag(let name): return name
    }
  }

  var cType: String { self == .int ? "long long" : "int" }
}

struct Layout {
  struct Field {
    let name: String
    let type: CompiledType
  }
  struct FlatField {
    let name: String
    let type: Scalar
  }
  struct Variant {
    let name: String
    let payload: Scalar?
  }
  static let preludeCases: Set<String> = ["some", "none", "ok", "err"]
  private(set) var constructors: [String: String] = [:]
  private(set) var sums: [String: [Variant]] = [:]
  let program: Program
  private(set) var records: [String: [Field]] = [:]
  private(set) var tags: [String: (Scalar, Int)] = [:]

  init(_ user: Program) throws {
    program = user
    var names: Set<String> = ["Int", "Bool", "List", "Result", "Option", "HttpError"]
    func validate(_ name: String, generic: Bool, empty: Bool, at loc: Loc) throws {
      guard names.insert(name).inserted else {
        throw KiteError(message: "type '\(name)' is reserved or already declared", loc: loc)
      }
      if generic { throw KiteError(message: "cannot compile generic type '\(name)'", loc: loc) }
      if empty { throw KiteError(message: "cannot compile empty type '\(name)'", loc: loc) }
    }
    for decl in user.enums {
      try validate(decl.name, generic: decl.generic, empty: decl.cases.isEmpty, at: decl.loc)
      let hasPayload = decl.cases.contains { $0.arity > 0 }
      var variants: [Variant] = []
      for (index, item) in decl.cases.enumerated() {
        guard item.arity <= 1 else {
          throw KiteError(message: "cannot compile case '\(item.name)' with multiple payloads", loc: item.loc)
        }
        if Checker.builtins.contains(item.name) {
          throw KiteError(message: "case '\(item.name)' conflicts with a builtin", loc: item.loc)
        }
        if hasPayload {
          constructors[item.name] = decl.name
          variants.append(Variant(name: item.name, payload: try item.payloads.first.map(scalar)))
        } else {
          tags[item.name] = (.tag(decl.name), index)
        }
      }
      if hasPayload { sums[decl.name] = variants }
    }
    let signatures = user.fns.flatMap { $0.parameterTypes + [$0.resultType] }
    for type in signatures + user.types.flatMap(\.fieldTypes) {
      switch (type.base, type.arguments.count) {
      case ("Option", 1):
        sums[type.spelling] = [
          Variant(name: "some", payload: try scalar(type.arguments[0])),
          Variant(name: "none", payload: nil),
        ]
      case ("Result", 2):
        sums[type.spelling] = [
          Variant(name: "ok", payload: try scalar(type.arguments[0])),
          Variant(name: "err", payload: try scalar(type.arguments[1])),
        ]
      default: break
      }
    }
    let recordNames = Set(user.types.map(\.name))
    for decl in user.types {
      try validate(decl.name, generic: decl.generic, empty: decl.fields.isEmpty, at: decl.loc)
      var seen = Set<String>()
      records[decl.name] = try zip(decl.fields, decl.fieldTypes).map { name, annotation in
        guard seen.insert(name).inserted else {
          throw KiteError(message: "duplicate field '\(decl.name).\(name)'", loc: annotation.loc)
        }
        if recordNames.contains(annotation.spelling) {
          return Field(name: name, type: .record(annotation.spelling))
        }
        if annotation.base == "Option", sums[annotation.spelling] != nil {
          return Field(name: name, type: .sum(annotation.spelling))
        }
        return Field(name: name, type: .scalar(try scalar(annotation)))
      }
    }
    // A child may contain optional scalars, but no further records.
    for decl in user.types {
      for field in records[decl.name]! {
        if case .record(let child) = field.type, hasChildren(child) {
          throw KiteError(message: "record nesting limited to one level", loc: decl.loc)
        }
      }
    }
  }

  func hasChildren(_ name: String) -> Bool {
    records[name]!.contains { if case .record = $0.type { return true }; return false }
  }

  func flatFields(_ name: String) -> [FlatField]? {
    guard let fields = records[name] else { return nil }
    var result: [FlatField] = []
    for field in fields {
      guard case .scalar(let type) = field.type else { return nil }
      result.append(FlatField(name: field.name, type: type))
    }
    return result
  }

  func scalar(_ annotation: TypeAnnotation) throws -> Scalar {
    switch annotation.spelling {
    case "Int": return .int
    case "Bool": return .bool
    case let name where program.enums.contains(where: { $0.name == name && $0.cases.allSatisfy { $0.arity == 0 } }): return .tag(name)
    default: throw KiteError(message: "expected Int, Bool or enum, found \(annotation.spelling)", loc: annotation.loc)
    }
  }
}

// Private functions use value types. Only the exported ABI uses scalar slots.
enum CompiledType: Equatable {
  case scalar(Scalar), record(String), sum(String), list(String)

  var isList: Bool {
    if case .list = self { return true }
    return false
  }

  var isSum: Bool {
    if case .sum = self { return true }
    return false
  }

  var name: String {
    switch self {
    case .list(let element): return "List<\(element)>"
    case .scalar(let value): return value.name
    case .record(let name), .sum(let name): return name
    }
  }

  var cType: String {
    switch self {
    case .scalar(let value): return value.cType
    case .list: return "struct kite_list"
    case .sum: return "struct kite_sum"
    case .record(let name): return "struct kt_\(name)"
    }
  }
}

extension Layout {
  func type(_ annotation: TypeAnnotation) throws -> CompiledType {
    if sums[annotation.spelling] != nil { return .sum(annotation.spelling) }
    if records[annotation.spelling] != nil { return .record(annotation.spelling) }
    return .scalar(try scalar(annotation))
  }

  var usesLists: Bool {
    program.fns.contains { $0.parameterTypes.contains { $0.base == "List" } }
  }

  var cRecords: String {
    let prefix = sums.isEmpty ? "" : "struct kite_sum { int tag; long long value; };\n"
    let list = usesLists ? "struct kite_list { const long long *data; int count; };\n" : ""
    let ordered = program.types.filter { !hasChildren($0.name) } + program.types.filter { hasChildren($0.name) }
    return prefix + list + ordered.map { decl in
      let fields = records[decl.name]!.enumerated().map { "\($1.type.cType) f\($0);" }
      return "struct kt_\(decl.name) { \(fields.joined(separator: " ")) };"
    }.joined(separator: "\n")
  }
}

struct Signature {
  struct Slot {
    let argument: Int
    enum Part { case scalar, presence, payload }
    let path: [String]
    let part: Part
    let type: Scalar
  }
  struct Output {
    let symbol: String
    let field: String?
    let type: Scalar
  }

  let fn: FnDecl
  let parameters: [CompiledType]
  let slots: [Slot]
  let result: CompiledType
  let outputs: [Output]
  let arguments: [String]
  let listFields: [Layout.FlatField]?
  var listIndex: Int? { parameters.firstIndex(where: \.isList) }

  init(_ fn: FnDecl, in layout: Layout) throws {
    self.fn = fn
    guard Set(fn.params).count == fn.params.count else {
      throw KiteError(message: "duplicate parameter", loc: fn.loc)
    }
    if fn.resultType.base == "List" {
      throw KiteError(message: "cannot return a list", loc: fn.resultType.loc)
    }
    result = try layout.type(fn.resultType)
    if case .record(let name) = result, layout.flatFields(name) == nil {
      throw KiteError(message: "result must be a flat record", loc: fn.resultType.loc)
    }
    parameters = try fn.parameterTypes.map { type in
      guard type.base == "List" else { return try layout.type(type) }
      guard type.arguments.count == 1, let element = type.arguments.first,
            element.spelling == "Int" || layout.flatFields(element.spelling) != nil else {
        throw KiteError(message: "list elements must be Int or flat records", loc: type.loc)
      }
      return .list(element.spelling)
    }
    if let list = parameters.first(where: \.isList), case .list(let element) = list {
      listFields = layout.flatFields(element)
      guard parameters.filter(\.isList).count == 1 else {
        throw KiteError(message: "expected only one list parameter", loc: fn.loc)
      }
      for type in parameters where !type.isList {
        guard case .scalar = type else {
          throw KiteError(message: "list functions support only scalar companions", loc: fn.loc)
        }
      }
      if result.isSum { throw KiteError(message: "list functions cannot return payload enums", loc: fn.loc) }
    } else {
      listFields = nil
    }
    if result.isSum || parameters.contains(where: { $0.isSum }) {
      outputs = []
      arguments = []
      slots = []
      return
    }
    switch result {
    case .list, .sum: preconditionFailure()
    case .scalar(let type):
      outputs = [Output(symbol: "kite_\(fn.name)", field: nil, type: type)]
    case .record(let name):
      outputs = layout.flatFields(name)!.enumerated().map {
        Output(symbol: "kiter_\($0)_\(fn.name)", field: $1.name, type: $1.type)
      }
    }
    var inputs: [Slot] = []
    // Emit slots and their C initializer together so their orders cannot diverge.
    func unpack(_ type: CompiledType, _ index: Int, _ path: [String]) -> String {
      func slot(_ scalar: Scalar, _ part: Slot.Part) -> String {
        inputs.append(Slot(argument: index, path: path, part: part, type: scalar))
        return "s\(inputs.count - 1)"
      }
      switch type {
      case .list: return "(struct kite_list){ data, count }"
      case .scalar(let value): return slot(value, .scalar)
      case .sum(let name):
        let payload = layout.sums[name]![0].payload!
        return "(struct kite_sum){ \(slot(.bool, .presence)), \(slot(payload, .payload)) }"
      case .record(let name):
        let values = layout.records[name]!.map { unpack($0.type, index, path + [$0.name]) }
        return "(\(type.cType)){ \(values.joined(separator: ", ")) }"
      }
    }
    arguments = parameters.enumerated().map { unpack($1, $0, []) }
    slots = inputs
  }

  var cDeclaration: String {
    let params = parameters.enumerated().map { "\($1.cType) p\($0)" }.joined(separator: ", ")
    let attr = outputs.isEmpty ? "__attribute__((unused)) " : ""
    return "static \(attr)\(result.cType) impl_\(fn.name)(\(params.isEmpty ? "void" : params))"
  }

  func cExports(header: Bool) -> String {
    var parts = slots.enumerated().map { "\($1.type.cType) s\($0)" }
    if let listIndex { parts.insert("const long long *data, int count", at: listIndex) }
    let params = parts.joined(separator: ", ")
    let args = arguments.joined(separator: ", ")
    return outputs.enumerated().map { i, output in
      let prototype = "\(output.type.cType) \(output.symbol)(\(params.isEmpty ? "void" : params))"
      if header { return prototype + ";" }
      let field = output.field == nil ? "" : ".f\(i)"
      return "\(prototype) { return impl_\(fn.name)(\(args))\(field); }"
    }.joined(separator: "\n")
  }
}
