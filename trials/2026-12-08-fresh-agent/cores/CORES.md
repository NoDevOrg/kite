# Two app cores to write in kite

Write two files, `cart.kite` and `search.kite`. Each is one app core: a `fn initial() -> State`, a `fn update(state: State, action: Action) -> Next<State, Action>`, and the other functions named below. Helper functions and extra types are fine. Add your own tests to each file.

Hidden tests are appended to each file. They build values with the declarations given here, drive the core with `start(initial())`, `app.send`, `app.expect_effect` and `app.respond`, and compare states with `==`. Declare the types and enums exactly as written, with the same names, field order and case order.

"Ignored" below means `update` returns the state unchanged and asks for no effect.

## 1. `cart.kite`: a shopping cart

```
type Item { sku: String, price: Int, qty: Int }        // price in cents
type Coupon { code: String, percent: Int }
type Order { items: List<Item>, total: Int }
enum Status { editing, checking_coupon, placing, placed(Int) }
type State { items: List<Item>, coupon: Option<Coupon>, status: Status, error: Option<String> }
enum Action {
  add(sku: String, price: Int)
  set_qty(sku: String, qty: Int)
  apply_coupon(code: String)
  coupon_checked(Result<Coupon, HttpError>)
  checkout
  ordered(Result<Int, HttpError>)
}
```

`initial()` is an empty cart: no items, no coupon, status `editing`, no error.

`total(state: State) -> Int` is the sum of `price * qty` over the items. With a coupon, subtract `subtotal * percent / 100`, using kite's truncating division.

The four user actions, `add`, `set_qty`, `apply_coupon` and `checkout`, are ignored unless the status is `editing`.

- `add(sku, price)`: if the cart already has that sku, add 1 to its `qty` and keep its existing price. Otherwise append a new item with `qty` 1.
- `set_qty(sku, qty)`: set that item's `qty`. A `qty` of 0 or less removes the item. An unknown sku is ignored.
- `apply_coupon(code)`: an empty code is ignored. Otherwise the status becomes `checking_coupon` and the core asks for `http.get("/coupons/" + code)`, with the answer delivered as `coupon_checked`.
- `coupon_checked(ok(coupon))`: store the coupon, set the status to `editing`, clear the error.
- `coupon_checked(err(e))`: keep whatever coupon was there, set the status to `editing`, set the error to `e.message`.
- `checkout`: ignored when the cart is empty. Otherwise the status becomes `placing` and the core asks for `http.post("/orders", Order { items: <the items>, total: <total(state)> })`, with the answer delivered as `ordered`.
- `ordered(ok(id))`: the status becomes `placed(id)`, and the items and coupon are cleared.
- `ordered(err(e))`: the status becomes `editing`, the error becomes `e.message`, and the cart is kept.

## 2. `search.kite`: search with paging

```
type Page { query: String, page: Int, items: List<String>, has_more: Bool }
type State { query: String, items: List<String>, page: Int, has_more: Bool, loading: Bool, error: Option<String> }
enum Action {
  typed(text: String)
  load_more
  received(Result<Page, HttpError>)
}
```

`initial()` has an empty query, no items, `page` 0, `has_more` false, `loading` false and no error. `page` is the number of the last page loaded.

- `typed(text)`: if `text` equals the current query, it's ignored. If `text` is empty, the state resets to `initial()` with no effect. Otherwise the state becomes `initial()` with `query` set to `text` and `loading` true, and the core asks for `http.get("/search?q=" + text + "&page=1")`, with the answer delivered as `received`.
- `load_more`: ignored unless `has_more` is true and `loading` is false. Otherwise `loading` becomes true, the error is cleared, and the core asks for the next page: `"/search?q=" + query + "&page=" + (page + 1)`.
- `received(ok(p))`: ignored if `p.query` isn't the current query or `p.page` isn't `page + 1`; that response is stale. Otherwise append `p.items` to `items`, set `page` and `has_more` from `p`, and set `loading` false.
- `received(err(e))`: `loading` becomes false and the error becomes `e.message`. Everything else is kept.

`visible(state: State) -> List<String>` is `items` with repeats removed, keeping the first occurrence of each, in order. Pages can overlap, so `items` itself keeps the repeats.
