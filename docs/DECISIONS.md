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

## meta-channels

- **Default model is `qwen2.5:1.5b`, not `qwen2.5:3b`.** The 3B Qwen 2.5 weights use the Qwen Research
  Licence (non-commercial); 1.5B and 7B are Apache-2.0. Changed the default in `app/config.py` and
  `.env.example` (core files, one line each); `docs/AI_SETUP.md` lists commercially usable options.
  ARCHITECTURE §3/§7/§10 now state `qwen2.5:1.5b` as well.
- **WhatsApp `url_button` + options = one call.** A `cta_url` message cannot carry reply buttons, so when a
  message has both, the link goes into the body text (clickable on WhatsApp) and the options are sent as
  buttons/list: 1 billable message instead of 2. A `url_button` alone still uses `cta_url`.
- **WhatsApp image + options**: image without caption, then the buttons with the text (2 calls, as
  designed). Image without options: one call with the text as caption.
- **WhatsApp duplicate titles** after truncation get a ` 2`, ` 3` suffix (the API rejects duplicates).
- **Ignored inbound events that would otherwise cost a reply**: WhatsApp `reaction`/`system`, Messenger
  and Instagram reactions, reads, deliveries, echoes, Instagram story mentions/shares/reels. Stickers
  (e.g. Messenger thumbs-up) are `unsupported`, never `media`, so they cannot mark a Fonepay order as paid.
- **Messenger `url_button` with text over 640 chars**: full text first, then the button template with a
  short line (2 free calls). Quick replies always ride on the last body.
- **Instagram payment link** is appended to the text after cutting the text so the URL is never truncated
  (1,000-byte limit).
- **Webhook adapters when the notifier is a stub** (tests, CLI): `app/web/webhooks.adapters_for` builds and
  caches a set of adapters on the container, so parsing works with `LoggingNotifier`.
- **Graph send retries**: once on 500/502/503/504, timeouts and network errors (1 s); 4xx is logged with
  Meta's error code and not retried. A failed body stops the rest of that message and of the batch, so the
  customer never sees replies out of order. Every API call is one `outbound_log` row via `budget.record`
  (read receipts are not recorded).
- **`WHATSAPP_HARD_STOP=true`** refuses WhatsApp sends once the month's billable count reaches
  `WHATSAPP_MONTHLY_FREE`; default false (lean mode only).
- **Handshake with an empty `META_VERIFY_TOKEN`** is refused (403); a disabled channel answers 404 on both
  routes, and Meta's dashboard verification therefore requires the channel to be enabled first.
- **Empty app secret** rejects every POST (403) even in dev; `scripts/simulate_webhook.py` signs with
  the configured secret.
- **Keyword NLU**: a question without an explicit quantity ("is tea available?") is never an order
  (`show_menu` instead); a bare dish family ("2 plate momo") shows the menu rather than guessing a variant;
  quantities outside 1–20 are ignored; `chha`/`sat` are not number words (they are common Nepali/English
  words).
- **LLM NLU**: very short texts (≤ 2 words) that keywords understand skip the model. A model answer of
  `unknown` defers to a keyword hit. `add_items` without a valid code and `faq` without an answer count as
  failures (keyword fallback). Sentences in FAQ answers that mention a price are removed. Customer text in
  the prompt is wrapped in `<msg>` with angle brackets neutralised. An `asyncio.wait_for` cap of
  `LLM_TIMEOUT_SECONDS + 1` protects against servers that ignore the HTTP timeout.
