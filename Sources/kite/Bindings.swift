private func swiftType(_ name: String) -> String {
  switch name {
  case "Int": return "Int64"
  case "Bool": return "Bool"
  default: return "Kite" + name
  }
}

private func tsType(_ name: String) -> String {
  switch name {
  case "Int": return "bigint"
  case "Bool": return "boolean"
  default: return "Kite" + name
  }
}

extension Layout {
  func declarations(_ emitter: Emitter) -> String {
    var lines: [String] = []
    switch emitter {
    case .c, .header: return ""
    case .swift:
      for decl in program.enums where sums[decl.name] == nil {
        let cases = decl.cases.map { "`\($0.name)`" }.joined(separator: ", ")
        lines.append("enum Kite\(decl.name): Int32 { case \(cases) }")
      }
      for decl in program.types {
        let fields = zip(decl.fields, decl.fieldTypes).map {
          let type = $1.base == "Option" ? swiftType($1.arguments[0].spelling) + "?" : swiftType($1.spelling)
          return "  let `\($0)`: \(type)"
        }
        lines.append("struct Kite\(decl.name) {\n" + fields.joined(separator: "\n") + "\n}")
      }
    case .typescript:
      lines.append(tsChecks)
      if usesLists { lines.append(tsListChecks) }
      for decl in program.enums where sums[decl.name] == nil {
        let cases = decl.cases.map { "\"\($0.name)\"" }.joined(separator: ", ")
        lines.append("const tags_\(decl.name) = [\(cases)] as const;")
        lines.append("export type Kite\(decl.name) = typeof tags_\(decl.name)[number];")
      }
      for decl in program.types {
        let fields = zip(decl.fields, decl.fieldTypes).map {
          let type = $1.base == "Option" ? tsType($1.arguments[0].spelling) + " | null" : tsType($1.spelling)
          return "  readonly \"\($0)\": \(type);"
        }
        lines.append("export type Kite\(decl.name) = {\n" + fields.joined(separator: "\n") + "\n};")
      }
    }
    return lines.joined(separator: "\n")
  }
}

extension Signature {
  func swiftWrapper() -> String {
    let params = parameters.enumerated().map {
      let type: String
      if case .list(let element) = $1 { type = "[\(swiftType(element))]" }
      else { type = swiftType($1.name) }
      return "_ a\($0): \(type)"
    }.joined(separator: ", ")
    var args = slots.map { slot -> String in
      let value = "a\(slot.argument)" + slot.path.map { ".`\($0)`" }.joined()
      if slot.part == .presence { return "\(value) == nil ? 1 : 0" }
      if slot.part == .payload {
        switch slot.type {
        case .int: return "\(value) ?? 0"
        case .bool: return "\(value) == true ? 1 : 0"
        case .tag: return "\(value)?.rawValue ?? 0"
        }
      }
      switch slot.type {
      case .int: return value
      case .bool: return "\(value) ? 1 : 0"
      case .tag: return "\(value).rawValue"
      }
    }
    if let listIndex { args.insert("buffer.baseAddress, Int32(a\(listIndex).count)", at: listIndex) }
    let type = swiftType(result.name)
    var lines: [String] = []
    if let listIndex, let listFields {
      let packed = listFields.map { field -> String in
        let value = "row.`\(field.name)`"
        switch field.type {
        case .int: return value
        case .bool: return "\(value) ? 1 : 0"
        case .tag: return "Int64(\(value).rawValue)"
        }
      }
      lines.append("let items = a\(listIndex).flatMap { row -> [Int64] in [\(packed.joined(separator: ", "))] }")
    }
    var values: [String] = []
    for (i, output) in outputs.enumerated() {
      let raw = output.field == nil ? "raw" : "raw\(i)"
      let call = "\(output.symbol)(\(args.joined(separator: ", ")))"
      if let listIndex {
        let buffer = listFields == nil ? "a\(listIndex)" : "items"
        lines.append("let \(raw) = \(buffer).withUnsafeBufferPointer { buffer in \(call) }")
      } else {
        lines.append("let \(raw) = \(call)")
      }
      let value: String
      switch output.type {
      case .int: value = raw
      case .bool:
        lines.append("precondition(\(raw) == 0 || \(raw) == 1)")
        value = "\(raw) == 1"
      case .tag(let name):
        value = "value\(i)"
        lines.append("guard let \(value) = Kite\(name)(rawValue: \(raw)) else { preconditionFailure(\"invalid Kite\(name) tag\") }")
      }
      // Swift treats a bare underscore as an omitted argument label.
      let label = output.field.map { $0 == "_" ? "`_`" : $0 }
      values.append(label.map { "\($0): \(value)" } ?? value)
    }
    let expression = values.joined(separator: ", ")
    if case .record = result { lines.append("return \(type)(\(expression))") }
    else { lines.append("return \(expression)") }
    return """
    func call_\(fn.name)(\(params)) -> \(type) {
      \(lines.joined(separator: "\n  "))
    }
    """
  }

