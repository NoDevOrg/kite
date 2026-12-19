/// `kite dump-ast`: prints the syntax tree of one file, without the prelude, one item per line. It
/// is the reference for compiler/parser.kite, which has to print the same bytes. A node has the
/// name of its case there.
///
///     <depth> <kind> <line>:<col> <fields>
func dumpAst(_ path: String) -> Bool {
  do {
    var dump = AstDump()
    dump.program(try Parser(readSource(path)).parseProgram())
    print(dump.out, terminator: "")
    return true
  } catch let error as KiteError {
    printDiagnostics([Diagnostic(loc: error.loc, message: error.message)], path: path, json: false)
  } catch {
    print("\(path): \(error)")
  }
  return false
}

private struct AstDump {
  var out = ""

  private mutating func line(_ depth: Int, _ text: String) { out += "\(depth) \(text)\n" }

  mutating func program(_ program: Program) {
    line(0, "program types=\(program.types.count) enums=\(program.enums.count) "
      + "fns=\(program.fns.count) tests=\(program.tests.count)")
    for type in program.types {
      line(1, "type \(type.loc) \(type.name) generic=\(type.generic)")
      for (field, annotation) in zip(type.fields, type.fieldTypes) {
        line(2, "field \(field)")
        self.annotation(annotation, 3)
      }
    }
    for decl in program.enums {
      line(1, "enum \(decl.loc) \(decl.name) generic=\(decl.generic)")
      for c in decl.cases {
        line(2, "case \(c.loc) \(c.name)")
        for payload in c.payloads { annotation(payload, 3) }
      }
    }
    for fn in program.fns {
      line(1, "fn \(fn.loc) \(fn.name)")
      for (param, annotation) in zip(fn.params, fn.parameterTypes) {
        line(2, "param \(param)")
        self.annotation(annotation, 3)
      }
      line(2, "result")
      annotation(fn.resultType, 3)
      body(fn.body, 2)
    }
    for test in program.tests {
      line(1, "test \(test.loc) \(escaped(test.name))")
      for stmt in test.body { self.stmt(stmt, 2) }
    }
  }

  private mutating func annotation(_ annotation: TypeAnnotation, _ depth: Int) {
    line(depth, "annotation \(annotation.loc) \(escaped(annotation.base))")
    for argument in annotation.arguments { self.annotation(argument, depth + 1) }
  }

  private mutating func body(_ stmts: [Stmt], _ depth: Int) {
    line(depth, "body")
    for stmt in stmts { self.stmt(stmt, depth + 1) }
  }

  private mutating func stmt(_ stmt: Stmt, _ depth: Int) {
    switch stmt {
    case .let(let pattern, let value, let loc):
      line(depth, "st_let \(loc)")
      self.pattern(pattern, depth + 1)
      expr(value, depth + 1)
    case .var(let pattern, let value, let loc):
      line(depth, "st_var \(loc)")
      self.pattern(pattern, depth + 1)
      expr(value, depth + 1)
    case .assign(let name, let path, let value, let loc):
      line(depth, "st_assign \(loc) \(name)")
      for index in path { expr(index, depth + 1) }
      expr(value, depth + 1)
    case .for(let pattern, let items, let body, let loc):
      line(depth, "st_for \(loc)")
      self.pattern(pattern, depth + 1)
      expr(items, depth + 1)
      self.body(body, depth + 1)
    case .while(let condition, let cap, let body, let loc):
      line(depth, "st_while \(loc)")
      expr(condition, depth + 1)
      expr(cap, depth + 1)
      self.body(body, depth + 1)
    case .break(let loc):
      line(depth, "st_break \(loc)")
    case .continue(let loc):
      line(depth, "st_continue \(loc)")
    case .return(let value, let loc):
      line(depth, "st_return \(loc)")
      expr(value, depth + 1)
    case .expr(let value):
      line(depth, "st_expr")
      expr(value, depth + 1)
    case .expect(let x):
      let replace = x.replace.map { "\($0.lowerBound)..\($0.upperBound)" } ?? "none"
      line(depth, "st_expect \(x.loc) asserts=\(x.asserts) insert=\(x.insertAt) replace=\(replace)")
      line(depth + 1, "source \(escaped(x.source))")
      line(depth + 1, "indent \(escaped(x.indent))")
      expr(x.actual, depth + 1)
      if let expected = x.expected { expr(expected, depth + 1) }
    }
  }

