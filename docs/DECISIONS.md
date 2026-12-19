# Decisions log

Short records of choices made where the docs were silent or ambiguous. Newest at the bottom.

## Phase 0 (core skeleton)

- **Skeleton modules for core services.** `Container` needs `Menu`, `MessageBudget`, `OrderService` and
  `ConversationEngine`, so phase 0 ships them (plus `cart`, `text`, `render_text`, `validators`, `clock`)
  with the final signatures and `NotImplementedError` bodies. Other workstreams can import every
  core name from day one; `feature/core` fills the bodies without changing signatures.
- **Extra settings** not listed in ARCHITECTURE §10: `LOG_DIR` (default `data/logs`) and `TICKETS_DIR`
  (default `data/tickets`), so tests and the CLI can redirect all runtime files to a temp folder.
- **UTC datetimes.** SQLite drops tz info, so models use a `UTCDateTime` type decorator that stores
  naive UTC and always returns aware UTC datetimes.
- **requirements.txt / requirements-dev.txt** mirror `pyproject.toml` for people who prefer plain pip.
- **Placeholder menu** in phase 0 (3 items) so the app starts; the full sample menu comes with `feature/core`.

## Core workstream

- **Typed numbers in `CHOOSE_QTY` are quantities**, not option indexes (otherwise typing `3` in cart-edit
  mode would hit the third button, *Remove*). Everywhere else a bare `1`..`10` picks an option first.
- **Unknown text in `IDLE`** shows the greeting (no "Sorry"), since it is usually a first contact.
- **New checkout with a dangling unpaid order** (customer went back to the menu while awaiting payment):
  the old order is cancelled (`notify=False`) and the customer is told the new order replaces it. Claimed
  Fonepay orders are left for staff. A late payment for the cancelled order raises the usual
  `DOUBLE PAYMENT - refund` alert.
- **Adding items by text while `AWAITING_PAYMENT`** is refused with a reminder (finish paying or type
  *cancel*); browsing via *menu* is still allowed.
- **`cancel` with a non-empty cart** clears the cart (even if an older order is confirmed); the hand-off
  reply ("already confirmed, please call …") is used when the cart is empty and the latest order is
  confirmed / preparing / ready / out for delivery.
- **Online payment after a COD confirmation** is accepted as `paid` and flags
  `payment_alert = "PAID ONLINE - do not collect cash"`.
- **Delivered COD orders** switch `payment_status` to `paid` with `paid_ref = "cash"`.
- **`today_stats`** counts orders created today that were confirmed and not cancelled (unpaid orders are
  not revenue).
- **`OrderService.methods_provider`**: the payment options sent after a failed payment come from
  `PaymentService.available_methods`; the container wires this attribute after building payments
  (constructor signature unchanged).
- **Engine rule check** (`check_messages`): violations raise in `APP_ENV=dev` (and tests), are logged in
  prod. Builders clip titles to 20 and descriptions to 72 characters.
- **Edit cart** lists at most 9 lines + *Back* (a cart can hold 15 lines); the prompt says "showing 9 of N".
- **`OPEN_HOURS` with equal start and end** (e.g. `00:00-00:00`) means open 24 hours.
- **Sample menu** has 5 categories / 26 items. Momo variants fit the 9-per-category limit: chicken, buff
  and veg steam; chicken and veg fried; chicken and buff jhol; chicken and buff C-momo.
- **Tests** run with `--import-mode=importlib` and the repo root on `pythonpath`, so test files in
  different folders may share a basename and can import `tests.conftest` constants.

## Payments-kitchen workstream

