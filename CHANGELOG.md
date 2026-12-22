# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- **WhatsApp page on the kitchen board** (`/kitchen/whatsapp`, linked from the WhatsApp pill): shows
  whether the QR link is connected and as which number, shows the QR to scan when not linked
  (refreshes by itself) and has a **Disconnect WhatsApp** button with a confirm step. The bridge
  gained token-protected `GET /status` and `POST /logout`.
- **Kitchen board online (optional)**: `KITCHEN_PUBLIC=true` lets `/kitchen` through the tunnel,
  only for requests that passed Cloudflare Access; the kitchen password is still asked. Ten wrong
  passwords lock a visitor out for ten minutes. `KITCHEN_PUBLIC_REQUIRE_ACCESS=false` drops the
  Access requirement (password only). Setup: docs/DEPLOYMENT.md 4.4.

### Changed

- **Store look follows the reference app more closely**: orange theme on an off-white page. Home has
  an orange top card ("Craving something?" and search), Food and Liquor tiles with solid icon squares,
  category shortcuts, round category bubbles, offer cards with a picture, a *Trending in our kitchen*
  list with + buttons and a *Log in to reorder* card. Food and Liquor pages look like a restaurant page:
  a sliding banner, category bubbles (`/shop/food?c=momo` opens one category), *All / Under Rs 500 /
  Veg / Offers* filters (Veg is new, also on `/search?f=veg`), a notice strip, a kitchen card and
  sticky category tabs. Adding a dish shows an *Added to cart · View cart* bar. On wide screens the
  store is one centred phone-width column.
- **Web store redesign** in a clean delivery-app style: white cards with soft shadows on a light
  page, one bright accent, a system sans at heavy weights. The home page opens with a top card that
  holds the greeting and the search box, then Food and Liquor tiles with badges, offer cards, round
  category pictures, *All / Under Rs 500 / Offers* filters and sideways rows of dishes with *See all*.
  The Food, Liquor and search pages list dishes as rows (text left, picture right) with a round **+**
  over the picture that turns into - 1 +. Dishes can be saved with a heart (kept on the phone). The
  *View cart* bar, cart, checkout (delivery time as two cards), tracking, orders, profile and login
  pages follow the same look; liquor cards use a dark variant. Behaviour, routes and forms are unchanged.

### Added

- **Web store** at `/` ([docs/WEB_STORE.md](docs/WEB_STORE.md)): an app-like shop for one kitchen with a
  time-of-day greeting, search that narrows as you type (with *All / Under Rs 500 / Offers* filters and
  a server fallback), **Food** and **Liquor** doors, category chips, a *Popular* row, product cards
  with photos or drawn placeholders, veg marks, sizes and an Add button that turns into + / -, a
  product sheet, a sticky *View cart* bar and a bottom tab bar (Home, Search, Cart, Orders, Profile).
  The cart is priced by the server; checkout takes address and landmark, *as soon as possible* or a
  time *later today* within opening hours, and the enabled payment methods, and places the order
  through the same order service (channel `web`): same board, ticket, Excel and payment pages.
  Signed tracking pages with a timeline that refreshes itself; WhatsApp confirmation and updates when
  WhatsApp is linked (`WHATSAPP_NOTIFY_WEB_ORDERS`, `NOTIFY_STATUSES_WEB`). Installable as a home-screen
  app (manifest, icons, a service worker that caches only the shell).
- **Offers** in `data/offers.yaml` (sample offers included): `percent_off` a category, `buy_x_get_y` on
  an item and `free_delivery_over` an amount, with optional dates. Shown as an *Offers* row and card
  badges, applied by the server with their own cart lines (one item offer per line), stored on the
  order (`discount`, `offer_note`) and shown on the ticket, board and in Excel (*Discount*, *Offer*
  columns). Reloaded with *Reload menu*. Setting `OFFERS_FILE`.
- **Liquor section**: `section: liquor` categories in `menu.yaml` (a clearly marked SAMPLE list), an 18+
  check before showing bottles, `LIQUOR_ENABLED`, `LIQUOR_HOURS`, `LIQUOR_MIN_AGE`,
  `LIQUOR_DRY_DAYS` (outside hours bottles stay visible but cannot be added), a required "I am 18+ and
  will show ID" box at checkout, **LIQUOR - CHECK ID** on the ticket, a board badge and an Excel *Age
  Check* column. The chat follows the same rules.
