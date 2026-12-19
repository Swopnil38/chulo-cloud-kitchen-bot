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