- **One path for provider answers.** `PaymentServiceImpl.apply_check(payment, check)` is used by the
  eSewa success/failure routes, the Khalti return route and the reconcile job. `completed` counts only
  when the provider amount equals the **DB order total** (Decimal parsing, whole rupees; Khalti paisa
  / 100). A verified payments row is never downgraded, and a failed/cancelled/expired attempt calls
  `mark_payment_failed` only once (on the row's first transition to a final status).
- **Amount mismatch** (`completed` but a different amount) marks the attempt failed and sets
  `orders.payment_alert = "AMOUNT MISMATCH - check payment"` through `app/payments/store.py`
  (a direct write of that one column, since `OrderService` has no generic alert setter).
- **Abandoned attempts are expired quietly.** Attempts older than 45 minutes whose final check is
  still pending/unknown become `expired` with `notify=False`; the customer then gets exactly one
  message when the order times out (`expire_unpaid`). Saves WhatsApp messages.
- **Fonepay rows are never polled or expired** by reconcile (manual method); staff confirm/reject
  closes the row (`completed` / `failed`).
- **eSewa attempts**: every opening of the pay link creates a new `transaction_uuid`
  (`{order_ref}-{n}`), because eSewa rejects a reused uuid. Older attempts that later complete still
  mark the order paid (`mark_paid` accepts any ref); failures of non-latest attempts are ignored.
- **eSewa response decoding** tolerates `+` turned into a space, missing padding and URL-safe base64;
  the signature must cover at least `transaction_uuid`, `total_amount`, `product_code` and `status`.
- **eSewa status mapping**: `COMPLETE` paid; `PENDING`/`AMBIGUOUS` pending; `NOT_FOUND` unknown;
  `CANCELED` cancelled; refunds failed. The failure URL with a valid token treats anything except
  `COMPLETE`/`PENDING` as cancelled.
- **Khalti**: `Pending`/`Initiated` pending, `Refunded`/`Partially Refunded` failed, `Expired`
  expired, `User canceled` cancelled; a session is reused while it has more than 2 minutes left.
  The stored `payment_url`/`expires_at` are merged with later lookup bodies in `raw_json`.
- **Pay-link secret in dev**: when `APP_SECRET_KEY` is empty (dev only; prod refuses to start) a
  fixed dev string signs links so local testing works.
- **Kitchen login is HTTP Basic auth** (the browser's own password prompt), as fixed in
  ARCHITECTURE §9; no session cookies, so no extra login page or cookie CSRF surface.
- **CSS is inline in the templates** (`base.html` tokens + one `<style>` block per page) instead of
  `app/static/kitchen.css`: no extra request, nothing external, works offline. The only script is a
  tiny inline confirm() for Cancel / Confirm payment / Payment not found.
- **Board design**: Nepali-flag blue header, steel-grey counter background, each column a "rail" in
  its status colour with tickets hanging from it (perforated top edge). The daily order number
  (`007`) is printed large because that is what staff call out; the age pill turns red and the card
  gets a red edge after 30 minutes. Column min width 236 px fits 5 columns on a 1280 px tablet; on
  phones the columns stack.
- **Header probes are cached** (printer check 30 s, LLM health 60 s) so the 10-second auto-refresh
  never opens a printer socket or calls the model every time.
- **Printer check for `system`** looks for `lp`, then `lpr`; Windows uses `os.startfile(...,
  "print")` once per copy and reports "best-effort".
- **Excel formula escaping** also covers values starting with a tab or carriage return (OWASP CSV
  injection list) in addition to `= + - @`.
- **Export** includes every order confirmed in the Kathmandu month (by `confirmed_at`), sorted by
  confirmation time, and overwrites the previous export file.
- **Reprint with `PRINTER_BACKEND=none`** shows a flash error and leaves `print_error` empty, so the
  board does not show a permanent red banner for a deliberate setting.
- **Core test touched**: `tests/core/test_orders.py::test_mark_payment_failed_moves_to_choose_payment`
  now expects the options from the real payment service instead of the COD-only stub.

## Core QA pass

- **Quantities must be plain numbers.** `-3`, `+3`, `3-`, `#3` at the quantity prompt re-ask for a number
  instead of being read as `3` (so `-1` in cart-edit mode no longer sets the line to 1).
- **Capped adds say so.** When an add would pass `MAX_QTY` (20) the reply states the line total
  ("You now have 20 x ... (max 20 per item)") instead of "Added N x ...".
- **`cancel` after a Fonepay "I have paid"** does not cancel the order: the money may have been sent, so
  staff verify it (as expiry already does) and the customer is told to call the kitchen to cancel.
- **Staff cancel of an order paid online** sets `payment_alert = "CANCELLED AFTER PAYMENT - refund"` and logs
  at ERROR. Cash orders (`paid_ref = "cash"`) are unaffected.
- **`change` / `change payment` on the Confirm Order screen** goes back to the payment choice instead of
  being saved as the order note. Other free text there is still the note (IMPLEMENTATION_PLAN §core).
- **Command words are not names.** At the name prompt, replies such as *checkout*, *hello*, *yes*, *ok*
  get the invalid-name hint.

## Payments-kitchen QA pass

- **Kitchen pages use referrer policy `same-origin`.** Under `no-referrer` browsers send
  `Origin: null` on form POSTs, which the CSRF guard rejects; public `/pay` pages keep `no-referrer`.
- **Board and order pages cannot be framed** (`X-Frame-Options: DENY`, `frame-ancestors 'none'`):
  a framed board posts with its own Origin, so the Origin check alone does not stop clickjacking.
- **Tablet breakpoint** (701-1180 px): narrower lanes so all five fit on a 1024 px tablet.
- **A failed attempt only fails the order while the order still uses that method.** Fonepay reuses
  its first payments row, so the latest-row guard alone let an abandoned eSewa attempt fail a
  claimed Fonepay order.
- **eSewa failure URL**: only `NOT_FOUND` or a definite failure closes the attempt; a timeout or
  HTTP error leaves it open for reconcile.
- **Provider-pending payments** (eSewa `PENDING`/`AMBIGUOUS`, Khalti `Pending`) are polled for up to
  3 hours, then closed with `PAYMENT UNCLEAR - check provider app`. Khalti `Initiated` still expires
  at 45 minutes.
- **Fonepay is offered only when `FONEPAY_QR_IMAGE` exists.** Test settings create a placeholder.
- **No test-mode wallets in prod**: with `APP_ENV=prod`, eSewa/Khalti are hidden unless their
  `*_ENV=live` (sandbox credentials are public).
- **Fonepay confirm/reject act only while the order waits for Fonepay**; confirm also works after a
  reject (to undo a wrong "not found"); a second reject is refused (no repeated message).
- **Alerts on finished orders** link to the order page, which has Clear alert / Reprint.