  func tsWrapper() -> String {
    let params = ["wasm: WebAssembly.Exports"] + parameters.enumerated().map {
      let type: String
      if case .list(let element) = $1 { type = "readonly \(tsType(element))[]" }
      else { type = tsType($1.name) }
      return "a\($0): \(type)"
    }
    // Snapshot each child and optional once, even when it supplies several slots.
    var lines: [String] = []
    var snapshots: [String: String] = [:]
    for (i, slot) in slots.enumerated() {
      var value = "a\(slot.argument)"
      for (depth, field) in slot.path.enumerated() {
        let access = "\(value)[\"\(field)\"]"
        if depth + 1 == slot.path.count && slot.part == .scalar {
          value = access
        } else if let saved = snapshots[access] {
          value = saved
        } else {
          value = "v\(snapshots.count)"
          snapshots[access] = value
          lines.append("const \(value) = \(access);")
        }
      }
      let checked: String
      switch slot.type {
      case .int: checked = "int64(\(value))"
      case .bool: checked = "booleanInput(\(value))"
      case .tag(let name): checked = "tag(tags_\(name), \(value))"
      }
      let argument: String
      switch slot.part {
      case .scalar: argument = checked
      case .presence: argument = "\(value) === null ? 1 : 0"
      case .payload: argument = "\(value) === null ? \(slot.type == .int ? "0n" : "0") : \(checked)"
      }
      lines.append("const p\(i) = \(argument);")
    }
    var arguments = slots.indices.map { "p\($0)" }
    if let listIndex {
      let width = listFields?.count ?? 1
      let packed = listFields?.map { field -> String in
        let value = "row[\"\(field.name)\"]"
        switch field.type {
        case .int: return "int64(\(value))"
        case .bool: return "BigInt(booleanInput(\(value)))"
        case .tag(let name): return "BigInt(tag(tags_\(name), \(value)))"
        }
      }.joined(separator: ", ") ?? "int64(row)"
      lines.insert("const items = snapshotList(a\(listIndex), \(width), (out, row) => out.push(\(packed)));", at: 0)
      arguments.insert("ptr, items.length / \(width)", at: listIndex)
    }
    let paramsList = arguments.joined(separator: ", ")
    for (i, output) in outputs.enumerated() {
      lines.append("const fn\(i) = wasm[\"\(output.symbol)\"];")
      lines.append("if (typeof fn\(i) !== \"function\") throw new TypeError(\"missing \(output.symbol)\");")
    }
    if listIndex != nil { lines.append("const ptr = writeList(wasm, items);") }
    var values: [String] = []
    for (i, output) in outputs.enumerated() {
      let raw = "fn\(i)(\(paramsList))"
      let value: String
      switch output.type {
      case .int: value = "int64(\(raw))"
      case .bool: value = "booleanResult(\(raw))"
      case .tag(let name): value = "fromTag(tags_\(name), \(raw))"
      }
      values.append(output.field.map { "[\"\($0)\"]: \(value)" } ?? value)
    }
    let expression = values.joined(separator: ", ")
    if case .record = result { lines.append("return { \(expression) };") }
    else { lines.append("return \(expression);") }
    return """
    export function call_\(fn.name)(\(params.joined(separator: ", "))): \(tsType(result.name)) {
      \(lines.joined(separator: "\n  "))
    }
    """
  }
}

// JavaScript callers and Wasm exports can both bypass TypeScript's static checks.
private let tsChecks = """
function int64(x: unknown): bigint {
  if (typeof x !== "bigint" || BigInt.asIntN(64, x) !== x) throw new TypeError("expected signed 64-bit bigint");
  return x;
}
function booleanInput(x: unknown): number {
  if (typeof x !== "boolean") throw new TypeError("expected boolean");
  return Number(x);
}
function booleanResult(x: unknown): boolean {
  if (x !== 0 && x !== 1) throw new TypeError("invalid boolean result");
  return x === 1;
}
function tag(names: readonly string[], value: string): number {
  const index = names.indexOf(value);
  if (index < 0) throw new TypeError("unknown enum case");
  return index;
}
function fromTag<T extends string>(names: readonly T[], index: number): T {
  if (!Number.isInteger(index) || index < 0 || index >= names.length) throw new RangeError("invalid enum tag");
  return names[index]!;
}
"""

// Freestanding modules have no allocator. Scratch space lasts for one synchronous call.
private let tsListChecks = """
function snapshotList<T>(input: readonly T[], width: number, append: (out: bigint[], row: T) => void): bigint[] {
  if (!Array.isArray(input)) throw new TypeError("expected array");
  const count = input.length;
  if (!Number.isInteger(count) || count < 0 || count > 0x1fffffff / width) throw new RangeError("list too long");
  const values: bigint[] = [];
  for (let i = 0; i < count; i++) append(values, input[i]!);
  return values;
}
function writeList(wasm: WebAssembly.Exports, values: bigint[]): number {
  const memory = wasm.memory;
  const base = wasm.__heap_base;
  if (!(memory instanceof WebAssembly.Memory) || !(base instanceof WebAssembly.Global))
    throw new TypeError("expected memory and __heap_base");
  const start = base.value;
  const size = values.length * 8;
  if (!Number.isInteger(start) || start < 0 || start % 8 !== 0 || start + size > 0x100000000)
    throw new RangeError("invalid list memory range");
  const extra = start + size - memory.buffer.byteLength;
  if (extra > 0) memory.grow(Math.ceil(extra / 65536));
  const view = new DataView(memory.buffer, start, size);
  for (let i = 0; i < values.length; i++) view.setBigInt64(i * 8, values[i]!, true);
  return start;
}
"""
