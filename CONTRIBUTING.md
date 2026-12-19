# Contributing

Thanks for helping. The full rules are in [docs/BRANCHING.md](docs/BRANCHING.md); the short version:

## Branches

* Never commit to `main` or `develop` directly.
* New work: `git switch develop && git pull && git switch -c feature/<short-name>`
  (bug fixes: `fix/<short-name>`; urgent production fixes: `hotfix/vX.Y.Z` from `main`).
* Open a pull request into `develop`. Releases go `develop` -> `release/vX.Y.Z` -> `main` (tagged).

## Commits

[Conventional Commits](https://www.conventionalcommits.org/): `<type>(<scope>): <summary>`, imperative,
at most 72 characters. Types: `feat`, `fix`, `docs`, `test`, `refactor`, `perf`, `build`, `ci`, `chore`,
`style`. Example: `fix(printer): retry once when the LAN printer times out`.

Small, focused commits. No generated-by or tool attribution lines.

## Before you push

```bash
make lint        # ruff
make test        # pytest
make check-docs  # Markdown links
```

* Add tests for new behaviour in the matching `tests/<area>/` folder.
* Never commit `.env`, databases, Excel files, tickets, logs, `backups/`, tunnel credentials or real
  customer data. Use `98000000xx` style numbers in tests.
* New settings: add them to `app/config.py`, `.env.example` and the table in `docs/ARCHITECTURE.md`.
* Note user-visible changes in [CHANGELOG.md](CHANGELOG.md) under *Unreleased*.
