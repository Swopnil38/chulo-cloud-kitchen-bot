# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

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