  private mutating func expr(_ expr: Expr, _ depth: Int) {
    switch expr {
    case .int(let n):
      line(depth, "ex_int \(n)")
    case .string(let text):
      line(depth, "ex_string \(escaped(text))")
    case .bool(let b):
      line(depth, "ex_bool \(b)")
    case .name(let name, let loc):
      line(depth, "ex_name \(loc) \(name)")
    case .list(let items):
      line(depth, "ex_list")
      for item in items { self.expr(item, depth + 1) }
    case .record(let type, let fields, let loc):
      line(depth, "ex_record \(loc) \(type)")
      for (name, value) in fields {
        line(depth + 1, "field \(name)")
        self.expr(value, depth + 2)
      }
    case .field(let object, let name, let loc):
      line(depth, "ex_field \(loc) \(name)")
      self.expr(object, depth + 1)
    case .call(let callee, let args, let loc):
      line(depth, "ex_call \(loc)")
      self.expr(callee, depth + 1)
      for arg in args {
        line(depth + 1, arg.label.map { "arg \($0)" } ?? "arg")
        self.expr(arg.value, depth + 2)
      }
    case .binary(let op, let lhs, let rhs, let loc):
      line(depth, "ex_binary \(loc) \(op)")
      self.expr(lhs, depth + 1)
      self.expr(rhs, depth + 1)
    case .not(let operand, let loc):
      line(depth, "ex_not \(loc)")
      self.expr(operand, depth + 1)
    case .match(let subject, let arms, let loc):
      line(depth, "ex_match \(loc)")
      self.expr(subject, depth + 1)
      for arm in arms {
        line(depth + 1, "arm")
        pattern(arm.pattern, depth + 2)
        self.expr(arm.body, depth + 2)
      }
    case .ifElse(let condition, let then, let otherwise, let loc):
      line(depth, "ex_if \(loc)")
      self.expr(condition, depth + 1)
      self.expr(then, depth + 1)
      if let otherwise { self.expr(otherwise, depth + 1) }
    case .ifLet(let pattern, let subject, let then, let otherwise, let loc):
      line(depth, "ex_if_let \(loc)")
      self.pattern(pattern, depth + 1)
      self.expr(subject, depth + 1)
      self.expr(then, depth + 1)
      if let otherwise { self.expr(otherwise, depth + 1) }
    case .index(let base, let index, let loc):
      line(depth, "ex_index \(loc)")
      self.expr(base, depth + 1)
      self.expr(index, depth + 1)
    case .lambda(let params, let body, let loc):
      line(depth, "ex_lambda \(loc) \(params.joined(separator: ","))")
      self.expr(body, depth + 1)
    case .block(let stmts):
      line(depth, "ex_block")
      for stmt in stmts { self.stmt(stmt, depth + 1) }
    case .tuple(let items):
      line(depth, "ex_tuple")
      for item in items { self.expr(item, depth + 1) }
    case .propagate(let operand, let loc):
      line(depth, "ex_propagate \(loc)")
      self.expr(operand, depth + 1)
    }
  }

  private mutating func pattern(_ pattern: Pattern, _ depth: Int) {
    switch pattern {
    case .wildcard:
      line(depth, "pat_wildcard")
    case .bind(let name, let loc):
      line(depth, "pat_bind \(loc) \(name)")
    case .variant(let name, let items, let loc):
      line(depth, "pat_variant \(loc) \(name)")
      for item in items { self.pattern(item, depth + 1) }
    case .int(let n):
      line(depth, "pat_int \(n)")
    case .string(let text):
      line(depth, "pat_string \(escaped(text))")
    case .bool(let b):
      line(depth, "pat_bool \(b)")
    case .tuple(let items, let loc):
      line(depth, "pat_tuple \(loc)")
      for item in items { self.pattern(item, depth + 1) }
    }
  }
}