- **Customer login by mobile number** (optional; guests still order): `OTP_MODE=test` (default, no SMS,
  the code is `TEST_OTP_CODE` and only `TEST_LOGIN_PHONES` may log in) or `sms` through an `OtpSender` interface with
  a documented stub for Sparrow SMS / Aakash SMS. 30-day HttpOnly, SameSite=Lax login cookie, logout,
  hashed codes and tokens, 5 codes per number per hour, per-address limits and a 30-minute lock after
  5 wrong codes. Logged-in customers get a profile with name and up to 5 saved addresses, checkout
  filled in, and an *Orders* tab listing every order placed with their number with live status.
- Scheduled web orders print **DELIVER AT hh:mm** and show a *Deliver at* badge on the board; settings
  `DELIVERY_SLOT_MINUTES`, `DELIVERY_LEAD_MINUTES`.
- Doctor checks for offers (sample offers still live, skipped entries), customer login mode and the
  sample liquor list.

- **Public home page** at `/` (the tunnel address no longer shows an empty page): kitchen name and
  tagline, open or closed right now with today's order hours (Nepal time), delivery fee, free-delivery
  threshold, minimum order, delivery area, payment methods that are actually available, the full menu
  with prices and veg/non-veg marks, and a big **Order on WhatsApp** button (`wa.me` link, hidden with a
  note when `WHATSAPP_CHAT_NUMBER` is empty). Mobile first, no external files, Open Graph tags and a
  preview image so shared links look right on WhatsApp and Facebook, cached for 60 seconds.
- `/privacy` shows `PRIVACY.md` on your own domain (use it as the privacy policy URL in Meta).
- Setting `KITCHEN_TAGLINE` (one line under the kitchen name on the home page).
- **Tap-to-order page** (`/o/<personal link>`). The WhatsApp welcome and menu now start with the
  customer's own link to a phone-first menu: category tabs, + / - buttons, a docked order slip with
  the total, delivery fee, free-delivery progress and minimum order, then a checkout step with name,
  phone and address filled in for returning customers, a note and the enabled payment methods. The
  order goes through the same checkout as the chat (opening hours, minimum, confirm once, COD
  confirmed at once, eSewa/Khalti pay links, Fonepay QR), the receipt shows on the page and in the
  WhatsApp chat, and *status* / *cancel* work as usual. Customers type *link* for a fresh one.
  Links are HMAC-signed for one customer, expire after 2 hours (`WEB_ORDER_LINK_MINUTES`) and place
  at most one order; posts need the page's form key and a same-site origin, are rate limited, and
  prices always come from the menu. Works without JavaScript as a plain form. New settings
  `WEB_ORDER_ENABLED`, `WEB_ORDER_CHANNELS`, `WEB_ORDER_SECRET` (setup fills it in; empty = derived
  from `APP_SECRET_KEY`), `WEB_ORDER_LINK_MINUTES`; new `web_order_*` keys in `data/messages.yaml`.
- **Tap-to-choose polls on the WhatsApp web bridge** (`WHATSAPP_WEB_POLLS=true`, default). A choice
  of 2 to 12 options is sent as a WhatsApp poll after the message text; the customer taps an option
  and the bridge passes the tap on as that option. Typed numbers still work. The bridge has a new
  `POST /send-poll` and keeps the polls it sent (options and their secret) in `data/wa-polls.json`
  for 24 hours (`BRIDGE_POLL_TTL_HOURS`), so taps are understood after a restart. New message key
  `poll_question`.

### Changed

- The home page `/` is now the web store; WhatsApp ordering, the delivery terms, opening hours and the
  privacy policy stay one tap away. Only the store's pages, login and static files are reachable
  through the tunnel; `/kitchen` and `/internal` stay private.
- Database schema version 3: new order columns (`age_check`, `discount`, `offer_note`, `deliver_at`)
  and tables for login codes, logins and saved addresses, added automatically to older databases.

