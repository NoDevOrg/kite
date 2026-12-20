import SwiftUI

@main
struct CheckoutApp: App {
  var body: some Scene {
    WindowGroup { CheckoutView() }
      // Tall enough on macOS to show the button without scrolling.
      .defaultSize(width: 480, height: 620)
  }
}

struct CheckoutView: View {
  @State private var cart = Cart()

  var body: some View {
    Form {
      Section("Buyer") {
        Toggle("Signed in", isOn: $cart.signedIn)
        Picker("Card", selection: $cart.card) {
          Text("No card").tag(KiteCard?.none)
          Text("Valid").tag(KiteCard?.some(.cardValid))
          Text("Expired").tag(KiteCard?.some(.cardExpired))
        }
      }
      Section("Cart") {
        ForEach($cart.lines, id: \.name) { $line in
          Stepper("\(line.name): \(line.quantity)", value: $line.quantity, in: 0...9)
          Picker("\(line.name) stock", selection: $line.stock) {
            Text("In stock").tag(KiteStock.inStock)
            Text("Backordered").tag(KiteStock.backordered)
            Text("Sold out").tag(KiteStock.soldOut)
          }
        }
      }
      Section {
        Text("\(cart.total.items) items, \(cart.total.waiting) backordered")
        Button(cart.button.label.text) {}
          .disabled(cart.button.disabled)
          .accessibilityIdentifier("checkout")
      }
    }
    .formStyle(.grouped)
  }
}
