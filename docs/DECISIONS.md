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
