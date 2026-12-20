/// The cart on screen, and the compiled rule that decides its button.
struct Cart {
  struct Line {
    let name: String
    var quantity: Int
    var stock: KiteStock
  }

  static let limit: Int64 = 10

  var signedIn = true
  var card: KiteCard? = .cardValid
  var lines = [
    Line(name: "Mug", quantity: 2, stock: .inStock),
    Line(name: "Poster", quantity: 1, stock: .backordered),
    Line(name: "T-shirt", quantity: 0, stock: .soldOut),
  ]

  /// A line with no items isn't in the cart.
  var total: KiteSummary {
    call_summary(lines.filter { $0.quantity > 0 }.map {
      KiteLine(quantity: Int64($0.quantity), stock: $0.stock)
    })
  }

  var button: KiteButton {
    let total = total
    return call_checkout_button(KiteCheckout(
      buyer: KiteBuyer(signedIn: signedIn, card: card),
      items: total.items, blocked: total.blocked, limit: Self.limit))
  }
}

extension KiteLabel {
  var text: String {
    switch self {
    case .signIn: "Sign in to check out"
    case .addItems: "Add an item"
    case .removeSoldOut: "Remove sold-out items"
    case .overLimit: "Over the 10-item limit"
    case .addCard: "Add a card"
    case .updateCard: "Update your card"
    case .placeOrder: "Place order"
    }
  }
}
