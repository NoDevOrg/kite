import Foundation
import Testing
@testable import Checkout

private final class BundleToken {}

/// Runs the shared cases through `Cart`, which the view reads.
@Test func sharedCases() throws {
  let url = try #require(Bundle(for: BundleToken.self).url(forResource: "cases", withExtension: "txt"))
  let rows = try String(contentsOf: url, encoding: .utf8)
    .split(separator: "\n").filter { !$0.hasPrefix("#") }
  #expect(!rows.isEmpty)
  for row in rows {
    let column = row.split(separator: " ").map(String.init)
    try #require(column.count == 9, "unreadable row: \(row)")
    var cart = Cart()
    cart.signedIn = column[1] == "true"
    if column[2] == "none" {
      cart.card = nil
    } else {
      let named: KiteCard = try #require(card(column[2]))
      cart.card = named
    }
    cart.lines = column[3] == "-" ? [] : try column[3].split(separator: ",").map { line in
      let part = line.split(separator: ":").map(String.init)
      return Cart.Line(
        name: "", quantity: try #require(Int(part[0])), stock: try #require(stock(part[1])))
    }
    let total = cart.total, button = cart.button
    let got = [total.items, total.waiting].map(String.init)
      + [String(total.blocked), String(describing: button.label), String(button.disabled)]
    #expect(got == Array(column[4...]), "case \(column[0])")
  }
  print("ran \(rows.count) shared cases")
}

private func card(_ name: String) -> KiteCard? {
  [KiteCard.cardValid, .cardExpired].first { String(describing: $0) == name }
}

private func stock(_ name: String) -> KiteStock? {
  [KiteStock.inStock, .backordered, .soldOut].first { String(describing: $0) == name }
}
