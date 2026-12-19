package dev.kite.examples.checkout

// The names match the cases in rules.kite. Their order here doesn't matter.
enum class Stock { inStock, backordered, soldOut }
enum class Card { cardValid, cardExpired }
enum class Label { signIn, addItems, removeSoldOut, overLimit, addCard, updateCard, placeOrder }

/** The native functions in rules_jni.c. Enums cross as the tags the compiled rule uses. */
object Rules {
    init { System.loadLibrary("checkout") }

    external fun caseNames(enumName: String): Array<String>
    external fun summary(quantities: LongArray, stocks: IntArray): LongArray
    external fun checkoutButton(
        signedIn: Boolean, cardAbsent: Boolean, card: Int, items: Long, blocked: Boolean, limit: Long,
    ): IntArray

    private val stockNames = caseNames("Stock")
    private val cardNames = caseNames("Card")
    private val labelNames = caseNames("Label")

    fun tag(stock: Stock): Int = tag(stockNames, stock)
    fun tag(card: Card): Int = tag(cardNames, card)
    fun label(tag: Int): Label = Label.valueOf(labelNames[tag])

    private fun tag(names: Array<String>, case: Enum<*>): Int =
        names.indexOf(case.name).also { check(it >= 0) { "the rule has no case named ${case.name}" } }
}
