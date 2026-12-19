package dev.kite.examples.checkout

import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith

/** Runs the shared cases through Cart, which the screen reads. */
@RunWith(AndroidJUnit4::class)
class CartTest {
    @Test fun sharedCases() {
        val rows = InstrumentationRegistry.getInstrumentation().context.assets.open("cases.txt")
            .bufferedReader().readLines().filter { it.isNotEmpty() && !it.startsWith("#") }
        assertTrue("cases.txt has no rows", rows.isNotEmpty())
        val got = rows.map { row ->
            val (name, signedIn, card, lines) = row.split(" ")
            val cart = Cart(
                signedIn = signedIn.toBooleanStrict(),
                card = if (card == "none") null else Card.valueOf(card),
                lines = if (lines == "-") emptyList() else lines.split(",").map {
                    val (quantity, stock) = it.split(":")
                    Line("", quantity.toInt(), Stock.valueOf(stock))
                },
            )
            val total = cart.total
            val button = cart.button
            "$name $signedIn $card $lines ${total.items} ${total.waiting} ${total.blocked} ${button.label} ${button.disabled}"
        }
        assertEquals(rows.joinToString("\n"), got.joinToString("\n"))
        Log.i("CartTest", "ran ${rows.size} shared cases")
    }
}
