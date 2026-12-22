<div align="center">

# Chulo

**Open-source chat ordering for cloud kitchens: Messenger, Instagram and WhatsApp orders, local AI,
Nepali payments, kitchen printing.**

[![CI](https://github.com/Swopnil38/chulo-cloud-kitchen-bot/actions/workflows/ci.yml/badge.svg)](https://github.com/Swopnil38/chulo-cloud-kitchen-bot/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

[Quick start](#quick-start-5-minutes-no-meta-account-needed) ·
[Going live](#going-live) ·
[Documentation](#documentation) ·
[Roadmap](#roadmap) ·
[Contributing](#contributing)

</div>

*Chulo* (चुलो) is the traditional Nepali kitchen stove. This Chulo lets customers order food by
chatting on **Facebook Messenger**, **Instagram DM** or **WhatsApp**. The bot shows the menu, builds the
cart, collects name, phone and address, takes payment by **Cash on Delivery, eSewa, Khalti or Fonepay
QR**, then adds the order to a monthly **Excel** file, **prints a kitchen ticket** and shows it on a
**kitchen board** where staff move it from *New* to *Delivered*.

## Why Chulo

* **NPR 0 per month to run.** Meta's free messaging APIs, a free Cloudflare Tunnel and a free
  open-source AI model running locally with Ollama. No SaaS subscription, no per-order fee.
* **Built for Nepal.** eSewa, Khalti and Fonepay out of the box, romanised Nepali (*"2 chicken momo ra
  1 coke"*), Kathmandu time, `98XXXXXXXX` phone numbers, `.com.np` domains.
* **Runs on the computer you already have.** One ordinary Mac, Linux or Windows PC in the kitchen;
  your customers' data never leaves it.
* **Made for busy kitchen staff.** A big, glanceable board, thermal tickets and an Excel file the
  accountant already knows how to open.

## Features

* **Three channels, one bot**: Messenger, Instagram and WhatsApp Cloud API, each rendered natively
  (quick replies, buttons, lists, payment links, QR images) within each channel's limits.
* **Guided ordering**: categories, dishes, quantities, cart editing, saved customer details, order notes,
  minimum order, delivery fee and free-delivery threshold, opening hours.
* **Tap-to-order page**: WhatsApp customers get a personal, signed link (valid 2 hours) to a phone-first
  menu with + / - buttons, a running total and a short checkout; the order follows the same rules as the
  chat and the receipt arrives in WhatsApp.
* **Web store at your own address**: an app-like shop for one kitchen with search, **Food** and
  **Liquor** doors, offers (percent off, buy X get Y, free delivery over an amount, all in
  `data/offers.yaml`), a cart priced by the server, checkout with *as soon as possible* or *later today*,
  order tracking, optional login by mobile number (test mode for your own test numbers until real SMS is set
  up), saved addresses, and an installable home-screen app. Web orders land on the same board, printer
  and Excel ([docs/WEB_STORE.md](docs/WEB_STORE.md)).
* **Liquor, by the rules**: its own section behind an 18+ check, selling hours and dry days, an
  "I am 18+" box at checkout and **LIQUOR - CHECK ID** on the ticket, board and Excel.
* **Tap instead of type on the free WhatsApp bridge**: choices arrive as WhatsApp polls the customer taps;
  typed numbers keep working.
* **Understands typed orders** in English and romanised Nepali (*"2 chicken momo ra 1 coke"*,
  *"delivery kati time lagcha?"*) with a local open-source model (Ollama, `qwen2.5:1.5b`) and an always-on
  keyword fallback. Works with no AI at all.
* **Payments**: Cash on Delivery; eSewa ePay v2 and Khalti verified server-to-server automatically;
  Fonepay static QR confirmed by staff. Double payments, amount mismatches and late payments raise
  alerts. Unpaid orders expire automatically.
* **Kitchen output**: monthly `orders-YYYY-MM.xlsx` (formula-injection safe, never blocks on a locked
  file), 80 mm / 58 mm ESC/POS thermal tickets over LAN or USB, or the computer's normal printer.
* **Kitchen board**: password-protected web page for the kitchen PC or a tablet, auto-refresh, status
  buttons, Fonepay confirmation, reprint, alerts, today's revenue, printer/AI status, WhatsApp free-tier
  meter, Excel export, menu reload without restart.
* **Keeps WhatsApp free**: counts every billable reply, goes lean near the free 1,000 per month, never
  sends paid templates or messages outside the 24-hour window.
* **Safe by default**: webhook signatures checked, signed pay links, only the store pages, `/privacy`,
  `/webhooks`, `/pay`, the signed `/o/` order links and `/healthz` exposed through the tunnel (the
  kitchen board and internal paths stay private), phone numbers masked in logs, PII purge script.
* **Easy to run**: one-command setup, a doctor that checks everything, auto-start on macOS/Linux/Windows,
  daily backups, optional Docker.

## Screenshots

<img src="docs/images/store-home-mobile.png" width="300" alt="Web store home on a phone: Good afternoon greeting, search bar, a clay Food door and a dark Liquor door with an 18+ badge, and offer chits for 10% off momo and buy 2 get 1">
<img src="docs/images/store-cart-mobile.png" width="300" alt="Web store cart on a phone: momo and beer with + and - buttons, offer discounts in green, free delivery and the total">

*The web store (`/`) at your tunnel address, e.g. `https://order.mykitchen.com`: search, Food and
Liquor, offers, a cart priced by the server, checkout and tracking
([docs/WEB_STORE.md](docs/WEB_STORE.md)).*

<img src="docs/images/order-page-mobile.png" width="300" alt="Tap-to-order page on a phone: kitchen name, Pick your food, category tabs, momo dishes with veg and non-veg marks, prices and plus/minus buttons, and a dark order slip at the bottom with Rs 610, 3 dishes, Add Rs 1,390 for free delivery and a green Review order button">

*The tap-to-order page (`/o/...`) a WhatsApp customer opens from their personal link: tap + / - on the
dishes, watch the total and the free-delivery bar, then review and place the order.*

![Chulo kitchen board on a dark background: paper tickets in the Awaiting payment, New, Preparing, Ready and Out for delivery lanes, older tickets marked amber and red](docs/images/kitchen-board.png)

*The kitchen board (`/kitchen`) with demo orders from `make seed`. Staff tap one big button to move a
ticket to the next lane. Each ticket heats up as it waits: amber after 15 minutes, red after 30. The
header shows the printer, assistant and WhatsApp connection at a glance.*

<img src="docs/images/payment-success-mobile.png" width="300" alt="Payment received page on a phone: kitchen name, a green check, order number, amount and a Return to WhatsApp button">

*What the customer sees on their phone after paying with eSewa or Khalti. Set `WHATSAPP_CHAT_NUMBER`
to show the "Return to WhatsApp" button.*

## Architecture

```mermaid
flowchart LR
    C[Customers<br/>Messenger / Instagram / WhatsApp] --> M[Meta Graph API<br/>free]
    M -- webhooks --> T[Cloudflare Tunnel<br/>free, / /privacy /webhooks /pay /healthz only]
    P[eSewa / Khalti] -- payment return --> T
    subgraph PC[Kitchen computer]
        T --> A[FastAPI app<br/>one uvicorn worker]
        A --> E[Conversation engine<br/>menu, cart, checkout]
        E --> N[NLU: Ollama model<br/>+ keyword fallback]
        E --> O[Order service] --> DB[(SQLite)]
        O --> X[[Excel<br/>orders-YYYY-MM.xlsx]]
        O --> PR[Thermal printer<br/>ESC/POS]
        S[Staff browser] --> K[Kitchen board<br/>LAN only] --> O
    end
    A -- replies --> M
    A -- verify payment --> P
```

Full design: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Quick start (5 minutes, no Meta account needed)

Needs Python 3.11+ and Git. On a Mac: `brew install python@3.13 git`.

```bash
git clone https://github.com/Swopnil38/chulo-cloud-kitchen-bot.git chulo
cd chulo
make setup        # venv, packages, .env with random secrets, demo orders, doctor
make chat         # chat with the bot in the terminal: type "hi", tap numbers, check out with COD
make dev          # web app on http://127.0.0.1:8000
```

* Kitchen board: <http://127.0.0.1:8000/kitchen>, user `kitchen`, password = `KITCHEN_PASSWORD` in `.env`
  (printed by `make setup`).
* Your test order from `make chat` is in `data/orders/orders-YYYY-MM.xlsx`, and its ticket in
  `data/tickets/`.
* `make doctor` shows what is ready and what is missing. `make help` lists every command.

Windows: `powershell -ExecutionPolicy Bypass -File scripts\setup.ps1`, then
`.venv\Scripts\python -m scripts.chat_cli --no-llm` and `scripts\run.ps1`.

`make chat` uses the keyword matcher only. To try the AI model, install Ollama and run
`ollama pull qwen2.5:1.5b` ([docs/AI_SETUP.md](docs/AI_SETUP.md)), then `.venv/bin/python -m scripts.chat_cli`.

## Going live

Start with the one-page **[owner checklist](docs/OWNER_CHECKLIST.md)**: everything you must do yourself,
in order, with costs. In short:

1. Real menu in `data/menu.yaml`, answers in `data/faq.md` and, if you like, your own wording in
   `data/messages.yaml` ([CUSTOMIZING_MESSAGES](docs/CUSTOMIZING_MESSAGES.md)).
2. Domain + free Cloudflare Tunnel, auto-start on the kitchen computer: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).
3. Meta business portfolio, app, tokens and App Review: [docs/META_SETUP.md](docs/META_SETUP.md).
   Meta blocked your WhatsApp? The unofficial QR-code bridge is a stopgap:
   [docs/WHATSAPP_WEB_BRIDGE.md](docs/WHATSAPP_WEB_BRIDGE.md) (read the risks first).
4. eSewa / Khalti merchant keys, Fonepay QR, thermal printer: [docs/PAYMENTS_PRINTING_SETUP.md](docs/PAYMENTS_PRINTING_SETUP.md).
5. Optional local AI model: [docs/AI_SETUP.md](docs/AI_SETUP.md).
6. `APP_ENV=prod` in `.env`, `make reset-db`, `make doctor`, `make autostart-install`.
7. Train staff with the [kitchen staff guide](docs/USER_GUIDE.md).

## Running costs

| Item | Cost |
|---|---|
| Messenger, Instagram messages | Free |
| WhatsApp | Customer messages free; bot replies: first 1,000 per month free (the bot stays under it) |
| Cloudflare Tunnel, Ollama + open-source model, hosting on the kitchen PC | Free |
| eSewa / Khalti | Per-transaction commission from your merchant agreement, no monthly fee |
| Domain | `.com.np` free, or about USD 10-15 per year; not needed for testing |
| Printer, SIM, UPS | One-time purchases |

## Project structure

```
app/
  main.py            FastAPI app, start-up checks, background jobs
  config.py          settings from .env
  core/              conversation engine, menu, cart, orders, texts, WhatsApp budget
  channels/          Messenger, Instagram, WhatsApp adapters (parse webhooks, render replies)
  ai/                Ollama / OpenAI-compatible client, prompts, keyword NLU
  payments/          COD, eSewa, Khalti, Fonepay, reconciliation
  kitchen/           Excel log, ticket layout, printers
  web/               webhooks, payment pages, kitchen board, health check
  templates/         kitchen board and payment pages (server-rendered HTML)
data/
  menu.yaml, faq.md  your menu and FAQ
  messages.yaml      every customer message (the only tracked files in data/)
scripts/
  setup.sh/.ps1      one-command setup        doctor.py     readiness checks
  run.sh/.ps1        start the app            serve.py      uvicorn entry point (1 worker)
  chat_cli.py        terminal chat            seed.py       demo data, menu check
  test_print.py      printer test             simulate_webhook.py  signed fake Meta webhooks
  backup.py          DB + Excel backup        reset_db.py   empty DB before going live
  purge_old.py       anonymise old orders     autostart.py  launchd/systemd installer
  check_docs.py      docs link checker
deploy/
  cloudflared/       tunnel config template (ingress rules)
  launchd/           macOS LaunchAgents (app, tunnel, daily backup)
  systemd/           Linux units
  windows/           Task Scheduler installer
docs/                guides (see the index below)
tests/               pytest suite, one folder per area
```

## Configuration

All settings live in `.env` (created from [.env.example](.env.example) by `make setup`; never commit it).
The most important ones:

| Variable | Default | Meaning |
|---|---|---|
| `APP_ENV` | `dev` | `prod` refuses to start with missing secrets and hides test-mode wallets |
| `PUBLIC_BASE_URL` | `http://localhost:8000` | Your tunnel address, e.g. `https://bot.mykitchen.com.np` |
| `APP_SECRET_KEY` | generated | Signs pay links |
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8000` | `0.0.0.0` lets tablets on the Wi-Fi open the board |
| `KITCHEN_NAME`, `KITCHEN_PHONE` | sample | Shown to customers and on tickets |
| `WHATSAPP_CHAT_NUMBER` | empty | Adds a "Return to WhatsApp" button to the payment pages (e.g. 9779812345678) |
| `OPEN_HOURS` | `10:00-21:30` | Kathmandu time |
| `MIN_ORDER_NPR`, `DELIVERY_FEE_NPR`, `FREE_DELIVERY_ABOVE_NPR` | `300`, `100`, `2000` | Order rules |
| `MESSENGER_ENABLED`, `INSTAGRAM_ENABLED`, `WHATSAPP_ENABLED` | `false` | Turn channels on |
| `META_VERIFY_TOKEN`, `META_APP_SECRET` and the channel tokens | empty | From Meta ([META_SETUP](docs/META_SETUP.md)) |
| `LLM_PROVIDER`, `LLM_MODEL` | `ollama`, `qwen2.5:1.5b` | `none` = keywords only |
| `PAYMENT_METHODS` | `cod,esewa,khalti,fonepay` | Order shown to customers |
| `ESEWA_ENV`, `KHALTI_ENV` and keys | `test` | `live` with your merchant keys |
| `PRINTER_BACKEND` | `file` | `escpos_network`, `escpos_usb`, `system`, `file` or `none` |
| `KITCHEN_PASSWORD` | generated | Kitchen board login |
| `KITCHEN_PUBLIC` | `false` | Open the board through the tunnel, behind Cloudflare Access (DEPLOYMENT 4.4) |
| `KITCHEN_PUBLIC_REQUIRE_ACCESS` | `true` | `false` = the kitchen password alone guards the online board |
| `WEB_ORDER_ENABLED`, `WEB_ORDER_LINK_MINUTES` | `false`, `120` | Personal tap-to-order links for WhatsApp customers |
| `WHATSAPP_WEB_POLLS` | `true` | Web bridge: choices as tappable WhatsApp polls |

The full list with explanations is in [.env.example](.env.example) and
[ARCHITECTURE §10](docs/ARCHITECTURE.md#10-configuration-env).

## Testing

```bash
make test         # pytest (about 730 tests, under a minute)
make lint         # ruff
make check-docs   # every relative link and #anchor in the docs exists
make doctor       # this computer's setup
```

Try the real webhook path without Meta: run `make dev`, then
`.venv/bin/python -m scripts.simulate_webhook --help` sends signed fake Messenger/Instagram/WhatsApp
webhooks. CI runs lint, tests, the docs check and the doctor on Python 3.11 and 3.13
([.github/workflows/ci.yml](.github/workflows/ci.yml)).

## Documentation

| Document | For | Contents |
|---|---|---|
| [docs/OWNER_CHECKLIST.md](docs/OWNER_CHECKLIST.md) | Owner | Everything to do yourself, in order, with costs |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Owner / IT | Install, Cloudflare Tunnel, auto-start, updates, backups, troubleshooting |
| [docs/META_SETUP.md](docs/META_SETUP.md) | Owner | Meta business portfolio, app, tokens, webhooks, App Review |
| [docs/WHATSAPP_WEB_BRIDGE.md](docs/WHATSAPP_WEB_BRIDGE.md) | Owner | Unofficial WhatsApp by QR code when the Cloud API is blocked: risks, setup, troubleshooting |
| [docs/WEB_STORE.md](docs/WEB_STORE.md) | Owner | The web store: products and photos, offers, liquor settings and the law, test login and real SMS later |
| [docs/CUSTOMIZING_MESSAGES.md](docs/CUSTOMIZING_MESSAGES.md) | Owner | Change the bot's wording (greeting, receipt, delivery time) in `data/messages.yaml` |
| [docs/PAYMENTS_PRINTING_SETUP.md](docs/PAYMENTS_PRINTING_SETUP.md) | Owner | eSewa, Khalti, Fonepay, printer, Excel |
| [docs/AI_SETUP.md](docs/AI_SETUP.md) | Owner | Ollama and free open-source models |
| [docs/USER_GUIDE.md](docs/USER_GUIDE.md) | Kitchen staff | Using the kitchen board, web orders, liquor ID checks, Fonepay, reprint, alerts, Excel |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Developers | Design, data model, flows, security |
| [docs/IMPLEMENTATION_PLAN.md](docs/IMPLEMENTATION_PLAN.md) | Developers | Module contracts and workstreams |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Developers | Decisions log |
| [docs/BRANCHING.md](docs/BRANCHING.md) | Developers | Branches, commits, pull requests, releases |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Contributors | Dev setup, tests, commits, adding a payment provider or channel |
| [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) | Everyone | Community standards |
| [SECURITY.md](SECURITY.md) | Everyone | Supported versions, reporting a vulnerability |
| [PRIVACY.md](PRIVACY.md) | Customers, Meta | Privacy policy and data-deletion instructions (use its GitHub URL in the Meta app) |
| [CHANGELOG.md](CHANGELOG.md) | Everyone | Release notes |

## Roadmap

Ideas we would like help with. Open an issue before starting a big one so we can agree on the design.

- [ ] **Devanagari ordering**: understand orders typed in Nepali script, not only romanised Nepali.
- [ ] **More payment providers**: ConnectIPS, IME Pay and dynamic Fonepay QR with automatic confirmation.
- [ ] **Multi-branch kitchens**: several kitchens behind one Page or number, routing by delivery area.
- [ ] **Menu editor UI**: edit dishes, prices and availability from the kitchen board instead of YAML.
- [ ] **Analytics**: best sellers, busy hours, repeat customers and channel mix on the board.
- [ ] Delivery rider hand-off and live order tracking for customers.

## Contributing

Contributions of every size are welcome: bug reports, docs fixes, translations, new payment providers.
Start with [CONTRIBUTING.md](CONTRIBUTING.md) for the dev setup, tests and the pull request checklist.
In short: feature branches from `develop`, [Conventional Commits](https://www.conventionalcommits.org/),
pull requests into `develop`, releases through `release/*` into `main`
([docs/BRANCHING.md](docs/BRANCHING.md)). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

Please follow the [Code of Conduct](CODE_OF_CONDUCT.md) in issues, pull requests and discussions.

## Security

Please do not open public issues for security problems. Report them privately through GitHub's
[private vulnerability reporting](https://github.com/Swopnil38/chulo-cloud-kitchen-bot/security/advisories/new);
see [SECURITY.md](SECURITY.md) for what is in scope and what to expect.

## License

[MIT](LICENSE) © Swopnil. Open-source models used with Ollama have their own licences; see
[docs/AI_SETUP.md](docs/AI_SETUP.md#licences-matter-the-kitchen-is-a-business).

## Acknowledgements

Chulo stands on the shoulders of excellent open-source projects, including
[FastAPI](https://fastapi.tiangolo.com/), [Uvicorn](https://www.uvicorn.org/),
[SQLAlchemy](https://www.sqlalchemy.org/), [Jinja](https://jinja.palletsprojects.com/),
[HTTPX](https://www.python-httpx.org/), [Ollama](https://ollama.com/),
[Qwen](https://github.com/QwenLM/Qwen2.5), [python-escpos](https://github.com/python-escpos/python-escpos)
and [openpyxl](https://openpyxl.readthedocs.io/). Thank you to their maintainers.
