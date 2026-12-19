<!-- Title in Conventional Commit style, e.g. "feat(whatsapp): render menus as list messages". Base branch: develop. -->

## What

<!-- What does this change? Link the issue: "Closes #123". -->

## Why

## How to test

<!-- Commands and manual steps, e.g. make chat, scripts.simulate_webhook, the kitchen board. -->

## Env vars added or changed

<!-- "None", or each variable with its default. -->

## Checklist

- [ ] Branch from `develop`, PR into `develop`.
- [ ] `make lint`, `make test` and `make check-docs` pass locally.
- [ ] New behaviour has tests; bug fixes have a test that failed before the fix.
- [ ] New settings are in `app/config.py`, `.env.example` and `docs/ARCHITECTURE.md`.
- [ ] User-visible changes are in `CHANGELOG.md` under *Unreleased*.
- [ ] No `.env`, databases, Excel files, tickets, logs, backups, tunnel credentials, tokens or real customer data.
- [ ] Screenshots attached for kitchen board or payment page changes.
