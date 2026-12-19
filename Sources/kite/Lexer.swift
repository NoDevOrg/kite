struct Loc: CustomStringConvertible {
  let line: Int
  let col: Int
  var description: String { "\(line):\(col)" }
}

struct KiteError: Error {
  let message: String
  let loc: Loc
}

struct Token {
  enum Kind { case ident, typeName, int, string, symbol, eof }
  let kind: Kind
  let text: String
  /// Byte offsets into the source, used to write snapshots back into the file.
  let start: Int
  let end: Int
  let loc: Loc
}

// `+=` and friends are lexed only so the parser can say kite doesn't have them.
private let twoCharSymbols: Set<String> = ["->", "==", "!=", "<=", ">=", "&&", "||", "+=", "-=", "*="]
private let oneCharSymbols: Set<Character> = [
  "{", "}", "(", ")", "[", "]", ",", ":", ".", "+", "-", "*", "/", "%", "<", ">", "!", "=", "?",
]

func lex(_ src: [UInt8]) throws -> [Token] {
  var tokens: [Token] = []
  var i = 0
  var line = 1
  var lineStart = 0

  func char(_ at: Int) -> Character {
    at < src.count ? Character(Unicode.Scalar(src[at])) : "\0"
  }

  while i < src.count {
    let c = char(i)
    let start = i
    let loc = Loc(line: line, col: i - lineStart + 1)
    if c == "\n" {
      i += 1
      line += 1
      lineStart = i
      continue
    }
    if c == " " || c == "\t" || c == "\r" {
      i += 1
      continue
    }
    if c == "/" && char(i + 1) == "/" {
      while i < src.count && char(i) != "\n" { i += 1 }
      continue
    }

    let kind: Token.Kind
    let text: String
    if c.isASCII && (c.isLetter || c == "_") {
      while i < src.count, char(i).isASCII, char(i).isLetter || char(i).isNumber || char(i) == "_" {
        i += 1
      }
      text = String(decoding: src[start..<i], as: UTF8.self)
      kind = c.isUppercase ? .typeName : .ident
    } else if c.isASCII && c.isNumber {
      while i < src.count, char(i).isASCII, char(i).isNumber { i += 1 }
      text = String(decoding: src[start..<i], as: UTF8.self)
      kind = .int
    } else if c == "\"" {
      i += 1
      var bytes: [UInt8] = []
      while true {
        guard i < src.count, char(i) != "\n" else {
          throw KiteError(message: "unterminated string", loc: loc)
        }
        let b = char(i)
        if b == "\"" {
          i += 1
          break
        }
        if b == "\\" {
          switch char(i + 1) {
          case "n": bytes.append(10)
          case "t": bytes.append(9)
          case "\"": bytes.append(34)
          case "\\": bytes.append(92)
          default:
            throw KiteError(
              message: "unknown escape \\\(char(i + 1))", loc: Loc(line: line, col: i - lineStart + 1))
          }
          i += 2
        } else {
          bytes.append(src[i])
          i += 1
        }
      }
      text = String(decoding: bytes, as: UTF8.self)
      kind = .string
    } else {
      let pair = String([c, char(i + 1)])
      if twoCharSymbols.contains(pair) {
        i += 2
        text = pair
      } else if oneCharSymbols.contains(c) {
        i += 1
        text = String(c)
      } else {
        throw KiteError(message: "unexpected character '\(c)'", loc: loc)
      }
      kind = .symbol
    }
    tokens.append(Token(kind: kind, text: text, start: start, end: i, loc: loc))
  }
  tokens.append(
    Token(
      kind: .eof, text: "end of file", start: src.count, end: src.count,
      loc: Loc(line: line, col: i - lineStart + 1)))
  return tokens
}
