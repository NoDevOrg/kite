package dev.kite.examples.checkout

data class Line(val name: String, val quantity: Int, val stock: Stock)
data class Total(val items: Long, val waiting: Long, val blocked: Boolean)
data class Button(val label: Label, val disabled: Boolean)

/** The cart on screen, and the compiled rule that decides its button. */
data class Cart(
    val signedIn: Boolean = true,
    val card: Card? = Card.cardValid,
    val lines: List<Line> = listOf(
        Line("Mug", 2, Stock.inStock),
        Line("Poster", 1, Stock.backordered),
        Line("T-shirt", 0, Stock.soldOut),
    ),
) {
    val total: Total
        get() {
            // A line with no items isn't in the cart.
            val filled = lines.filter { it.quantity > 0 }
            val (items, waiting, blocked) = Rules.summary(
                LongArray(filled.size) { filled[it].quantity.toLong() },
                IntArray(filled.size) { Rules.tag(filled[it].stock) },
            )
            return Total(items, waiting, blocked == 1L)
        }

    val button: Button
        get() {
            val total = total
            val (label, disabled) = Rules.checkoutButton(
                signedIn, card == null, card?.let(Rules::tag) ?: 0, total.items, total.blocked, LIMIT,
            )
            return Button(Rules.label(label), disabled == 1)
        }

    private companion object {
        const val LIMIT = 10L
    }
}
