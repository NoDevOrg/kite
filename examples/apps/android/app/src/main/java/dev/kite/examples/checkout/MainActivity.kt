package dev.kite.examples.checkout

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent {
            MaterialTheme(if (isSystemInDarkTheme()) darkColorScheme() else lightColorScheme()) {
                Surface(Modifier.fillMaxSize()) { Checkout() }
            }
        }
    }
}

private val Label.text: String
    get() = when (this) {
        Label.signIn -> "Sign in to check out"
        Label.addItems -> "Add an item"
        Label.removeSoldOut -> "Remove sold-out items"
        Label.overLimit -> "Over the 10-item limit"
        Label.addCard -> "Add a card"
        Label.updateCard -> "Update your card"
        Label.placeOrder -> "Place order"
    }

private val Card?.text: String
    get() = when (this) {
        null -> "No card"
        Card.cardValid -> "Valid"
        Card.cardExpired -> "Expired"
    }

private val Stock.text: String
    get() = when (this) {
        Stock.inStock -> "In stock"
        Stock.backordered -> "Backordered"
        Stock.soldOut -> "Sold out"
    }

private fun <T> List<T>.after(item: T): T = this[(indexOf(item) + 1) % size]

@Composable
fun Checkout() {
    var cart by remember { mutableStateOf(Cart()) }
    fun change(index: Int, line: Line) {
        cart = cart.copy(lines = cart.lines.mapIndexed { i, old -> if (i == index) line else old })
    }
    Column(
        Modifier.safeDrawingPadding().verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Text("Checkout", style = MaterialTheme.typography.headlineMedium)
        ControlRow("Signed in") {
            Switch(cart.signedIn, { cart = cart.copy(signedIn = it) }, Modifier.testTag("signedIn"))
        }
        ControlRow("Card") {
            // Each tap moves to the next choice.
            TextButton({ cart = cart.copy(card = (listOf(null) + Card.entries).after(cart.card)) }) {
                Text(cart.card.text)
            }
        }
        cart.lines.forEachIndexed { index, line ->
            ControlRow(line.name) {
                TextButton({ change(index, line.copy(quantity = line.quantity - 1)) }, enabled = line.quantity > 0) { Text("-") }
                Text("${line.quantity}")
                TextButton({ change(index, line.copy(quantity = line.quantity + 1)) }, enabled = line.quantity < 9) { Text("+") }
                TextButton({ change(index, line.copy(stock = Stock.entries.after(line.stock))) }) { Text(line.stock.text) }
            }
        }
        val total = cart.total
        val button = cart.button
        Text("${total.items} items, ${total.waiting} backordered")
        Button({}, Modifier.fillMaxWidth().testTag("checkout"), enabled = !button.disabled) { Text(button.label.text) }
    }
}

@Composable
private fun ControlRow(title: String, controls: @Composable () -> Unit) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text(title, Modifier.weight(1f))
        controls()
    }
}
