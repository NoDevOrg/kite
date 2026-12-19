/// `kite dump-tokens`: prints what the parser gets from the lexer, one token per line. It is the
/// reference for compiler/lexer.kite, which has to print the same bytes.
///
///     <line>:<col> <start>..<end> <kind> <text>
func dumpTokens(_ path: String) -> Bool {
  do {
    var out = ""
    for token in try lex(readSource(path)) {
      out += "\(token.loc) \(token.start)..\(token.end) \(token.kind.dumpName) \(escaped(token.text))\n"
    }
    print(out, terminator: "")
    return true
  } catch let error as KiteError {
    printDiagnostics([Diagnostic(loc: error.loc, message: error.message)], path: path, json: false)
  } catch {
    print("\(path): \(error)")
  }
  return false
}

extension Token.Kind {
  fileprivate var dumpName: String {
    switch self {
    case .ident: return "ident"
    case .typeName: return "type"
    case .int: return "int"
    case .string: return "string"
    case .symbol: return "symbol"
    case .eof: return "eof"
    }
  }
}

/// Printable ASCII as it is, and a backslash or any other byte as `\x` and two hex digits, so a
/// token's text stays on its line.
private func escaped(_ text: String) -> String {
  let digits = Array("0123456789abcdef")
  var out = ""
  for byte in text.utf8 {
    if (32...126).contains(byte) && byte != 92 {
      out.unicodeScalars.append(Unicode.Scalar(byte))
    } else {
      out += "\\x"
      out.append(digits[Int(byte / 16)])
      out.append(digits[Int(byte % 16)])
    }
  }
  return out
}
