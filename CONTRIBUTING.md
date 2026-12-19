# Contributing to Chulo

Thanks for helping. Chulo is small and friendly: bug reports, docs fixes, translations and new
features are all welcome. Please follow the [Code of Conduct](CODE_OF_CONDUCT.md), and report security
problems privately as described in [SECURITY.md](SECURITY.md), not in public issues.

The full branching rules are in [docs/BRANCHING.md](docs/BRANCHING.md); this page is the practical
version.

## Before you start

* **Small fix** (typo, obvious bug): just open a pull request.
* **Bigger change** (new feature, new provider or channel, schema change): open an issue first with the
  *Feature request* template so we can agree on the design before you spend time on it.
* Look for issues labelled `good first issue` or `help wanted`.

## Development setup

Needs Python 3.11+ and Git.

```bash
git clone https://github.com/<your-account>/chulo-cloud-kitchen-bot.git chulo
cd chulo
git remote add upstream https://github.com/Swopnil38/chulo-cloud-kitchen-bot.git
make setup     # .venv, packages with test tools, .env with random secrets, demo data, doctor
make chat      # talk to the bot in the terminal (no Meta account needed)
make dev       # http://127.0.0.1:8000, kitchen board at /kitchen
```

Windows: `powershell -ExecutionPolicy Bypass -File scripts\setup.ps1`. Without `make`, the commands
are in the [Makefile](Makefile); for example `make test` is `.venv/bin/pytest -q`.

Useful while developing:

* `.venv/bin/python -m scripts.simulate_webhook --help` sends signed fake Messenger / Instagram /
  WhatsApp webhooks to a running `make dev`.
* `make seed` fills the board with demo orders; `make print-test` prints a sample ticket.
* `LLM_PROVIDER=none` in `.env` turns the AI model off (keyword matching only), so you do not need Ollama.

## Tests, lint and docs

```bash
make test        # pytest, about 730 tests
make lint        # ruff (make fmt fixes imports and upgrades)
make check-docs  # every relative link and #anchor in the Markdown files exists
```

CI runs all three plus `make doctor` on Python 3.11 and 3.13; a pull request must be green.

* Add tests for new behaviour in the matching `tests/<area>/` folder (`core`, `channels`, `payments`,
  `kitchen`, `web`, `ai`, `deploy`, `e2e`). HTTP calls to Meta, eSewa, Khalti and Ollama are mocked with
  `respx`; tests never touch the network.
* Use fake data only: `98000000xx` style phone numbers, made-up names and addresses.
* A new Markdown document must be linked from the README's documentation table (`make check-docs`
  enforces it).

## Branches and commits

* Never commit to `main` or `develop` directly.
* New work: `git switch develop && git pull && git switch -c feature/<short-name>`
  (bug fixes: `fix/<short-name>`; urgent production fixes: `hotfix/vX.Y.Z` from `main`).
* Open the pull request into `develop`. Releases go `develop` -> `release/vX.Y.Z` -> `main` (tagged).

Commits follow [Conventional Commits](https://www.conventionalcommits.org/):
`<type>(<scope>): <summary>`, imperative, at most 72 characters. Types: `feat`, `fix`, `docs`, `test`,
`refactor`, `perf`, `build`, `ci`, `chore`, `style`. Scopes match the code layout (`core`, `whatsapp`,
`esewa`, `printer`, `web`, `deploy`, ...; full list in [docs/BRANCHING.md](docs/BRANCHING.md)).
Example: `fix(printer): retry once when the LAN printer times out`.

Small, focused commits. No generated-by or tool attribution lines.

## Adding a payment provider

Payment providers live in `app/payments/`; [eSewa](app/payments/esewa.py) and
[Khalti](app/payments/khalti.py) are good examples of verified wallets, [Fonepay](app/payments/fonepay.py)
of a staff-confirmed one.

1. Add the method to `PaymentMethod` in `app/contracts.py`.
2. Create `app/payments/<name>.py` with a `PaymentProvider` subclass (`app/payments/base.py`):
   * `start(order)` returns a `PaymentStart` (a signed pay link from `pay_link()`, a QR, or text);
   * `check(payment)` asks the provider about one attempt and returns a `ProviderCheck`
     (return `None` for manual methods);
   * `configured()` returns `False` when keys are missing, so the method is hidden from customers.
3. Register it in `build_providers()` in `app/payments/service.py`, add any return or callback routes
   to `app/web/payment_routes.py`, and keep them under `/pay/` (the only payment path the tunnel exposes).
4. **Verify server-to-server.** Never mark an order paid from redirect query parameters alone; confirm
   the amount and transaction with the provider's API, as `EsewaProvider` and `KhaltiProvider` do.
5. Add settings to `app/config.py`, `.env.example` and the table in `docs/ARCHITECTURE.md`; add the
   method name to the `PAYMENT_METHODS` docs; add a `make doctor` check in `scripts/doctor.py`.
6. Tests in `tests/payments/` with `respx` mocks for success, pending, failure, amount mismatch and
   network errors; document merchant setup in `docs/PAYMENTS_PRINTING_SETUP.md`.

## Adding a chat channel

Channel adapters live in `app/channels/`.

1. Add the channel to `Channel` in `app/contracts.py`.
2. Create `app/channels/<name>.py` with a `ChannelAdapter` subclass (`app/channels/base.py`):
   `parse()` turns a webhook payload into `IncomingMessage`s, `render()` turns an `OutgoingMessage` into
   the channel's API bodies within its limits (buttons, list sizes, text length), plus `enabled`,
   `app_secret`, `endpoint` and `auth_headers`.
3. Register it in `build_adapters()` in `app/channels/registry.py`. Webhooks arrive on
   `/webhooks/<channel>` (`app/web/webhooks.py`), which verifies the signature before parsing.
4. The conversation engine is channel-neutral: do not add channel checks to `app/core/`.
5. Tests in `tests/channels/` with real-shaped webhook fixtures in `tests/fixtures/`; setup steps in a
   guide under `docs/`.

## Pull request checklist

The [pull request template](.github/PULL_REQUEST_TEMPLATE.md) repeats this list.

- [ ] Branch from `develop`, PR into `develop`, title in Conventional Commit style.
- [ ] `make lint`, `make test` and `make check-docs` pass locally.
- [ ] New behaviour has tests; bug fixes have a test that failed before the fix.
- [ ] New settings are in `app/config.py`, `.env.example` and `docs/ARCHITECTURE.md`.
- [ ] User-visible changes are noted in [CHANGELOG.md](CHANGELOG.md) under *Unreleased*.
- [ ] No `.env`, databases, Excel files, tickets, logs, `backups/`, tunnel credentials, tokens or real
      customer data in the diff.
- [ ] Screenshots for kitchen board or payment page changes.
