# Branching, Commits and Pull Requests

## Branches

| Branch | Purpose | Created from | Merges into | Protected |
|---|---|---|---|---|
| `main` | Released, production-ready code. Every commit is a tagged release. | — | — | yes: PR only, CI green |
| `develop` | Integration branch; always runnable. | `main` | `main` (via `release/*`) | yes: PR only, CI green |
| `feature/<name>` | One feature or workstream (`feature/core`, `feature/meta-channels`, `feature/payments-kitchen`, `feature/deploy`, later e.g. `feature/menu-admin`). | `develop` | `develop` | no |
| `fix/<name>` | Non-urgent bug fix found on `develop`. | `develop` | `develop` | no |
| `release/vX.Y.Z` | Stabilisation + QA before a release. Only fixes, version bump, changelog. | `develop` | `main` **and** back into `develop` | no |
| `hotfix/vX.Y.Z` | Urgent fix for production. | `main` | `main` **and** `develop` | no |

Rules:

* Never commit directly to `main` or `develop`.
* Branch names: lowercase, words separated by `-`, e.g. `feature/whatsapp-list-menu`, `fix/excel-locked-retry`.
* Keep feature branches short-lived; rebase on `develop` before opening the PR:
  `git fetch origin && git rebase origin/develop`.
* One workstream = one branch. Edit only files your workstream owns (see `docs/IMPLEMENTATION_PLAN.md` §2), including only your own test folder's `conftest.py`; shared fixtures (`make_container`) live in the core-owned root `tests/conftest.py`. Shared contract changes go through a small separate PR first.
* Delete the branch after merge.

## Commit messages (Conventional Commits)

```
<type>(<scope>): <short summary in imperative, <= 72 chars>

<optional body: what and why, wrapped at 100>

<optional footer: BREAKING CHANGE: ..., Refs #12>
```

Types: `feat`, `fix`, `docs`, `test`, `refactor`, `perf`, `build`, `ci`, `chore`, `style`.

Scopes (match the code layout): `core`, `db`, `menu`, `cart`, `conversation`, `orders`, `budget`, `channels`, `messenger`, `instagram`, `whatsapp`, `webhooks`, `ai`, `payments`, `esewa`, `khalti`, `fonepay`, `kitchen`, `excel`, `printer`, `web`, `deploy`, `docs`, `deps`.

Examples:

```
feat(whatsapp): render menus as interactive list messages
fix(esewa): verify response signature with raw amount strings
docs(meta): add app review checklist for Instagram messaging
test(conversation): cover saved-details checkout shortcut
build(deps): pin python-escpos to 3.x
```

* Small, focused commits; each commit should pass tests where practical.
* Never commit `.env`, databases, Excel files (or their `~$*` / `.~lock.*#` lock files), tickets, logs, `backups/`, Cloudflare tunnel credentials (`deploy/cloudflared/*.json`), tokens, or real customer data. Check `git status` before every commit.
* No generated-by / tool attribution text in code, docs or commit messages.

## Pull request flow

1. Push the branch: `git push -u origin feature/<name>`.
2. Open a PR into `develop` (`gh pr create --base develop`). Title = Conventional Commit style summary.
3. PR description template:
   ```
   ## What
   ## Why
   ## How to test (commands, manual steps)
   ## Env vars added/changed
   ## Checklist
   - [ ] Only owned files changed
   - [ ] ruff check . clean
   - [ ] pytest green
   - [ ] Docs updated (README / docs/*) if behaviour or setup changed
   - [ ] No secrets or personal data
   ```
4. Review: at least one reviewer (architect or another workstream lead; QA for releases). Reviewer checks contracts against `docs/IMPLEMENTATION_PLAN.md`.
5. Merge with **squash merge** for `feature/*` and `fix/*` (PR title becomes the commit message). Use a **merge commit** (`--no-ff`) for `release/*` and `hotfix/*` into `main` so releases are visible in history.
6. Merge order for v0.1.0: `feature/core-skeleton` → `feature/core` → `feature/payments-kitchen` → `feature/meta-channels` → `feature/deploy` → `release/v0.1.0`.

## Releases

1. `git checkout develop && git pull && git checkout -b release/v0.1.0`
2. Bump `app/__init__.py::__version__` and `pyproject.toml` version; update `CHANGELOG.md` (Keep a Changelog format, sections Added/Changed/Fixed).
3. QA runs the full test suite and the manual checklist (IMPLEMENTATION_PLAN §7). Fixes are committed on the release branch as `fix(...)`.
4. PR `release/v0.1.0` → `main`; after merge tag it: `git tag -a v0.1.0 -m "v0.1.0" && git push origin v0.1.0`.
5. Merge `main` back into `develop` (PR) so the version bump and fixes are not lost.

Versioning: Semantic Versioning. `0.x` while features are still settling; breaking changes to `.env` or `menu.yaml` format bump the minor version in `0.x` and are listed under **Changed** with migration notes.

## Hotfixes

`git checkout main && git checkout -b hotfix/v0.1.1` → fix + test + version bump → PR into `main` → tag → PR `main` into `develop`.

## Keeping the public repo clean

* `.gitignore` covers secrets, runtime data, backups, tunnel credentials and Office lock files (full list in IMPLEMENTATION_PLAN §3.2); `.env.example` contains placeholders only (the eSewa public UAT key is the only real-looking value and is documented as public test data).
* If a secret is ever committed: rotate it immediately in Meta / eSewa / Khalti / Cloudflare, then remove it from history (`git filter-repo`) and force-push only with the team's agreement.
* Enable GitHub secret scanning and push protection in the repository settings.