- **`docs/AI_SETUP.md`** added (not in the plan's layout) for the owner's Ollama / free-provider setup;
  `docs/DEPLOYMENT.md` can link to it.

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

## meta-channels QA pass

- **Phone numbers starting 96 are valid.** Nepali mobiles match `9[678]\d{8}` (Smart Cell uses 961/962);
  `+977`/`977`/`00977`/`0` prefixes are still stripped. Log masking covers
  96x numbers too.
- **Engine failure opens the reply window.** When the engine crashes, the inbound time is still recorded,
  so a brand-new customer (or one returning after 24 h) receives the apology instead of being blocked by
  the 24 h window check.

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

## Deploy workstream

- **One start command everywhere**: `python -m scripts.serve` reads `APP_HOST`/`APP_PORT` from `.env`,
  changes to the project folder (relative `data/...` paths) and always runs **one** uvicorn worker.
  `make run`, `scripts/run.sh`, `scripts/run.ps1`, launchd, systemd, Task Scheduler and Docker all use it.
- **Setup fills only blank secrets** (`APP_SECRET_KEY`, `META_VERIFY_TOKEN`, `KITCHEN_PASSWORD`) in `.env`
  with random values and never changes a typed value.
- **Demo data only in a new database.** Setup seeds 12 demo orders when no database exists;
  `make reset-db` (backup first, live Excel/ticket files moved into the backup) empties it before going
  live, and the doctor reports demo customers as WARN in dev and FAIL in prod.
- **Doctor severities**: Ollama down or model not pulled is WARN (keyword fallback keeps working);
  an enabled channel with a missing token, an unusable database/Excel folder or an invalid menu is FAIL;
  a non-https `PUBLIC_BASE_URL` is WARN in dev and FAIL in prod.
- **systemd units have no `EnvironmentFile`**: the app reads `.env` itself, and systemd's parser treats
  quotes and backslashes differently from python-dotenv.
- **Windows tasks wrap the command in a restart loop** (`deploy/windows/keep-running.ps1`): Task
  Scheduler's restart-on-failure does not restart a program that simply exits.
- **Daily backup** is a third LaunchAgent on macOS (23:50); Linux uses a documented cron line.
- **Staff guide is `docs/USER_GUIDE.md`** (the plan called it `KITCHEN_GUIDE.md`); `docs/OWNER_CHECKLIST.md`
  added as the owner's single entry point.
- **Messenger/Instagram strip `*bold*` markers** (`strip_bold` in `app/channels/base.py`): only pairs that
  hug non-space text on one line are removed, so `2 * 3` and lone asterisks survive. WhatsApp keeps them.
- **Docs check**: `scripts/check_docs.py` verifies relative links and `#anchors` (GitHub slug rules) and
  that README links to every Markdown file; it runs in CI and in the test suite.
- **No order timeout while a payment is in progress** (release QA): `expire_unpaid` skips orders with
  an open eSewa/Khalti attempt younger than 45 minutes, or one the provider still reports
  `PENDING`/`AMBIGUOUS` within the 3-hour grace. They expire on the first reconcile run after the
  attempt is closed, so a slow wallet payment is confirmed instead of raising a refund alert.
- **Link previews never start a payment** (release QA): `/pay/{esewa,khalti}/start` answers known
  preview fetchers (`facebookexternalhit`, `meta-externalagent`, `WhatsApp/`, Telegram, Slack ...)
  with a neutral page and creates no attempt and no Khalti session. In-app browsers are not matched.

## WhatsApp web bridge

- **Provider setting, not a new channel.** `WHATSAPP_PROVIDER=cloud_api|web_bridge` swaps the adapter
  behind `Channel.WHATSAPP` (`build_adapters`). The engine's WhatsApp features ("Use this number",
  `NOTIFY_STATUSES_WHATSAPP`, kitchen labels) keep working, and customers keep the same id (phone
  digits, as the Cloud API's `wa_id`), so saved details survive a switch in either direction. A
  separate `Channel` value would have needed changes in every per-channel table for no gain.
- **Free means unmetered.** `Settings.whatsapp_metered` is false for the bridge: no billable rows,
  no lean mode, no hard stop and no 24 hour window check in the registry. The kitchen board shows
  WhatsApp like Messenger (count only).
- **Meta's `/webhooks/whatsapp` answers 404 in bridge mode** (`ChannelAdapter.meta_webhook = False`);
  inbound arrives at `/internal/whatsapp-web/inbound`, which needs `X-Bridge-Token`, a loopback client
  address and no `CF-Connecting-IP` (the tunnel guard already hides `/internal`).
- **Message ids are prefixed `waweb.`** before the idempotency check, so they can never collide with
  Cloud API `wamid.` ids.
- **Numbered menus everywhere, except quantities.** The engine maps typed `1`..`10` to the last options
  shown, but in `CHOOSE_QTY` a typed number is a quantity. Quantity options are therefore rendered as a
  hint ("Reply with a number (1, 2 or 3), or 0 to remove") instead of numbered rows.
- **Images by app path.** `image_path` values like `/pay/fonepay/qr.png` are sent to the bridge as a URL
  path; the bridge fetches them from `CHULO_URL` (default `http://127.0.0.1:APP_PORT`), so no public
  URL is needed. Local `path` values must stay inside the repo folder.
- **Bridge reads `.env` itself** (environment variables win), like the Python app, so the LaunchAgent
  and systemd unit need no environment block. It always binds `127.0.0.1`; there is no host setting.
- **Baileys pinned exactly** (7.2.4) with a committed `package-lock.json`; the doctor and the bridge
  require Node.js 20+ (Baileys' own engine requirement).

## Customer wording and WhatsApp polish

- **Wording in `data/messages.yaml`, layout in code.** `app/core/messages.py` holds `SPEC` (every key
  and the placeholders it may use); `app/core/text.py` assembles receipts and carts from those pieces.
  The file is validated strictly at startup, by the doctor and by `seed --check-messages` (missing or
  unknown keys, unknown placeholders, `{x.attr}` / format specs, button labels over 20 characters).
  **Reload menu** on the board reloads it too and keeps the old wording when the new file is invalid.
  A module-level catalog (`messages.install`) keeps the many `text.*` call sites unchanged.
- **0 = back.** The web bridge numbers Back as `0` and the other options `1..9`; the engine maps a typed
  `0` to `NAV:back` when that option was shown, otherwise to the category menu. Quantities keep `0` as a
  number (remove). Typed `10` still selects Back, so old habits keep working.
- **Descriptions on a second line** in bridge menus: one-line rows wrapped badly on phones.
- **Receipts drop the payment-status line** and say the payment once, in words ("please keep Rs 590
  ready for the rider" / "Payment received: Rs 1,060 by eSewa").
- **Returning customers** get three choices: same address, new address (keeps name and phone), or
  change name/phone.
- **Handoff on the board.** `handoff_since` is stored next to `handoff_until` in the session context;
  `repo.active_handoffs` scans sessions whose context mentions a handoff (a handful at most), so no
  migration was needed. **Bot back on** removes both keys. The template change is one small block in
  the existing alerts area.
- **Golden transcripts** (`tests/fixtures/transcripts/`) record two whole bridge orders; a wording
  change shows as a readable diff and is refreshed with `UPDATE_GOLDEN=1`.
