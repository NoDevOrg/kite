package dev.kite.examples.checkout

import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.junit4.createAndroidComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import org.junit.Rule
import org.junit.Test

/** Changes a control on screen and reads the button. */
class CheckoutTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()

    @Test fun signingOutChangesTheButton() {
        compose.onNodeWithTag("checkout").assertTextEquals("Place order").assertIsEnabled()
        compose.onNodeWithTag("signedIn").performClick()
        compose.onNodeWithTag("checkout").assertTextEquals("Sign in to check out").assertIsEnabled()
    }
}