- The tunnel guard and `deploy/cloudflared/config.example.yml` also expose `/`, `/privacy` and
  `/static/og.png`; `/kitchen`, `/internal` and the rest of `/static` stay hidden. **Existing
  installs:** add the new rule to `deploy/cloudflared/config.yml` (docs/DEPLOYMENT.md, section 4.3).
- The tunnel also exposes `/o/` (the tap-to-order page). **Existing installs:** change the first
  ingress rule's path in `deploy/cloudflared/config.yml` to `^/(webhooks|pay|o)/.*`, then restart
  cloudflared.
- After updating, restart the bridge (`make bridge` or the LaunchAgent) so it can send polls. A bridge
  that was not restarted keeps getting numbered menus.
- The tunnel example (`deploy/cloudflared/config.example.yml`) now routes every web store path. **Existing
  installs:** copy its two new store rules into `deploy/cloudflared/config.yml`, then restart
  cloudflared, or the store pages return 404 from Cloudflare.

## [0.3.0] - 2026-12-22

### Added

- **New look for every page.** The kitchen board is a dark "hearth" with paper tickets that heat up
  as they wait (amber at 15 minutes, red at 30), a status pill for the WhatsApp connection (Cloud API,
  or the web bridge's live link state) and a `.badge-handoff` style for customers who asked for staff.
  Payment pages are mobile-first with the kitchen name, order number and amount on a receipt slip.
- Setting `WHATSAPP_CHAT_NUMBER`: payment pages show a "Return to WhatsApp" button (wa.me link).
- Friendly HTML error pages (401, 403, 404, 500) on `/kitchen` and `/pay` for browsers; API clients
  and webhooks still get the plain JSON errors.
- **WhatsApp web bridge** (`WHATSAPP_PROVIDER=web_bridge`), an unofficial stopgap for when Meta blocks
  the WhatsApp Cloud API: `bridge/whatsapp-web/` is a Node.js 20+ program using Baileys 7.2.4 that links
  an ordinary WhatsApp number by QR code (terminal or <http://127.0.0.1:3001/qr>) and passes one-to-one
  text messages to Chulo. Choices are sent as numbered text menus, payment links as plain links and the
  Fonepay QR as an image. Replies wait 0.5 to 2 seconds with a typing indicator; per-chat and
  per-customer rate limits. No 24 hour window or message quota in this mode.
  Risks and setup: [docs/WHATSAPP_WEB_BRIDGE.md](docs/WHATSAPP_WEB_BRIDGE.md).
- Settings `WHATSAPP_PROVIDER` (default `cloud_api`, unchanged behaviour), `BRIDGE_URL`, `BRIDGE_TOKEN`
  (generated by the setup scripts), `BRIDGE_PORT`, `BRIDGE_MAX_INBOUND_PER_MINUTE`.
- `make bridge`, `make bridge-install`, `make bridge-qr`, `make bridge-test`; the doctor checks Node.js,
  the bridge packages and the link; `make autostart-install` adds the `np.kitchenbot.whatsapp-bridge`
  LaunchAgent (systemd: `kitchen-bot-whatsapp-bridge.service`) when the bridge is selected.
- **Editable wording**: every customer message is in `data/messages.yaml`
  ([docs/CUSTOMIZING_MESSAGES.md](docs/CUSTOMIZING_MESSAGES.md)), checked at startup, by the doctor and
  by `python -m scripts.seed --check-messages`; **Reload menu** on the board reloads it.
- **Kitchen board "Wants staff" bar** with a **Bot back on** button for customers who typed *staff*.
- Returning customers can keep their address, enter a new one, or change name and phone; the order
  review has a **Change payment** option.
- `python -m scripts.chat_cli --bridge` shows replies exactly as the WhatsApp web bridge sends them.

### Changed

- Friendlier customer messages: welcome with kitchen name, hours and delivery terms; veg/non-veg markers
  in item lists; cart with free-delivery progress; receipts with ETA and a tracking hint; clearer
  status updates, payment, error, closed-hours and staff messages.
- Web bridge menus show descriptions on an indented second line and number Back as `0`; typing `0`
  goes back (or to the menu) everywhere except quantities.

## [0.2.0] - 2026-12-19

Renamed to Chulo; open-source community files.

### Changed

- The project is now **Chulo** (Nepali for the traditional kitchen stove). The Python distribution is
  `chulo` (the `app` import package is unchanged); the repository moves to
  `Swopnil38/chulo-cloud-kitchen-bot`. The app title, start-up log line, `make doctor` header, Docker
  image (`chulo`), deploy file comments and guides use the new name. Service identifiers
  (`kitchen-bot.service`, `np.kitchenbot.*` LaunchAgents) are unchanged, so existing installs keep working.
- README rewritten: why Chulo, kitchen board screenshot, roadmap, security and acknowledgements.

### Added

- `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1), `SECURITY.md` (private vulnerability reporting,
  scope) and an expanded `CONTRIBUTING.md` (dev setup, adding a payment provider or channel, PR checklist).
- GitHub issue forms (bug report, feature request), pull request template and weekly Dependabot updates
  for pip and GitHub Actions.
- `.editorconfig` and project metadata (license, URLs, classifiers) in `pyproject.toml`.

## [0.1.0] - 2026-12-19

First release.

### Added

- Ordering bot for **Facebook Messenger**, **Instagram DM** and **WhatsApp Cloud API** (Graph API v26.0),
  with native buttons, quick replies, lists, payment links and QR images per channel.
- Conversation engine: menu categories, quantities, cart editing, saved customer details, order notes,
  minimum order, delivery fee and free-delivery threshold, opening hours, staff hand-off, status updates.
- Typed-order understanding in English and romanised Nepali with a local open-source model through Ollama
  (default `qwen2.5:1.5b`) or any OpenAI-compatible server, plus an always-on keyword fallback.
- Payments: Cash on Delivery, eSewa ePay v2 and Khalti (verified server-to-server, reconciled in the
  background), Fonepay static QR confirmed by staff; alerts for double payments, amount mismatches and
  unclear payments; automatic expiry of unpaid orders.
- Monthly Excel order log (`data/orders/orders-YYYY-MM.xlsx`) with formula-injection protection and retry
  when the file is open; on-demand export.
- Kitchen tickets on ESC/POS thermal printers (LAN or USB), the system print queue, or text files.
- Kitchen board (`/kitchen`): status lanes, Fonepay confirmation, reprint, alerts, revenue, printer/AI
  status, WhatsApp free-tier meter, menu reload, Excel download.
- WhatsApp message budget that keeps the bot inside the free 1,000 service replies per month.
- One-command setup (`make setup`, `scripts/setup.sh`, `scripts/setup.ps1`) and `make doctor` readiness
  checks (config, database, Excel folder, printer, Ollama, payments, Meta tokens, public URL, tunnel).
- Cloudflare named-tunnel template exposing only `/webhooks`, `/pay` and `/healthz`; quick tunnel for tests.
- Auto-start: macOS LaunchAgents (app, tunnel, daily backup), Linux systemd units, Windows scheduled tasks.
- Backups (`make backup`), empty-database reset before going live (`make reset-db`) and PII purge
  (`make purge`).
- Optional Dockerfile and docker compose (app + Ollama) for Linux servers.
- GitHub Actions CI: ruff, pytest, docs link check and doctor on Python 3.11 and 3.13.
- Guides: owner checklist, deployment, Meta setup, payments and printing, AI setup, kitchen staff guide.

### Fixed

- Messenger and Instagram no longer show WhatsApp-style `*bold*` asterisks literally.
- An unpaid order is no longer cancelled while its eSewa/Khalti payment is still in progress.
- Link previews of pay links (Meta, WhatsApp and other apps) no longer open payment attempts.
- Cancelling a reused Khalti session now fails the order and offers another method.
- Owner guides use `.venv/bin/python` / `make` commands; test-payment step respects the minimum order.

### Security

- `APP_ENV=prod` requires `KITCHEN_PASSWORD`; a generated dev password is shown only in the terminal,
  never written to `data/logs/app.log`.

[Unreleased]: https://github.com/Swopnil38/chulo-cloud-kitchen-bot/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/Swopnil38/chulo-cloud-kitchen-bot/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Swopnil38/chulo-cloud-kitchen-bot/releases/tag/v0.1.0
