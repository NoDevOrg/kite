import XCTest

/// Changes a control on screen and reads the button.
@MainActor
final class CheckoutUITests: XCTestCase {
  func testSigningOutChangesTheButton() {
    let app = XCUIApplication()
    app.launch()
    let button = app.buttons["checkout"]
    scroll(app, to: button)
    XCTAssertEqual(button.label, "Place order")
    XCTAssertTrue(button.isEnabled)
    attach(app, "ready")

    app.swipeDown()
    // The row is one element, and only the switch at its trailing edge reacts.
    app.switches["Signed in"].coordinate(withNormalizedOffset: CGVector(dx: 0.93, dy: 0.5)).tap()
    scroll(app, to: button)
    XCTAssertEqual(button.label, "Sign in to check out")
    XCTAssertTrue(button.isEnabled)
    attach(app, "signed out")
  }

  private func scroll(_ app: XCUIApplication, to element: XCUIElement) {
    for _ in 0..<5 where !element.exists || !element.isHittable { app.swipeUp() }
  }

  private func attach(_ app: XCUIApplication, _ name: String) {
    let shot = XCTAttachment(screenshot: app.screenshot())
    shot.name = name
    shot.lifetime = .keepAlways
    add(shot)
  }
}
