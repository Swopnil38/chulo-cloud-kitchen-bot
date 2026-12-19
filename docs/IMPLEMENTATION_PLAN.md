# Implementation Plan

Companion to [ARCHITECTURE.md](ARCHITECTURE.md) and [BRANCHING.md](BRANCHING.md). Developers follow this literally. Signatures here are **contracts**: change them only through a PR to `develop` that updates this file too.

---

## 1. Workstreams, branches and order

| Phase | Branch | Owner | Depends on | Merges into `develop` |
|---|---|---|---|---|
| 0 | `feature/core-skeleton` | Core | — | **first**, before anyone else branches |
| 1 | `feature/core` | Core | phase 0 | 1st |
| 1 | `feature/payments-kitchen` | Payments & Kitchen | phase 0 | 2nd (rebase on develop after core) |
| 1 | `feature/meta-channels` | Meta Channels & AI | phase 0 | 3rd |
| 1 | `feature/deploy` | Deploy | phase 0 | 4th (README/docs reflect final state) |
| 2 | `release/v0.1.0` | QA | all of phase 1 | → `main` + tag `v0.1.0`, back-merge to `develop` |

Phase 0 is small (contracts + stubs) and lets the three other streams code against real imports from day one. Phase 1 branches **only edit files they own** (§4). If you need a change in someone else's file, ask the owner; the owner makes it on their branch, or it goes in a tiny `fix/*` PR to `develop`.

Each workstream runs `pytest` green and `ruff check .` clean on its branch before opening a PR. Every module gets tests in its own test folder.

---

## 2. Repository layout (final)

```
.
├── README.md                         deploy
├── .gitignore                        core (phase 0)
├── .env.example                      core (phase 0) – full variable list from ARCHITECTURE §10
├── pyproject.toml                    core (phase 0)
├── Makefile                          core (phase 0 basic) → deploy owns after phase 0
├── Dockerfile                        deploy (optional)
├── app/
│   ├── __init__.py                   core   (__version__ = "0.1.0")
│   ├── main.py                       core   create_app(), lifespan, routers, periodic loop
│   ├── config.py                     core   Settings
│   ├── contracts.py                  core   shared dataclasses/enums/protocols (§3)
│   ├── container.py                  core   Container + build_container()
│   ├── logging_setup.py              core
│   ├── db/
│   │   ├── __init__.py               core
│   │   ├── base.py                   core   engine, SessionLocal, init_db()
│   │   ├── models.py                 core   ORM models (ARCHITECTURE §4)
│   │   └── repo.py                   core   small shared queries
│   ├── core/
│   │   ├── __init__.py               core
│   │   ├── menu.py                   core
│   │   ├── cart.py                   core
│   │   ├── validators.py             core   phone/name/address/number parsing
│   │   ├── clock.py                  core   now/Kathmandu helpers, opening hours
│   │   ├── text.py                   core   all customer-facing copy
│   │   ├── render_text.py            core   OutgoingMessage → plain text (CLI, logs, IG fallback helper)
│   │   ├── budget.py                 core
│   │   ├── locks.py                  core   per-user asyncio locks (engine + payment events)
│   │   ├── orders.py                 core   OrderService
│   │   ├── conversation.py           core   ConversationEngine
│   │   └── stubs.py                  core   LoggingNotifier, NullSink, CodOnlyPaymentService, StaticNLU
│   ├── channels/
│   │   ├── __init__.py               meta-channels
│   │   ├── base.py                   meta-channels
│   │   ├── messenger.py              meta-channels
│   │   ├── instagram.py              meta-channels
│   │   ├── whatsapp.py               meta-channels
│   │   └── registry.py               phase0 stub by core → meta-channels
│   ├── ai/
│   │   ├── __init__.py               meta-channels
│   │   ├── llm.py                    meta-channels
│   │   ├── prompts.py                meta-channels
│   │   ├── keyword.py                meta-channels
│   │   └── nlu.py                    phase0 stub by core → meta-channels
│   ├── payments/
│   │   ├── __init__.py               payments-kitchen
│   │   ├── base.py                   payments-kitchen
│   │   ├── cod.py                    payments-kitchen
│   │   ├── esewa.py                  payments-kitchen
│   │   ├── khalti.py                 payments-kitchen
│   │   ├── fonepay.py                payments-kitchen
│   │   ├── reconcile.py              payments-kitchen
│   │   └── service.py                phase0 stub by core → payments-kitchen
│   ├── kitchen/
│   │   ├── __init__.py               payments-kitchen
│   │   ├── ticket.py                 payments-kitchen
│   │   ├── printer.py                payments-kitchen
│   │   ├── excel.py                  payments-kitchen
│   │   └── sink.py                   phase0 stub by core → payments-kitchen
│   ├── web/
│   │   ├── __init__.py               core
│   │   ├── health.py                 core
│   │   ├── deps.py                   core   get_container(request) dependency
│   │   ├── middleware.py             core   tunnel guard (CF-Connecting-IP → 404 outside public paths)
│   │   ├── webhooks.py               phase0 stub by core → meta-channels
│   │   ├── payment_routes.py         phase0 stub by core → payments-kitchen
│   │   └── kitchen_routes.py         phase0 stub by core → payments-kitchen
│   ├── templates/
│   │   ├── base.html                 payments-kitchen
│   │   ├── kitchen.html              payments-kitchen
│   │   ├── esewa_redirect.html       payments-kitchen
│   │   └── pay_result.html           payments-kitchen
│   └── static/kitchen.css            payments-kitchen
├── data/
│   ├── .gitkeep                      core
│   ├── menu.yaml                     core
│   └── faq.md                        core
├── scripts/
│   ├── __init__.py                   core
│   ├── seed.py                       core
│   ├── chat_cli.py                   core
│   ├── simulate_webhook.py           meta-channels
│   ├── test_print.py                 payments-kitchen
│   ├── purge_old.py                  deploy
│   ├── run.sh / run.ps1              deploy
│   └── doctor.py                     deploy   (checks env, Ollama, printer, tunnel, DB)
├── deploy/
│   ├── cloudflared/config.example.yml        deploy
│   ├── launchd/np.kitchenbot.app.plist       deploy
│   ├── launchd/np.kitchenbot.tunnel.plist    deploy
│   ├── systemd/kitchen-bot.service           deploy
│   ├── systemd/kitchen-bot-tunnel.service    deploy
│   └── windows/install-tasks.ps1             deploy
├── docs/
│   ├── ARCHITECTURE.md / IMPLEMENTATION_PLAN.md / BRANCHING.md   architect
│   ├── META_SETUP.md                 meta-channels  (owner's checklist for Meta apps, tokens, app review)
│   ├── PAYMENTS_PRINTING_SETUP.md    payments-kitchen (eSewa/Khalti merchant onboarding, Fonepay QR, printer setup)
│   ├── DEPLOYMENT.md                 deploy  (install, Ollama, tunnel, autostart, backups, updates)
│   ├── OWNER_CHECKLIST.md            deploy  (one-page owner to-do list)
│   └── USER_GUIDE.md                 deploy  (staff manual for kitchen screen)
└── tests/
    ├── conftest.py                   core (phase 0) – root: settings/tmp-dir fixtures + `make_container(**overrides)`
    ├── core/        core              (own conftest.py)
    ├── channels/    meta-channels     (own conftest.py; + tests/fixtures/webhooks/*.json)
    ├── ai/          meta-channels     (own conftest.py)
    ├── payments/    payments-kitchen  (own conftest.py)
    ├── kitchen/     payments-kitchen  (own conftest.py)
    ├── web/         split: test_webhooks.py meta-channels, test_payment_routes.py + test_kitchen_routes.py payments-kitchen, test_health.py core; conftest.py core (phase 0: `client` fixture built from `make_container`)
    ├── deploy/      deploy            (own conftest.py)
    └── e2e/         QA (phase 2)      (own conftest.py)
```

**Test fixtures rule**: every test folder has its **own** `conftest.py`, owned by that folder's owner, so no two workstreams edit the same conftest. Shared fixtures live only in the root `tests/conftest.py` (core):

```python
@pytest.fixture
def settings(tmp_path) -> Settings: ...          # APP_ENV=dev, DATABASE_URL=sqlite:///{tmp_path}/t.db, EXCEL_DIR/tickets under tmp_path,
                                                 # PRINTER_BACKEND=file, LLM_PROVIDER=none, KITCHEN_PASSWORD="test", APP_SECRET_KEY="test"
@pytest.fixture
def make_container(settings) -> Callable[..., Container]:
    # make_container(**overrides) -> build_container(settings.model_copy(update=<settings overrides>), notifier=..., sink=..., nlu=...,
    #                                                payments_factory=..., http=...)
    # keyword overrides that match build_container's keyword args are passed through; any other key is a Settings field override.
    # Defaults: LoggingNotifier(), NullSink(), StaticNLU(); closes its http client at teardown.
```

Every Python file starts with a one-line module docstring. Use `from __future__ import annotations`. No file mentions any AI assistant or vendor of the development tooling.

---

## 3. Phase 0: contracts and skeleton (`feature/core-skeleton`)

Deliverables: `pyproject.toml`, `.gitignore`, `.env.example`, `Makefile` (targets `install`, `dev`, `test`, `lint`, `seed`, `chat`), `app/config.py`, `app/contracts.py`, `app/container.py`, `app/db/*`, `app/main.py`, `app/core/stubs.py`, `app/core/locks.py`, `app/web/deps.py`, `app/web/middleware.py`, the four stub factory modules, the three stub routers, root `tests/conftest.py` + `tests/web/conftest.py`, an empty `conftest.py` in every other test folder of §2 (each owner fills its own), `tests/test_smoke.py` (app starts, `/healthz` 200). Stubs must be importable and functional enough that `create_app()` runs.

### 3.1 `pyproject.toml`

```toml
[project]
name = "kitchen-bot"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
  "fastapi>=0.115",
  "uvicorn[standard]>=0.30",
  "sqlalchemy>=2.0.30",
  "jinja2>=3.1",
  "httpx>=0.27",
  "openpyxl>=3.1",
  "python-escpos>=3.1",
  "pydantic-settings>=2.4",
  "pyyaml>=6.0",
  "python-multipart>=0.0.9",
  "tzdata>=2024.1",
]
[project.optional-dependencies]
usb = ["pyusb>=1.2"]
dev = ["pytest>=8", "pytest-asyncio>=0.24", "respx>=0.21", "ruff>=0.6"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]

[tool.ruff]
line-length = 100
target-version = "py311"
[tool.ruff.lint]
select = ["E", "F", "I", "B", "UP"]
```

Build backend: setuptools, packages `app*`. Install with `pip install -e ".[dev]"`.

### 3.2 `.gitignore` (minimum)

```
.env
.env.*
!.env.example
__pycache__/
*.py[cod]
.venv/
venv/
.pytest_cache/
.ruff_cache/
.coverage
htmlcov/
dist/
build/
*.egg-info/
data/*
!data/.gitkeep
!data/menu.yaml
!data/faq.md
*.db
*.db-journal
*.db-wal
*.db-shm
*.xlsx
~$*
.~lock.*#
backups/
deploy/cloudflared/*.json
logs/
*.log
.cloudflared/
*.pem
credentials*.json
.DS_Store
Thumbs.db
.idea/
.vscode/
```

### 3.3 `app/config.py`

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")
    # one typed field per variable in ARCHITECTURE §10, same names lower_snake_case
    # e.g. app_env: Literal["dev", "prod"] = "dev"; delivery_fee_npr: int = 100
    #      payment_methods: str = "cod,esewa,khalti,fonepay"
    #      printer_backend: Literal["escpos_network","escpos_usb","system","file","none"] = "file"
    #      llm_provider: Literal["ollama","openai_compat","none"] = "ollama"

    @property
    def data_dir(self) -> Path: ...                      # Path("data"), created on startup
    def enabled_payment_methods(self) -> list[PaymentMethod]: ...
    def notify_statuses(self, channel: Channel) -> set[OrderStatus]: ...
    def esewa_form_url_resolved(self) -> str: ...        # override or by esewa_env
    def esewa_status_url_resolved(self) -> str: ...
    def khalti_base_url_resolved(self) -> str: ...
    def instagram_app_secret_resolved(self) -> str: ...
    def validate_for_prod(self) -> list[str]: ...        # list of problems; main refuses to start if non-empty and app_env == "prod"

@lru_cache
def get_settings() -> Settings: ...
```

Resolved URLs:

| | test | live |
|---|---|---|
| eSewa form | `https://rc-epay.esewa.com.np/api/epay/main/v2/form` | `https://epay.esewa.com.np/api/epay/main/v2/form` |
| eSewa status | `https://uat.esewa.com.np/api/epay/transaction/status/` | `https://epay.esewa.com.np/api/epay/transaction/status/` |
| Khalti base | `https://dev.khalti.com/api/v2/` | `https://khalti.com/api/v2/` |

### 3.4 `app/contracts.py` (verbatim; the shared language of all workstreams)

```python
"""Shared types and protocols used across workstreams."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Literal, Protocol

if TYPE_CHECKING:  # avoid an import cycle; contracts never import app modules at runtime
    from app.core.menu import Menu


class Channel(StrEnum):
    MESSENGER = "messenger"
    INSTAGRAM = "instagram"
    WHATSAPP = "whatsapp"
    CLI = "cli"


class ConvState(StrEnum):
    IDLE = "idle"
    BROWSE_CATEGORIES = "browse_categories"
    BROWSE_ITEMS = "browse_items"
    CHOOSE_QTY = "choose_qty"
    CART_REVIEW = "cart_review"
    EDIT_CART = "edit_cart"
    CONFIRM_DETAILS = "confirm_details"
    ASK_NAME = "ask_name"
    ASK_PHONE = "ask_phone"
    ASK_ADDRESS = "ask_address"
    CHOOSE_PAYMENT = "choose_payment"
    CONFIRM_ORDER = "confirm_order"
    AWAITING_PAYMENT = "awaiting_payment"
    ORDER_PLACED = "order_placed"


class OrderStatus(StrEnum):
    AWAITING_PAYMENT = "awaiting_payment"
    CONFIRMED = "confirmed"
    PREPARING = "preparing"
    READY = "ready"
    OUT_FOR_DELIVERY = "out_for_delivery"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class PaymentMethod(StrEnum):
    COD = "cod"
    ESEWA = "esewa"
    KHALTI = "khalti"
    FONEPAY = "fonepay"


class PaymentStatus(StrEnum):
    UNPAID = "unpaid"
    PENDING = "pending"
    PAID = "paid"
    FAILED = "failed"
    COD_DUE = "cod_due"
    REFUNDED = "refunded"


class Intent(StrEnum):
    GREET = "greet"
    SHOW_MENU = "show_menu"
    ADD_ITEMS = "add_items"
    VIEW_CART = "view_cart"
    CHECKOUT = "checkout"
    FAQ = "faq"
    ORDER_STATUS = "order_status"
    HANDOFF = "handoff"
    CANCEL = "cancel"
    UNKNOWN = "unknown"


# ---------- messages ----------

@dataclass(frozen=True, slots=True)
class IncomingMessage:
    channel: Channel
    user_id: str
    message_id: str
    kind: Literal["text", "payload", "media", "unsupported"]
    text: str = ""
    payload: str | None = None
    media_id: str | None = None
    profile_name: str | None = None
    timestamp: datetime | None = None
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True, slots=True)
class Option:
    id: str                     # payload grammar, <= 64 ASCII chars
    title: str                  # <= 20 chars
    description: str | None = None  # <= 72 chars


@dataclass(frozen=True, slots=True)
class UrlButton:
    title: str                  # <= 20 chars
    url: str


@dataclass(slots=True)
class OutgoingMessage:
    text: str                   # <= 1000 chars
    options: list[Option] = field(default_factory=list)   # <= 10
    style: Literal["auto", "buttons", "list"] = "auto"
    list_button: str = "Choose"  # <= 20 chars, WhatsApp list button label
    header: str | None = None    # <= 60 chars
    footer: str | None = None    # <= 60 chars
    url_button: UrlButton | None = None
    image_path: str | None = None
    optional: bool = False       # may be dropped in WhatsApp lean mode


@dataclass(frozen=True, slots=True)
class SendResult:
    ok: bool
    status_code: int | None = None
    error: str | None = None
    api_calls: int = 1


# ---------- orders ----------

@dataclass(frozen=True, slots=True)
class OrderLine:
    item_code: str
    name: str
    unit_price: int
    qty: int
    line_total: int


@dataclass(frozen=True, slots=True)
class OrderView:
    id: int
    order_ref: str
    channel: Channel
    channel_user_id: str
    customer_name: str
    phone: str
    address: str
    note: str | None
    lines: tuple[OrderLine, ...]
    subtotal: int
    delivery_fee: int
    total: int
    payment_method: PaymentMethod
    payment_status: PaymentStatus
    status: OrderStatus
    created_at: datetime
    confirmed_at: datetime | None
    excel_written: bool = False
    print_count: int = 0
    payment_claimed: bool = False   # Fonepay: customer says paid
    payment_alert: str | None = None  # e.g. "DOUBLE PAYMENT - refund"; shown in red on the board
    print_error: str | None = None    # last print failure; None after a successful print
    paid_ref: str | None = None       # provider_ref of the payment that paid the order


@dataclass(frozen=True, slots=True)
class PaymentStart:
    messages: list[OutgoingMessage]
    confirmed_now: bool          # True only for COD (order already confirmed + sunk)


@dataclass(frozen=True, slots=True)
class SinkResult:
    excel_ok: bool
    printed: bool
    print_error: str | None = None   # stored by OrderService in orders.print_error
    excel_error: str | None = None   # logged; excel_written stays False and is retried


# ---------- NLU ----------

@dataclass(frozen=True, slots=True)
class NLUItem:
    code: str
    qty: int


@dataclass(frozen=True, slots=True)
class NLUContext:
    state: ConvState
    cart_codes: tuple[str, ...] = ()
    channel: Channel = Channel.CLI


@dataclass(frozen=True, slots=True)
class NLUResult:
    intent: Intent
    items: tuple[NLUItem, ...] = ()
    answer: str | None = None
    source: Literal["llm", "keyword", "static"] = "static"


# ---------- integration protocols ----------

class NLU(Protocol):
    async def understand(self, text: str, ctx: NLUContext) -> NLUResult: ...
    def reload_menu(self, menu: Menu) -> None: ...   # called by Container.reload_menu


class Notifier(Protocol):
    async def send(self, channel: Channel, user_id: str,
                   messages: list[OutgoingMessage]) -> bool: ...


class OrderSink(Protocol):
    async def on_order_confirmed(self, order: OrderView) -> SinkResult: ...
    async def reprint(self, order: OrderView) -> SinkResult: ...
    async def retry_excel(self, order: OrderView) -> bool: ...


class PaymentService(Protocol):
    def available_methods(self) -> list[PaymentMethod]: ...
    async def start(self, order: OrderView) -> PaymentStart: ...
    async def reconcile(self) -> None: ...          # periodic job, every 60 s
```

**Boundary rule**: ORM objects never cross module boundaries owned by different workstreams; pass `OrderView` / ids. The only exception: payments-kitchen reads/writes the `Payment` ORM model directly (it owns those queries).

### 3.5 `app/db/base.py`, `models.py`, `repo.py`

```python
# base.py
class Base(DeclarativeBase): ...
def make_engine(database_url: str) -> Engine: ...
    # sqlite: connect_args={"check_same_thread": False}
    # event "connect": dbapi_conn.isolation_level = None; then execute
    #     PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL; PRAGMA busy_timeout=5000; PRAGMA foreign_keys=ON
    # event "begin":   conn.exec_driver_sql("BEGIN IMMEDIATE")
    #   (SQLAlchemy's documented pysqlite transaction recipe, with IMMEDIATE so every write
    #    transaction takes the write lock up front; WAL readers are not blocked)
def make_session_factory(engine: Engine) -> sessionmaker[Session]: ...
def init_db(engine: Engine) -> None: ...                # create_all + schema_version row (1)
SCHEMA_VERSION = 1
```

**Session rule (all workstreams)**: never hold a `Session` across an `await`. Pattern: `with session_factory() as db, db.begin(): ...sync work...` → leave the block → then `await` (send, sink, HTTP). Keep transactions short; the app runs with `uvicorn --workers 1`.

`models.py`: `Customer`, `ConversationSession`, `ProcessedMessage`, `Order`, `OrderItem`, `Payment`, `OutboundLog`, `SchemaVersion` exactly as ARCHITECTURE §4. `Order.to_view() -> OrderView`. Enum columns stored as strings.

```python
# repo.py  (sync; caller passes a Session)
def is_processed(db: Session, message_id: str) -> bool: ...
def claim_message_id(db: Session, message_id: str, channel: Channel) -> bool: ...   # INSERT in the caller's transaction; False on IntegrityError (caller rolls back)
def purge_processed(db: Session, older_than_days: int = 7) -> int: ...
def get_or_create_customer(db: Session, channel: Channel, user_id: str,
                           display_name: str | None = None) -> Customer: ...
def get_or_create_session(db: Session, channel: Channel, user_id: str) -> ConversationSession: ...
def touch_inbound(db: Session, channel: Channel, user_id: str, at: datetime) -> None: ...
def last_inbound_at(db: Session, channel: Channel, user_id: str) -> datetime | None: ...
def within_window(db: Session, channel: Channel, user_id: str, now: datetime,
                  hours: int = 24) -> bool: ...
def next_order_ref(db: Session, prefix: str, local_date: date) -> str: ...  # CK-261219-001
    # must be called inside the BEGIN IMMEDIATE transaction that inserts the order;
    # OrderService.create_order retries the whole transaction up to 3 times on IntegrityError
```

### 3.6 `app/core/stubs.py`

```python
class LoggingNotifier:                 # Notifier; logs and stores sent messages in .sent for tests
    sent: list[tuple[Channel, str, list[OutgoingMessage]]]
    async def send(self, channel, user_id, messages) -> bool: ...
class NullSink:                        # OrderSink; returns SinkResult(True, False)
class CodOnlyPaymentService:           # PaymentService; COD only, calls orders.confirm_cod
    def __init__(self, orders: "OrderService") -> None: ...
class StaticNLU:                       # NLU; returns Intent.UNKNOWN (or a scripted result list for tests)
    def __init__(self, scripted: dict[str, NLUResult] | None = None) -> None: ...
    def reload_menu(self, menu: Menu) -> None: ...   # no-op
```

### 3.7 Factory stubs (phase 0 creates; owning workstream replaces the body, keeps the signature)

```python
# app/channels/registry.py
def build_notifier(settings: Settings, http: httpx.AsyncClient,
                   session_factory: sessionmaker, budget: MessageBudget) -> Notifier: ...
#   phase 0: return LoggingNotifier()
# app/ai/nlu.py
def build_nlu(settings: Settings, http: httpx.AsyncClient, menu: Menu, faq_text: str) -> NLU: ...
#   phase 0: return StaticNLU()
# app/kitchen/sink.py
def build_order_sink(settings: Settings) -> OrderSink: ...
#   phase 0: return NullSink()
# app/payments/service.py
def build_payment_service(settings: Settings, http: httpx.AsyncClient,
                          orders: OrderService, session_factory: sessionmaker) -> PaymentService: ...
#   phase 0: return CodOnlyPaymentService(orders)
```

Stub routers: `app/web/webhooks.py`, `app/web/payment_routes.py`, `app/web/kitchen_routes.py` each define `router = APIRouter()` (empty).

### 3.8 `app/container.py`

```python
@dataclass
class Container:
    settings: Settings
    http: httpx.AsyncClient
    engine_db: Engine
    session_factory: sessionmaker[Session]
    menu: Menu
    faq_text: str
    budget: MessageBudget
    notifier: Notifier
    sink: OrderSink
    orders: OrderService
    payments: PaymentService
    nlu: NLU
    engine: ConversationEngine
    templates: Jinja2Templates          # app/templates

    def reload_menu(self, menu: Menu) -> None: ...
        # core-owned; the ONLY way to swap the menu at runtime:
        # self.menu = menu; self.engine.reload_menu(menu); self.orders.reload_menu(menu); self.nlu.reload_menu(menu)

def build_container(settings: Settings | None = None, *,
                    notifier: Notifier | None = None,
                    sink: OrderSink | None = None,
                    nlu: NLU | None = None,
                    payments_factory: Callable[[OrderService], PaymentService] | None = None,
                    http: httpx.AsyncClient | None = None) -> Container: ...
```

Construction order: settings → http → db engine/session factory/init_db → menu (`Menu.load`) + faq text → budget → notifier → sink → orders → payments → nlu → engine. Overrides replace the factory result (used by tests and the CLI).

### 3.9 `app/main.py`

```python
def create_app(container: Container | None = None) -> FastAPI: ...
app = create_app()   # NOT at import time in tests: use `create_app(container)`; uvicorn target is "app.main:app"
```

* Lifespan: build container if not given, `app.state.container = container`, start `_periodic_loop` task (every 60 s: `await container.payments.reconcile()`, `await container.orders.retry_pending_excel()`, `repo.purge_processed` once a day; every job in its own try/except), close http client on shutdown.
* Routers: `health.router`, `webhooks.router`, `payment_routes.router`, `kitchen_routes.router`; mount `/static`.
* Startup: if `settings.kitchen_password` is empty, set it to `secrets.token_urlsafe(12)` and log once at WARNING: `Kitchen password not set; generated: <pw>` (Basic auth is never disabled).
* Middleware (`app/web/middleware.py`, core): `TunnelGuardMiddleware` — if the request has a `CF-Connecting-IP` header and its path does not start with `/webhooks/` or `/pay/` and is not `/healthz`, return `404` without calling the route.
* Dependency helper used by all routers lives in **`app/web/deps.py`** (core): `def get_container(request: Request) -> Container` (returns `request.app.state.container`). Routers import it from there, never from `app.main`.
* Run only with `uvicorn app.main:app --workers 1` (locks are in-process).
* Periodic loop jobs: `payments.reconcile()` (which also calls `orders.expire_unpaid(...)`), `orders.retry_pending_excel()`, daily `repo.purge_processed`.

---

## 4. Workstream specs

### 4.1 `feature/core` (Core)

**Owns**: everything marked core in §2.

#### `app/core/menu.py`

```python
class MenuError(ValueError): ...

@dataclass(frozen=True, slots=True)
class MenuItem:
    code: str               # ^[A-Z0-9-]{2,40}$ unique
    name: str               # <= 24 chars (WhatsApp row title)
    category_id: str
    price: int              # NPR > 0
    description: str = ""   # <= 72 chars
    aliases: tuple[str, ...] = ()
    available: bool = True
    veg: bool = False

@dataclass(frozen=True, slots=True)
class Category:
    id: str                 # ^[a-z0-9_]{2,20}$
    title: str              # <= 20 chars
    items: tuple[MenuItem, ...]

class Menu:
    currency: str
    categories: tuple[Category, ...]
    version: str            # sha1 of file content, first 8 chars
    @classmethod
    def load(cls, path: Path | str) -> "Menu": ...      # validates; raises MenuError
    def get_item(self, code: str) -> MenuItem | None: ...
    def get_category(self, category_id: str) -> Category | None: ...
    def available_categories(self) -> list[Category]: ...   # with >= 1 available item
    def available_items(self, category_id: str) -> list[MenuItem]: ...
    def search(self, text: str, limit: int = 5) -> list[tuple[MenuItem, float]]: ...  # alias/name match, difflib ratio
    def prompt_block(self) -> str: ...  # "CODE | Name | Rs price | aliases" one per line, available only
```

Validation: ≤ 9 categories, ≤ 9 available items per category (so a WhatsApp list fits items + "Back"), unique codes, length limits above.

`data/menu.yaml` (seed menu; owner will replace later):

```yaml
currency: NPR
categories:
  - id: momo
    title: Momo
    items:
      - {code: MOMO-CHK-STEAM, name: Chicken Steam Momo, price: 220, description: "10 pcs with tomato achar", aliases: [chicken momo, kukhura momo, c steam]}
      - {code: MOMO-BUFF-STEAM, name: Buff Steam Momo, price: 200, description: "10 pcs with tomato achar", aliases: [buff momo, buff steam]}
      - {code: MOMO-VEG-STEAM, name: Veg Steam Momo, price: 170, veg: true, description: "10 pcs, cabbage and paneer", aliases: [veg momo]}
      - {code: MOMO-CHK-JHOL, name: Chicken Jhol Momo, price: 260, description: "In spicy sesame soup", aliases: [jhol momo, jhol]}
      - {code: MOMO-CHK-C, name: Chicken C-Momo, price: 280, description: "Chilli tossed, hot", aliases: [c momo, chilli momo]}
      - {code: MOMO-CHK-FRY, name: Chicken Fried Momo, price: 250, description: "Deep fried, 10 pcs", aliases: [fried momo, fry momo]}
  - id: chowmein
    title: Chowmein
    items:
      - {code: CHOW-CHK, name: Chicken Chowmein, price: 200, aliases: [chicken chowmein, chowmin]}
      - {code: CHOW-BUFF, name: Buff Chowmein, price: 190, aliases: [buff chowmein]}
      - {code: CHOW-EGG, name: Egg Chowmein, price: 180, aliases: [egg chowmein, anda chowmein]}
      - {code: CHOW-VEG, name: Veg Chowmein, price: 160, veg: true, aliases: [veg chowmein]}
  - id: thakali
    title: Thakali Set
    items:
      - {code: THAK-VEG, name: Veg Thakali Set, price: 350, veg: true, description: "Rice, dal, tarkari, saag, achar", aliases: [veg thali, dal bhat, veg khana]}
      - {code: THAK-CHK, name: Chicken Thakali Set, price: 480, description: "With chicken curry", aliases: [chicken thali, chicken khana set]}
      - {code: THAK-MUT, name: Mutton Thakali Set, price: 650, description: "With khasi curry", aliases: [mutton thali, khasi set]}
  - id: sekuwa
    title: Sekuwa & Grill
    items:
      - {code: SEK-CHK, name: Chicken Sekuwa, price: 350, description: "Plate, with puffed rice", aliases: [chicken sekuwa, kukhura sekuwa]}
      - {code: SEK-BUFF, name: Buff Sekuwa, price: 380, aliases: [buff sekuwa]}
      - {code: SEK-MUT, name: Mutton Sekuwa, price: 550, aliases: [mutton sekuwa, khasi sekuwa]}
  - id: snacks
    title: Newari & Snacks
    items:
      - {code: SNK-CHOILA, name: Chicken Choila, price: 300, aliases: [choila]}
      - {code: SNK-SAMAY, name: Samay Baji Set, price: 380, aliases: [samay baji, samaybaji]}
      - {code: SNK-SUKUTI, name: Buff Sukuti, price: 400, aliases: [sukuti]}
      - {code: SNK-ALOO, name: Aloo Sadeko, price: 150, veg: true, aliases: [aloo sadeko, alu sadeko]}
  - id: drinks
    title: Drinks
    items:
      - {code: DRK-COKE, name: Coke 500ml, price: 80, aliases: [coke, coca cola]}
      - {code: DRK-LASSI, name: Sweet Lassi, price: 120, aliases: [lassi]}
      - {code: DRK-TEA, name: Milk Tea, price: 40, aliases: [chiya, tea, milk tea]}
      - {code: DRK-WATER, name: Mineral Water 1L, price: 30, aliases: [water, pani]}
  - id: dessert
    title: Dessert
    items:
      - {code: DES-JUJU, name: Juju Dhau, price: 120, aliases: [juju dhau, dahi, curd]}
      - {code: DES-SELROTI, name: Sel Roti (2 pcs), price: 80, aliases: [sel roti, selroti]}
```

`data/faq.md`: `## <topic>` sections with a `keywords:` line then the answer (delivery areas inside Kathmandu valley Ring Road, delivery time 30–45 min, opening hours, payment options, spice level on request, allergens, bulk/party orders → call, refund policy). The keyword NLU uses the `keywords:` line; the LLM gets the whole file.

#### `app/core/cart.py`

```python
MAX_QTY = 20
MAX_LINES = 15

@dataclass(slots=True)
class CartLine:
    code: str
    qty: int

@dataclass(frozen=True, slots=True)
class PricedLine:
    item: MenuItem
    qty: int
    line_total: int

@dataclass(frozen=True, slots=True)
class PricedCart:
    lines: tuple[PricedLine, ...]
    subtotal: int
    delivery_fee: int
    total: int

class Cart:
    lines: list[CartLine]
    @classmethod
    def from_json(cls, raw: str | None) -> "Cart": ...
    def to_json(self) -> str: ...
    def add(self, code: str, qty: int) -> None: ...     # merges same code, clamps to MAX_QTY
    def set_qty(self, code: str, qty: int) -> None: ... # 0 removes
    def remove(self, code: str) -> None: ...
    def clear(self) -> None: ...
    def is_empty(self) -> bool: ...
    def drop_unavailable(self, menu: Menu) -> list[str]: ...  # returns removed codes
    def price(self, menu: Menu, settings: Settings) -> PricedCart: ...

def delivery_fee(subtotal: int, settings: Settings) -> int: ...
```

#### `app/core/validators.py`

```python
def normalize_np_phone(text: str) -> str | None: ...   # accepts +977/977/0 prefixes, spaces, dashes; returns 10 digits matching 9[678]XXXXXXXX or None
def phone_from_wa_id(wa_id: str) -> str | None: ...
def clean_name(text: str) -> str | None: ...           # 2..60 chars, letters/spaces/.'-, title-case
def clean_address(text: str) -> str | None: ...        # 8..300 chars, control chars stripped
def parse_quantity(text: str) -> int | None: ...       # "2", "two", "dui", "2 plate" -> 2 ; 1..20
def parse_option_index(text: str, n_options: int) -> int | None: ...  # "1".."10" -> 0-based
def mask_phone(phone: str) -> str: ...                 # 98******12
```

#### `app/core/clock.py`

```python
def utcnow() -> datetime: ...
def to_local(dt: datetime, tz: str) -> datetime: ...
def local_today(tz: str) -> date: ...
def parse_open_hours(spec: str) -> tuple[time, time]: ...
def is_open(now: datetime, settings: Settings) -> bool: ...
def opening_text(settings: Settings) -> str: ...      # "10:00 AM - 9:30 PM"
```

#### `app/core/text.py`

All customer copy as functions returning `str` (and the few `Option` lists), so tone is consistent and testable. Required functions (names fixed, other workstreams call them):

```python
def greeting(kitchen_name: str, customer_name: str | None) -> str: ...
def order_summary(order: OrderView) -> str: ...        # multi-line: ref, lines, totals, payment, address
def cart_summary(priced: PricedCart) -> str: ...
def payment_options(methods: list[PaymentMethod]) -> list[Option]: ...  # titles: "Cash on Delivery", "eSewa", "Khalti", "Fonepay QR"
def status_update(order: OrderView) -> str: ...        # per OrderStatus
def payment_received(order: OrderView) -> str: ...
def payment_failed(order: OrderView, reason: str | None) -> str: ...
def closed_now(settings: Settings) -> str: ...
def generic_error() -> str: ...
def handoff(kitchen_phone: str | None) -> str: ...
def handoff_cancel(order: OrderView, kitchen_phone: str | None) -> str: ...   # "already confirmed, call ..."
def order_expired(order: OrderView) -> str: ...                              # unpaid timeout notice
```

Style: short, friendly, English with "Namaste" / "Dhanyabad"; prices as `Rs 640` (thousands separator `Rs 1,250`); no emojis required (allowed sparingly, ≤1 per message).

#### `app/core/render_text.py`

```python
def render_plain(msg: OutgoingMessage, *, numbered: bool = True) -> str: ...
#   text + "\n1. Title - description\n2. ..." + url line; used by CLI, IG/Messenger list fallback, logs
```

#### `app/core/budget.py`

```python
@dataclass(frozen=True, slots=True)
class BudgetStatus:
    channel: Channel
    used: int
    free_quota: int | None     # None = unlimited/free channel
    warn: bool
    lean: bool

class MessageBudget:
    def __init__(self, session_factory: sessionmaker, settings: Settings,
                 clock: Callable[[], datetime] = utcnow) -> None: ...
    def record(self, channel: Channel, user_id: str, kind: str, ok: bool,
               error: str | None = None, api_calls: int = 1) -> None: ...   # one OutboundLog row per api call; billable = channel is WHATSAPP and ok
    def used_this_month(self, channel: Channel) -> int: ...                 # billable ok rows, UTC month; cached 30 s
    def lean_mode(self, channel: Channel) -> bool: ...
    def status(self) -> list[BudgetStatus]: ...
```

#### `app/core/locks.py`

```python
def user_lock(channel: Channel, user_id: str) -> asyncio.Lock: ...
    # module-level WeakValueDictionary[(channel, user_id)] -> asyncio.Lock; same key -> same lock while referenced
```

Users: `app/web/webhooks.py::process_message` (whole handling of one inbound message) and `OrderService.mark_paid`, `mark_payment_failed`, `expire_unpaid` (around their DB + session-state update, sink and notify). `asyncio.Lock` is not re-entrant, so OrderService methods the **engine** calls while already holding the lock (`create_order`, `confirm_cod`, `change_method`, `set_payment_pending`, `set_payment_claimed`, `cancel`) must **not** take it.

#### `app/core/orders.py`

```python
class InvalidTransition(ValueError): ...

ALLOWED: dict[OrderStatus, set[OrderStatus]]   # awaiting_payment->{confirmed,cancelled}; confirmed->{preparing,cancelled}; preparing->{ready,cancelled}; ready->{out_for_delivery,delivered,cancelled}; out_for_delivery->{delivered}

class OrderService:
    def __init__(self, *, settings: Settings, session_factory: sessionmaker, menu: Menu,
                 sink: OrderSink, notifier: Notifier,
                 clock: Callable[[], datetime] = utcnow) -> None: ...

    def create_order(self, *, channel: Channel, user_id: str, cart: Cart,
                     name: str, phone: str, address: str, note: str | None,
                     method: PaymentMethod, source_message_id: str | None = None) -> OrderView: ...
        # status AWAITING_PAYMENT, payment_status UNPAID; snapshots prices; updates Customer name/phone/address
        # if an order with this source_message_id exists -> return it (replay guard)
        # next_order_ref inside the same BEGIN IMMEDIATE transaction; retry up to 3x on IntegrityError
    def reload_menu(self, menu: Menu) -> None: ...
    def get(self, order_id: int) -> OrderView | None: ...
    def get_by_ref(self, order_ref: str) -> OrderView | None: ...
    def latest_for_user(self, channel: Channel, user_id: str) -> OrderView | None: ...
    def list_board(self, local_day: date) -> list[OrderView]: ...   # all non-final + today's final
    def today_stats(self) -> tuple[int, int]: ...                   # (count, revenue) of non-cancelled today

    async def confirm_cod(self, order_id: int) -> OrderView: ...
        # payment_status COD_DUE, then _confirm(); returns view (engine sends the summary itself)
    async def _confirm(self, order_id: int) -> OrderView: ...
        # UPDATE orders SET status='confirmed', confirmed_at=:now, updated_at=:now
        #   WHERE id=:id AND confirmed_at IS NULL
        # commit; ONLY if rowcount == 1: await sink.on_order_confirmed(view) and store
        # excel_written / print_count / last_printed_at / print_error from the SinkResult
    async def mark_paid(self, order_id: int, *, method: PaymentMethod,
                        payment_ref: str, notify: bool = True) -> OrderView: ...
        # under locks.user_lock(order.channel, order.channel_user_id); rules in ARCHITECTURE §8.5:
        #   payment_ref == paid_ref -> no-op
        #   already PAID (other ref) or CANCELLED -> payment_alert="DOUBLE PAYMENT - refund", log ERROR, nothing else
        #   unpaid, method != payment_method -> payment_method = method, continue
        #   else PAID, paid_ref=payment_ref, _confirm(); session -> ORDER_PLACED only if
        #   session.context.pending_order_id == order_id; notify=True sends text.payment_received(order)
    async def mark_payment_failed(self, order_id: int, *, payment_ref: str | None = None,
                                  reason: str | None = None, notify: bool = True) -> OrderView: ...
        # under user_lock; NO-OP (returns current view) if order is PAID/confirmed/cancelled or
        # payment_ref is given and is not the order's latest payments row (highest id).
        # else payment_status FAILED (order stays AWAITING_PAYMENT); session -> CHOOSE_PAYMENT only if
        # context.pending_order_id == order_id; notify sends text.payment_failed + payment options
    def set_payment_pending(self, order_id: int) -> None: ...      # payment_status PENDING (only from UNPAID/FAILED)
    def set_payment_claimed(self, order_id: int) -> None: ...      # orders.payment_claimed = True (Fonepay "I have paid")
    def clear_payment_alert(self, order_id: int) -> None: ...      # kitchen "Clear alert" button
    def change_method(self, order_id: int, method: PaymentMethod) -> OrderView: ...
        # only while AWAITING_PAYMENT and unpaid; resets payment_status UNPAID, payment_claimed False
    async def expire_unpaid(self, *, older_than_minutes: int) -> int: ...
        # AWAITING_PAYMENT, payment_status in (UNPAID, PENDING, FAILED), payment_claimed False,
        # created_at older than the limit -> per order under user_lock: CANCELLED, notify customer,
        # session -> IDLE if pending_order_id matches. Returns count.
    async def set_status(self, order_id: int, status: OrderStatus,
                         *, notify: bool = True) -> OrderView: ...  # validates ALLOWED; notifies if status in settings.notify_statuses(channel) (optional=True msgs)
    async def cancel(self, order_id: int, *, reason: str | None = None,
                     notify: bool = True) -> OrderView: ...
    async def reprint(self, order_id: int) -> SinkResult: ...
    async def retry_pending_excel(self) -> int: ...                 # confirmed orders with excel_written False
```

Sink results update `excel_written`, `print_count`, `last_printed_at`, `print_error` (set from `SinkResult.print_error`, cleared when `printed`). `reprint` and `retry_pending_excel` do the same.

#### `app/core/conversation.py`

```python
class ConversationEngine:
    def __init__(self, *, settings: Settings, session_factory: sessionmaker, menu: Menu,
                 nlu: NLU, payments: PaymentService, orders: OrderService,
                 budget: MessageBudget, clock: Callable[[], datetime] = utcnow) -> None: ...

    async def handle(self, msg: IncomingMessage) -> list[OutgoingMessage]: ...
    def reload_menu(self, menu: Menu) -> None: ...
```

Behaviour requirements (tests must cover each):

1. Load/create customer + session, `touch_inbound`, handle session timeout.
2. If `context.handoff_until > now` → return `[]` (staff are talking), except the `menu` command which ends hand-off.
3. Order of matching: payload (`msg.payload`) → global command words → typed option index against `last_options` → state parser → NLU.
4. Every returned message obeys the engine rules in ARCHITECTURE §6 (≤10 options, titles ≤20, ≤2 messages). Add an internal `_check(msgs)` assertion used in tests.
5. Store `last_options_json` from the last returned message that has options.
6. Prompts per state (one message each):
   * `IDLE` greeting: `text.greeting(...)` + options `[View Menu (MENU), My Cart (CART:view) if cart, Order Status (STATUS) if any order]`.
   * `BROWSE_CATEGORIES`: list style, header "Menu", one row per category (description = "N items, from Rs X"), plus "View cart" row when cart non-empty.
   * `BROWSE_ITEMS`: list, rows = items (title = name ≤24 → truncated to 20 for title, description = `Rs 220 · 10 pcs with achar` ≤72) + "Back" row (`NAV:back`).
   * `CHOOSE_QTY`: "How many *Chicken Steam Momo* (Rs 220)? Type a number or tap." buttons `1`,`2`,`3`.
   * `CART_REVIEW`: `text.cart_summary` + options `Checkout` (`CART:checkout`), `Add more` (`CART:add_more`), `Edit cart` (`CART:edit`), `Clear cart` (`CART:clear`) — 4 options, so WhatsApp renders a list.
   * `EDIT_CART`: list of cart lines as `LINE:<item_code>` (title = item name ≤20, description = `x2 · Rs 440`) + `Back` (`NAV:back` → `CART_REVIEW`). `LINE:<code>` → `CHOOSE_QTY` with `context.qty_item=<code>`, `context.qty_mode="set"`: "How many *Chicken Steam Momo*? (now 2)" buttons `1`, `2`, `Remove` (`QTY:0`); typed 0–20 accepted. `QTY:0` → `cart.remove`, `QTY:n` → `cart.set_qty`, then `CART_REVIEW` (or `IDLE` greeting with "Cart is empty" if the last line was removed). In add mode (from `ITEM:<code>`) `QTY:0`/typed 0 is rejected.
   * Checkout: if closed → `text.closed_now`. If subtotal < `MIN_ORDER_NPR` → say how much more is needed + `Add more`. If customer has saved name/phone/address → `CONFIRM_DETAILS` with buttons `Yes, deliver here` / `Change`.
   * `ASK_NAME` → `ASK_PHONE` (WhatsApp: button `Use this number` = `PHONE:use_wa` with the masked number) → `ASK_ADDRESS` ("Send full address with landmark, e.g. *Baneshwor, near Everest Bank*") → `CHOOSE_PAYMENT` (options from `payments.available_methods()`).
   * `CONFIRM_ORDER`: full summary + buttons `Confirm order` (`CONFIRM:yes`) / `Edit cart` (`CONFIRM:edit`). A typed note (e.g. "less spicy") in this state is saved as order note and the prompt re-shown.
   * On `CONFIRM:yes`: `orders.create_order(..., source_message_id=msg.message_id)` → `payments.start(order)` → return `PaymentStart.messages` (state `ORDER_PLACED` if `confirmed_now` else `AWAITING_PAYMENT`, `context.pending_order_id` set). Cart cleared after order creation.
   * `AWAITING_PAYMENT`: `PAID:fonepay` or media → `orders.set_payment_claimed` + "Thanks, staff will verify shortly"; `PAY:change` (or typed "change") → `CHOOSE_PAYMENT`, **keeping** `context.pending_order_id`; anything else → reminder with the same pay link options.
   * **Payment retry, never a second order**: in `CHOOSE_PAYMENT`, if `context.pending_order_id` is set and that order is still `AWAITING_PAYMENT` and unpaid → `orders.change_method(order_id, method)` then `payments.start(existing_order_view)` (skip `CONFIRM_ORDER`). Only when `pending_order_id` is unset (or that order is no longer awaiting payment) does checkout lead to `CONFIRM_ORDER` and `create_order`.
   * **Session timeout** is not applied while state is `AWAITING_PAYMENT` (ARCHITECTURE §5).
   * **`cancel` command**: in `AWAITING_PAYMENT` with an unpaid pending order → `await orders.cancel(order_id, reason="customer", notify=False)`, reply "Order CK-… cancelled.", clear context → `IDLE`. If the latest order is already confirmed (paid or COD, status not delivered/cancelled) → do not cancel; reply `text.handoff_cancel(order, kitchen_phone)` ("already confirmed, please call …"). Otherwise clear cart & context → `IDLE`.
   * `STATUS` → latest order `text.status_update`.
7. NLU results: `ADD_ITEMS` → add all → `CART_REVIEW` reply prefixed "Added …"; `FAQ` → answer text + options of the current state's prompt (one combined message, never two); `UNKNOWN` → "Sorry, I didn't get that." + current state's prompt options.
8. Exceptions → log, `text.generic_error()`, state → `IDLE`, cart kept.
9. **Message claim**: at the start, `repo.is_processed(msg.message_id)` → return `[]`. All DB writes of the handling that belong to the session (state, cart, context, last_options, `touch_inbound`) are saved at the end in **one** transaction together with `repo.claim_message_id(...)`; if the claim returns False, roll back and return `[]`. No `Session` is held across the NLU / payments / orders awaits (load → release → await → write).

#### Core tests (`tests/core/`)
`test_menu.py`, `test_cart.py`, `test_validators.py`, `test_clock.py`, `test_budget.py`, `test_orders.py` (transitions; idempotent mark_paid with same ref; second ref / paid-after-cancel → `payment_alert`; mark_payment_failed no-op for paid order and for non-latest attempt; concurrent `_confirm` runs sink once; `expire_unpaid` skips claimed orders; next_order_ref retry), `test_locks.py`, `test_conversation.py` (full COD order by payloads; by typed numbers; NLU add_items shortcut with `StaticNLU(scripted=...)`; saved details shortcut; min order; closed hours with fixed clock; hand-off; duplicate CONFIRM tap doesn't create 2 orders; replayed message id handled once; cart edit with `LINE:`/`QTY:0`; payment change reuses the pending order; timeout keeps `AWAITING_PAYMENT`; cancel while awaiting payment cancels the unpaid order; cancel after confirmation gives the hand-off text; late `mark_paid` for an old order does not move the session), `test_seed.py`, `test_chat_cli.py` (scripted stdin).

#### `scripts/seed.py`

```
python -m scripts.seed [--reset] [--orders N=12] [--with-excel] [--check-menu]
```
`--reset` deletes `data/kitchen.db` (asks for `--yes` in prod). Creates DB, 5 demo customers (Nepali names, `98000000xx` phones, Kathmandu/Lalitpur addresses), N orders today spread over all statuses and payment methods, matching `payments` rows. `--with-excel` runs the real sink's Excel writer for confirmed orders (imports `app.kitchen.sink.build_order_sink`). `--check-menu` validates `menu.yaml` and prints a table. Deterministic (`random.Random(42)`).

#### `scripts/chat_cli.py`

```
python -m scripts.chat_cli [--channel whatsapp|messenger|instagram|cli] [--user demo1] [--no-llm] [--reset]
```
REPL: reads a line, wraps it into `IncomingMessage` (a line starting with `/` is sent as payload, e.g. `/CAT:momo`; a bare number is sent as text so the typed-option path is exercised). Prints each reply via `render_plain`, plus `[would send N WhatsApp API call(s)]`. Uses `build_container` with `LoggingNotifier`, real payments/sink factories (file printer), real NLU unless `--no-llm`. Commands: `:state`, `:cart`, `:quit`.

---

### 4.2 `feature/meta-channels` (Meta Channels & AI)

**Owns**: `app/channels/*`, `app/ai/*`, `app/web/webhooks.py`, `scripts/simulate_webhook.py`, `docs/META_SETUP.md`, `tests/channels/`, `tests/ai/`, `tests/web/test_webhooks.py`, `tests/fixtures/webhooks/`.

#### `app/channels/base.py`

```python
GRAPH_FB = "https://graph.facebook.com"
GRAPH_IG = "https://graph.instagram.com"

def verify_meta_signature(app_secret: str, raw_body: bytes, header: str | None) -> bool: ...
    # header "sha256=<hex>"; hmac.compare_digest; False if secret empty or header missing
def truncate(text: str, limit: int) -> str: ...            # adds "…" when cut
def truncate_utf8(text: str, max_bytes: int) -> str: ...

class ChannelAdapter(ABC):
    channel: ClassVar[Channel]
    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None: ...
    @property
    @abstractmethod
    def enabled(self) -> bool: ...
    @abstractmethod
    def app_secret(self) -> str: ...
    @abstractmethod
    def parse(self, payload: dict[str, Any]) -> list[IncomingMessage]: ...
    @abstractmethod
    def render(self, user_id: str, msg: OutgoingMessage) -> list[dict[str, Any]]: ...
        # pure; returns full JSON request bodies in send order (tested with snapshots)
    async def send(self, user_id: str, msg: OutgoingMessage) -> SendResult: ...
        # posts each body; retry once on 5xx/timeout (1 s); never raises
    async def mark_read(self, msg: IncomingMessage) -> None: ...   # default no-op
    @abstractmethod
    def endpoint(self) -> str: ...
    @abstractmethod
    def auth_headers(self) -> dict[str, str]: ...
```

#### Adapters

* `MessengerAdapter` (`messenger.py`): endpoint `{GRAPH_FB}/{v}/me/messages`, `Authorization: Bearer <page token>`. Body `{"recipient":{"id":psid},"messaging_type":"RESPONSE","message":{...}}`. Text ≤2000; quick replies `{"content_type":"text","title":≤20,"payload":id}` (≤13); when options have descriptions, append numbered lines to text (use `render_plain`). `url_button` → `{"attachment":{"type":"template","payload":{"template_type":"button","text":≤640,"buttons":[{"type":"web_url","url":..,"title":..}]}}}`. `image_path`: no media uploads in v1. **Decision**: payments-kitchen exposes `GET /pay/fonepay/qr.png` (public via tunnel); adapters send images by URL (`attachment.type=image`, `payload.url`, Messenger/IG) or by `link` (WhatsApp `image.link`). So `image_path` holds a **public URL path** (e.g. `/pay/fonepay/qr.png`); adapters prefix `PUBLIC_BASE_URL`. Parse `object=="page"`: `entry[].messaging[]` → `message.text`, `message.quick_reply.payload`, `postback.payload`, `message.attachments` (image → media); skip `message.is_echo`, `delivery`, `read`. `message_id` = `message.mid` or `postback.mid`; fallback `f"{sender}:{timestamp}"`.
* `InstagramAdapter` (`instagram.py`): same body format. `INSTAGRAM_API_MODE=instagram_login` → `{GRAPH_IG}/{v}/me/messages` + IG token; `facebook_login` → `{GRAPH_FB}/{v}/me/messages` + page token. Text ≤1000 **bytes**. Quick replies (≤13, title ≤20). `url_button` → append URL to text. Images → `attachment` image by URL. Parse `object=="instagram"` with the same `messaging[]` shape; also accept `changes[]` shape defensively (`field=="messages"`). Skip `is_echo`, `read`, reactions.
* `WhatsAppAdapter` (`whatsapp.py`): endpoint `{GRAPH_FB}/{v}/{PHONE_NUMBER_ID}/messages`, Bearer token. Base body `{"messaging_product":"whatsapp","recipient_type":"individual","to":wa_id}`.
  * no options, no url → `{"type":"text","text":{"body":≤4096,"preview_url":false}}`
  * `url_button` → `{"type":"interactive","interactive":{"type":"cta_url","body":{"text":≤1024},"action":{"name":"cta_url","parameters":{"display_text":≤20,"url":url}}}}`
  * options: `style=="buttons"` or (`auto` and ≤3 options and no descriptions) → `interactive.type="button"`, `action.buttons=[{"type":"reply","reply":{"id","title"≤20}}]`, body ≤1024; else `interactive.type="list"`, `action={"button":list_button≤20,"sections":[{"title":header or "Options"≤24,"rows":[{"id","title"≤24,"description"≤72}]}]}` (≤10 rows).
  * `header`/`footer` → `{"type":"text","text":≤60}` / `{"text":≤60}`.
  * `image_path` → `{"type":"image","image":{"link":PUBLIC_BASE_URL+path,"caption":text≤1024}}` and the options (if any) are dropped into a following interactive message only if non-empty (2 calls; the engine keeps Fonepay to 1 image + 1 buttons message).
  * Parse `object=="whatsapp_business_account"` → `entry[].changes[].value.messages[]`: `text.body`; `interactive.button_reply.id/title`; `interactive.list_reply.id/title`; `button.payload` (template quick reply); `image` → media; others → unsupported. `profile_name` from `value.contacts[0].profile.name`. Ignore `value.statuses`.
  * `mark_read`: `{"messaging_product":"whatsapp","status":"read","message_id":wamid}` when `WHATSAPP_MARK_READ`; not counted as billable.

#### `app/channels/registry.py`

```python
class ChannelRegistry:   # implements Notifier
    def __init__(self, settings: Settings, http: httpx.AsyncClient,
                 session_factory: sessionmaker, budget: MessageBudget,
                 adapters: dict[Channel, ChannelAdapter] | None = None) -> None: ...
    def adapter(self, channel: Channel) -> ChannelAdapter | None: ...
    async def send(self, channel: Channel, user_id: str,
                   messages: list[OutgoingMessage]) -> bool: ...
        # drops messages with optional=True when budget.lean_mode(channel);
        # refuses (returns False, logs) if outside 24 h window (repo.within_window);
        # records every API call in budget; Channel.CLI -> no-op True

def build_notifier(...) -> Notifier: ...   # returns ChannelRegistry
```

#### `app/web/webhooks.py`

```
GET  /webhooks/{channel}        channel in messenger|instagram|whatsapp → hub handshake
POST /webhooks/{channel}        raw body → signature check (adapter.app_secret()) → 403 on fail
                                → adapter.parse → for each msg: BackgroundTasks(process_message)   (no claim here)
                                → 200 "EVENT_RECEIVED"
```

```python
async def process_message(container: Container, msg: IncomingMessage) -> None: ...
    # async with app.core.locks.user_lock(msg.channel, msg.user_id):
    #     adapter.mark_read(msg); replies = await container.engine.handle(msg)   # engine checks + claims the id (§4.1 item 9)
    #     if replies: await container.notifier.send(...)
```

Duplicate deliveries are filtered inside `engine.handle`, so a crash between ack and handling does not leave the id claimed (ARCHITECTURE §11 documents the exact behaviour).

Disabled channel → 404 on both routes. Body > 1 MB → 413.

#### AI (`app/ai/`)

```python
# llm.py
class LLMError(RuntimeError): ...
class LLMClient(Protocol):
    async def complete_json(self, system: str, user: str) -> dict[str, Any]: ...  # raises LLMError
class OllamaClient:          # POST {base}/api/chat, stream false, format "json", options.temperature 0.1
    def __init__(self, http: httpx.AsyncClient, base_url: str, model: str, timeout: float) -> None: ...
    async def health(self) -> bool: ...                    # GET {base}/api/tags, model present
class OpenAICompatClient:    # POST {base}/chat/completions, response_format json_object
    def __init__(self, http: httpx.AsyncClient, base_url: str, api_key: str, model: str, timeout: float) -> None: ...
def build_llm(settings: Settings, http: httpx.AsyncClient) -> LLMClient | None: ...  # None when provider "none"

# prompts.py
def system_prompt(kitchen_name: str, menu_block: str, faq_text: str) -> str: ...
def user_prompt(text: str, ctx: NLUContext) -> str: ...
# JSON schema the model must return: {"intent": one of Intent values, "items": [{"code": str, "qty": int}], "answer": str|null}

# keyword.py
class KeywordNLU:            # NLU; deterministic, no network
    def __init__(self, menu: Menu, faq_text: str) -> None: ...
    def reload_menu(self, menu: Menu) -> None: ...
    async def understand(self, text: str, ctx: NLUContext) -> NLUResult: ...
    # greetings (hi, hello, namaste, hey), menu words (menu, khana, food, ke cha), cart, checkout (order, checkout, confirm),
    # status (status, kaha pugyo, where), handoff (call, staff, human), cancel;
    # items: menu.search over n-grams + parse quantities ("2 chicken momo", "dui plate momo", "momo x2");
    # faq: best section by keyword overlap (>= 1 hit) -> answer text

# nlu.py
class LLMNLU:                # NLU with fallback + circuit breaker (3 failures -> 5 min skip)
    def __init__(self, llm: LLMClient, fallback: KeywordNLU, menu: Menu, faq_text: str,
                 settings: Settings, clock: Callable[[], datetime] = utcnow) -> None: ...
    async def understand(self, text: str, ctx: NLUContext) -> NLUResult: ...
    def reload_menu(self, menu: Menu) -> None: ...   # swaps menu + prompt block, calls fallback.reload_menu
    # Try keyword first for exact payload-like/very short texts (<= 2 words matching a command); else LLM; validate; fallback on any error
def build_nlu(settings, http, menu, faq_text) -> NLU: ...
```

#### `scripts/simulate_webhook.py`

```
python -m scripts.simulate_webhook --channel whatsapp --user 9779800000001 --text "2 chicken momo" [--payload CAT:momo] [--url http://127.0.0.1:8000]
```
Builds a realistic payload, signs it with `META_APP_SECRET`, POSTs it. Lets QA test the full HTTP path without Meta.

#### Tests
Adapter `parse` on fixture JSON for each event type (text, quick reply, postback, button_reply, list_reply, image, echo, statuses); `render` snapshots and limit enforcement (long titles truncated, 10 rows, IG 1000-byte limit with Devanagari text); signature valid/invalid/missing; handshake; duplicate message id processed once (respx-mocked Graph API asserts one send); lean mode drops optional; 24 h window refusal; Ollama mocked JSON → result; invalid JSON / timeout → keyword fallback; circuit breaker; KeywordNLU cases incl. romanised Nepali.

#### `docs/META_SETUP.md` (owner checklist)
Meta Business Portfolio + business verification; developer app (type Business); add Messenger, Instagram, WhatsApp products; Facebook Page linked to Instagram professional account; webhook URLs `https://<host>/webhooks/messenger|instagram|whatsapp` with verify token; subscribed fields (Messenger: `messages`, `messaging_postbacks`; Instagram: `messages`, `messaging_postbacks`; WhatsApp: `messages`); long-lived Page token; Instagram token (Instagram Login) and its app secret; WhatsApp: add real number, display name, System User permanent token with `whatsapp_business_messaging` + `whatsapp_business_management`, phone number id; App Review / Advanced Access for `pages_messaging`, `instagram_business_manage_messages` (or `instagram_manage_messages`) — needed to message people without an app role; privacy policy URL requirement (suggest a free GitHub Pages page); test with app-role accounts first; WhatsApp pricing and the 1,000 free service messages; payment method on WABA; token rotation; what to put in `.env`.

---

### 4.3 `feature/payments-kitchen` (Payments & Kitchen)

**Owns**: `app/payments/*`, `app/kitchen/*`, `app/web/payment_routes.py`, `app/web/kitchen_routes.py`, `app/templates/*`, `app/static/*`, `scripts/test_print.py`, `docs/PAYMENTS_PRINTING_SETUP.md`, `tests/payments/`, `tests/kitchen/`, `tests/web/test_payment_routes.py`, `tests/web/test_kitchen_routes.py`.

#### `app/payments/base.py`

```python
@dataclass(frozen=True, slots=True)
class ProviderCheck:
    status: Literal["completed", "pending", "failed", "expired", "cancelled", "unknown"]
    provider_txn_id: str | None
    amount: int | None          # NPR as reported by provider
    raw: dict[str, Any]

class PaymentProvider(ABC):
    method: ClassVar[PaymentMethod]
    @abstractmethod
    async def start(self, order: OrderView) -> PaymentStart: ...
    async def check(self, payment: Payment) -> ProviderCheck | None: ...   # default None (manual)

def link_token(secret: str, order_ref: str) -> str: ...      # hex HMAC-SHA256[:16]
def verify_link_token(secret: str, order_ref: str, token: str) -> bool: ...
def pay_link(settings: Settings, method: PaymentMethod, order_ref: str) -> str: ...
    # f"{PUBLIC_BASE_URL}/pay/{method}/start/{order_ref}?t={token}"
```

#### Providers

```python
# cod.py
class CodProvider(PaymentProvider):
    def __init__(self, orders: OrderService) -> None: ...
    # start: await orders.confirm_cod(order.id); PaymentStart([OutgoingMessage(text.order_summary(view) + "Please pay Rs X on delivery.")], confirmed_now=True)

# esewa.py
class EsewaClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None: ...
    @staticmethod
    def sign(secret: str, message: str) -> str: ...                    # base64 HMAC-SHA256
    def build_form(self, order: OrderView, transaction_uuid: str) -> dict[str, str]: ...
        # amount = subtotal, product_delivery_charge = delivery_fee, tax 0, service 0, total_amount = total
        # success_url = {base}/pay/esewa/success
        # failure_url = {base}/pay/esewa/failure?u={transaction_uuid}&t={link_token(APP_SECRET_KEY, order_ref)}
    @staticmethod
    def decode_response(data_b64: str) -> dict[str, Any]: ...          # raises ValueError
    def verify_response(self, data: dict[str, Any]) -> bool: ...
    async def status(self, transaction_uuid: str, total_amount: int) -> ProviderCheck: ...
        # total_amount ALWAYS from our DB order, never from callback data
    @staticmethod
    def parse_amount(value: str | int | float) -> Decimal: ...   # Decimal(str(value).replace(",", "")); ValueError on junk

class EsewaProvider(PaymentProvider):
    def __init__(self, settings: Settings, client: EsewaClient, session_factory: sessionmaker) -> None: ...
    # start: ONE message: order summary + "Pay Rs X with eSewa. Type *change* to pick another method."
    #        with url_button=UrlButton("Pay with eSewa", pay_link(...)). No extra options (keeps WhatsApp to 1 call).
    #        The engine maps the typed word "change" in AWAITING_PAYMENT to PAY:change.
    def new_attempt(self, order: OrderView) -> Payment: ...            # transaction_uuid = f"{order_ref}-{n}"
    async def check(self, payment: Payment) -> ProviderCheck: ...

# khalti.py
@dataclass(frozen=True, slots=True)
class KhaltiInitiate:
    pidx: str
    payment_url: str
    expires_at: datetime

class KhaltiClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None: ...
    async def initiate(self, order: OrderView) -> KhaltiInitiate: ...  # raises PaymentError on non-200 (body logged)
    async def lookup(self, pidx: str) -> ProviderCheck: ...            # 400 Expired/User canceled mapped, not raised

class KhaltiProvider(PaymentProvider): ...                             # start like eSewa; initiate happens lazily in route

# fonepay.py
class FonepayProvider(PaymentProvider):
    # start: OutgoingMessage(text=f"Scan this Fonepay QR, pay Rs X, write {ref} in remarks, then tap I have paid.",
    #   image_path="/pay/fonepay/qr.png", options=[Option("PAID:fonepay","I have paid"), Option("PAY:change","Other method")], style="buttons")
    # payment row GET-OR-CREATE (provider="fonepay", provider_ref=order_ref; unique pair), status "pending";
    # then orders.set_payment_pending(order.id). Sends 2 WhatsApp messages (image + buttons) = 2 billable.

class PaymentError(RuntimeError): ...
```

Amount check: all provider amounts parsed as `Decimal` (eSewa NPR strings like `"640.0"`, Khalti paisa ints); a provider-reported amount different from `order.total` (Khalti: `order.total * 100`) → treat as `failed` and flag for staff (log at ERROR). eSewa/Khalti `start` also call `orders.set_payment_pending(order.id)` when the attempt row is created. Every call to `mark_paid` passes `payment_ref=payment.provider_ref` (Fonepay staff confirm: `"staff"`), and every `mark_payment_failed` passes the failing `payment_ref`.

#### `app/payments/service.py`

```python
class PaymentServiceImpl:   # implements PaymentService
    def __init__(self, settings: Settings, orders: OrderService, session_factory: sessionmaker,
                 providers: dict[PaymentMethod, PaymentProvider]) -> None: ...
    def available_methods(self) -> list[PaymentMethod]: ...   # settings order ∩ configured providers (eSewa/Khalti need keys)
    def provider(self, method: PaymentMethod) -> PaymentProvider: ...
    async def start(self, order: OrderView) -> PaymentStart: ...
    async def reconcile(self) -> None: ...                    # delegates to reconcile.run()
def build_payment_service(settings, http, orders, session_factory) -> PaymentService: ...
```

`reconcile.py`: `async def run(service: PaymentServiceImpl, now: datetime) -> int` (number updated) per ARCHITECTURE §8.5; `completed` → `orders.mark_paid(payment_ref=...)` (this also catches late payments for already-paid or cancelled orders → `payment_alert`); `failed/cancelled/expired` → `orders.mark_payment_failed(payment_ref=..., notify=True)` only once per payment; finally `await orders.expire_unpaid(older_than_minutes=settings.order_payment_timeout_minutes)`.

#### `app/web/payment_routes.py` (public via tunnel)

| Route | Behaviour |
|---|---|
| `GET /pay/esewa/start/{order_ref}?t=` | verify token; order must be `awaiting_payment` & method esewa (else `pay_result.html` "already paid"/"not found"); create attempt; render `esewa_redirect.html` (form with hidden fields, auto-submit on load, visible button fallback) |
| `GET /pay/esewa/success?data=` | (1) decode + verify signature (fail → result page error, no state change); (2) `Payment` by `provider_ref == data.transaction_uuid` (missing → error page); (3) `data.product_code == ESEWA_PRODUCT_CODE`; (4) status API with **DB** `order.total`; (5) `COMPLETE` and `Decimal` amount == order total → `mark_paid(payment_ref=transaction_uuid)`; render result page |
| `GET /pay/esewa/failure?u=&t=` | look up `Payment` by `u`; if missing or `t` is not a valid `link_token` for its order → render the result page only ("We could not confirm your payment yet") and change nothing (reconcile decides). Valid → status API check (customer might have paid → `mark_paid`); else payment `cancelled`, `mark_payment_failed(payment_ref=u)` (no-op if not the latest attempt or already paid) |
| `GET /pay/khalti/start/{order_ref}?t=` | verify token; reuse unexpired initiated `pidx` else initiate; 302 to `payment_url` |
| `GET /pay/khalti/return?pidx=...` | lookup; `Completed` → `mark_paid`; `User canceled`/`Expired` → `mark_payment_failed`; `Pending`/`Initiated` → "we are confirming, you will get a message" |
| `GET /pay/fonepay/qr.png` | serves `FONEPAY_QR_IMAGE` (404 if missing) |

Result page: mobile-friendly, kitchen name, order ref, message, "You can close this page and return to the chat."

#### `app/kitchen/ticket.py`

```python
@dataclass(frozen=True, slots=True)
class TicketLine:
    text: str
    bold: bool = False
    double: bool = False        # double width+height (ESC/POS); text width halves
    align: Literal["left", "center", "right"] = "left"

@dataclass(frozen=True, slots=True)
class Ticket:
    order_ref: str
    lines: tuple[TicketLine, ...]
    columns: int

def render_ticket(order: OrderView, *, kitchen_name: str, columns: int, tz: str,
                  reprint: bool = False) -> Ticket: ...
def ticket_to_text(ticket: Ticket) -> str: ...  # plain monospace text, each line <= columns
```

#### `app/kitchen/printer.py`

```python
class PrintError(RuntimeError): ...

PRINT_LOCK = threading.Lock()   # printer-wide: KitchenSink holds it around every print_ticket call

def to_escpos_text(text: str) -> str: ...   # every non-ASCII char -> "?" (ESC/POS backends only)

class Printer(ABC):
    name: ClassVar[str]
    @abstractmethod
    def print_ticket(self, ticket: Ticket, copies: int = 1) -> None: ...   # sync, raises PrintError
    def check(self) -> str: ...                                            # "ok" or problem text, for kitchen header

class EscposNetworkPrinter(Printer): ...   # escpos.printer.Network(host, port, timeout=5); set(bold, double_height, double_width, align); cut()
class EscposUsbPrinter(Printer): ...       # escpos.printer.Usb(vid, pid)
class SystemPrinter(Printer): ...          # writes data/tickets/<ref>-<n>.txt; darwin/linux: ["lp", "-n", copies, (-d name), path]; win32: os.startfile(path, "print") (best-effort: no error feedback; documented in PAYMENTS_PRINTING_SETUP.md)
class FilePrinter(Printer): ...            # writes data/tickets/<ref>-<n>.txt only
class NullPrinter(Printer): ...
def build_printer(settings: Settings) -> Printer: ...   # imports escpos lazily inside the escpos classes
```

#### `app/kitchen/excel.py`

```python
class ExcelLocked(RuntimeError): ...

ORDERS_HEADERS = ["Order Ref", "Date", "Time", "Channel", "Customer", "Phone", "Address", "Items",
                  "Subtotal", "Delivery", "Total", "Payment Method", "Payment Status", "Status", "Note"]
ITEMS_HEADERS = ["Order Ref", "Item Code", "Item", "Qty", "Unit Price", "Line Total"]

class ExcelLog:
    def __init__(self, directory: Path, tz: str) -> None: ...
    def path_for(self, when: datetime) -> Path: ...         # orders-YYYY-MM.xlsx, Kathmandu month of confirmed_at
    def append(self, order: OrderView) -> Path: ...         # thread-locked; skips if order_ref already present; ExcelLocked (see below)
    @staticmethod
    def is_locked(path: Path) -> bool: ...                  # ~$<name> or .~lock.<name># exists in path.parent
    @staticmethod
    def safe_cell(value: object) -> object: ...             # str starting with = + - @ -> "'" + value; others unchanged
    def export_month(self, year: int, month: int, orders: Iterable[OrderView]) -> Path: ...
```

Every string cell goes through `safe_cell` (formula injection). Before writing, `is_locked(path)` → raise `ExcelLocked` (the order keeps `excel_written=False` and is retried by the periodic task). Atomic write: save to `*.tmp.xlsx` then `os.replace` (`PermissionError` on Windows if open → `ExcelLocked`). Staff open only `orders-YYYY-MM-export.xlsx` (USER_GUIDE.md says so).

#### `app/kitchen/sink.py`

```python
class KitchenSink:   # implements OrderSink
    def __init__(self, settings: Settings, excel: ExcelLog, printer: Printer) -> None: ...
    async def on_order_confirmed(self, order: OrderView) -> SinkResult: ...  # excel + print in worker threads, independent try/except
        # print: anyio.to_thread.run_sync(self._print_locked, ticket) where _print_locked does `with PRINT_LOCK: printer.print_ticket(...)`
        # PrintError/any exception -> SinkResult(printed=False, print_error=str(exc)); ExcelLocked -> excel_ok=False
    async def reprint(self, order: OrderView) -> SinkResult: ...
    async def retry_excel(self, order: OrderView) -> bool: ...
def build_order_sink(settings: Settings) -> OrderSink: ...
```

#### `app/web/kitchen_routes.py` (LAN only; Basic auth dependency `require_staff`; every POST also depends on `require_same_origin`)

`require_staff`: `secrets.compare_digest` on `KITCHEN_USERNAME`/`KITCHEN_PASSWORD` (always set, see §3.9). `require_same_origin`: take `Origin`, else `Referer`; 403 if both missing or `urlsplit(value).netloc != request.headers["host"]`.

| Route | Action |
|---|---|
| `GET /kitchen` | board (`kitchen.html`), `<meta http-equiv="refresh" content="{KITCHEN_REFRESH_SECONDS}">`; header: today count/revenue, printer `check()`, LLM health (cached 60 s), budget meter from `container.budget.status()`, menu version |
| `POST /kitchen/orders/{id}/status` form `status` | `orders.set_status` → 303 `/kitchen` (flash message via query `?msg=`) |
| `POST /kitchen/orders/{id}/cancel` | `orders.cancel` |
| `POST /kitchen/orders/{id}/confirm-payment` | Fonepay: `orders.mark_paid(method=fonepay, payment_ref="staff")` |
| `POST /kitchen/orders/{id}/reject-payment` | `orders.mark_payment_failed(reason="Payment not found")` |
| `POST /kitchen/orders/{id}/clear-alert` | `orders.clear_payment_alert` |
| `POST /kitchen/orders/{id}/reprint` | `orders.reprint` |
| `POST /kitchen/menu/reload` | `m = Menu.load(...)` → `container.reload_menu(m)` (core; updates engine, OrderService and NLU); `MenuError` shown, old menu kept |
| `GET /kitchen/export?month=YYYY-MM` | `ExcelLog.export_month` → `FileResponse` |
| `GET /kitchen/orders/{id}` | detail page incl. payments rows |

UI: large touch-friendly buttons, colour per status, card per order showing ref, age in minutes (red after 30), items, note, payment badge (`PAID`, `COD Rs X`, `FONEPAY CLAIMED – verify`, `UNPAID`), red banner for `payment_alert` (with **Clear alert**) and for `print_error` (with **Reprint**), address, phone (`tel:` link). No external CSS/JS CDNs.

#### `scripts/test_print.py`
`python -m scripts.test_print [--backend file|system|escpos_network|escpos_usb]` prints a sample ticket from a fake `OrderView`.

#### Tests
eSewa signature known-answer test (`total_amount=100,transaction_uuid=11-201-13,product_code=EPAYTEST` with the UAT secret `8gBm/:&EnhH.1/q(` → `+jWFkfo8GeBSZ0iFw2O2QQ/hwHAjSPo7Tlbf/HWw50A=`), response decode/verify, tampered data rejected, status mapping (respx); Khalti initiate/lookup incl. 400 Expired/User canceled (respx); routes with bad token → 403; eSewa failure route with bad/missing `t` changes nothing; eSewa success with unknown `transaction_uuid` or wrong `product_code` rejected; status API called with DB total (not callback total); `Decimal` amount parsing (`"640.0"`, `"1,250"`); double return calls → order paid once; Fonepay start twice → one payments row; ESC/POS text ASCII-only; Excel `safe_cell` and lock-file detection; kitchen POST without/with foreign Origin → 403; reconcile; ticket width ≤ columns and golden text snapshot; Excel append creates headers, dedupes, monthly file, `ExcelLocked` path; FilePrinter output; kitchen routes require auth, status transitions, Fonepay confirm.

#### `docs/PAYMENTS_PRINTING_SETUP.md` (owner checklist)
eSewa merchant onboarding (documents, get live `product_code` + secret key), Khalti merchant account (`admin.khalti.com`, live secret key; sandbox via `test-admin.khalti.com`), test credentials table, how to switch `*_ENV=live`; Fonepay: get static merchant QR from the bank, export PNG to `data/fonepay_qr.png`, staff verification routine; printer: buying an 80 mm ESC/POS LAN printer, giving it a static IP, `PRINTER_BACKEND=escpos_network`, USB alternative (Linux udev rule, Windows Zadig), or `system` backend with OS driver; running `scripts/test_print.py`.

---

### 4.4 `feature/deploy` (Deploy)

**Owns**: `README.md`, `Makefile` (after phase 0), `Dockerfile`, `.dockerignore`, `deploy/*`, `scripts/run.sh`, `scripts/run.ps1`, `scripts/doctor.py`, `scripts/purge_old.py`, `docs/DEPLOYMENT.md`, `docs/USER_GUIDE.md`, `docs/OWNER_CHECKLIST.md`, `tests/deploy/` (doctor & purge tests).

* **Run scripts**: create/activate `.venv`, `pip install -e .`, `python -m uvicorn app.main:app --host $APP_HOST --port $APP_PORT --workers 1` (always one worker; no `--reload` in prod), logs to `data/logs/`.
* **Cloudflare Tunnel**: `deploy/cloudflared/config.example.yml`:

  ```yaml
  tunnel: <TUNNEL_ID>
  credentials-file: /path/to/<TUNNEL_ID>.json
  ingress:
    - hostname: bot.example.com.np
      path: ^/(webhooks|pay)/.*
      service: http://127.0.0.1:8000
    - hostname: bot.example.com.np
      path: ^/healthz$
      service: http://127.0.0.1:8000
    - service: http_status:404
  ```
  The tunnel credentials file (`<TUNNEL_ID>.json`) must live outside the repo or in `deploy/cloudflared/` (git-ignored as `deploy/cloudflared/*.json`). Docs cover `cloudflared tunnel login/create/route dns/run`, installing as a service (`cloudflared service install`), and the quick-tunnel dev option (`make tunnel-dev` → `cloudflared tunnel --url http://127.0.0.1:8000`, URL changes each run — update Meta webhook + `PUBLIC_BASE_URL`).
* **Autostart**: macOS launchd plists (`KeepAlive`, `RunAtLoad`, `WorkingDirectory`, log paths) for app and tunnel; Linux systemd units (`Restart=always`, `EnvironmentFile`, `User=`); Windows `install-tasks.ps1` registering two Scheduled Tasks at logon with restart-on-failure; Ollama autostart notes per OS.
* **Makefile targets**: `install`, `dev`, `run`, `test`, `lint`, `fmt`, `seed`, `chat`, `print-test`, `doctor`, `tunnel-dev`, `tunnel`, `backup` (copies `data/kitchen.db` via `sqlite3 .backup` equivalent in Python + `data/orders/` into `backups/YYYYMMDD/`), `docker-build`, `docker-run`.
* **`scripts/doctor.py`**: checks Python version, `.env` present, `validate_for_prod()`, DB writable, menu valid, Ollama reachable + model pulled, printer `check()`, `PUBLIC_BASE_URL/healthz` reachable, Fonepay QR file present; prints a PASS/WARN/FAIL table; exit code 1 on FAIL.
* **`scripts/purge_old.py`**: `--days 180` anonymises customer PII and order address/phone older than N days (keeps totals for accounting).
* **Dockerfile** (optional path): `python:3.13-slim`, non-root, `data/` as volume; note that USB printing and `lp` need host access, so Docker is for Linux servers with network printers.
* **README.md**: what it is, features, architecture link, quick start (clone → `.env` → `make install seed chat` → `make dev`), going live checklist linking META_SETUP / PAYMENTS_PRINTING_SETUP / DEPLOYMENT, costs table, branching link, project layout, troubleshooting. No mentions of development tooling vendors.
* **`docs/USER_GUIDE.md`** (planned as KITCHEN_GUIDE.md): staff guide with screen walkthrough, "never open the live `orders-YYYY-MM.xlsx`, use **Export** and open the `-export` copy", red alerts (`DOUBLE PAYMENT - refund` → refund via the provider app, then **Clear alert**; print error → **Reprint**), the kitchen password (where it is set / printed in the log if generated), Fonepay verification steps, reprint, what to do if the internet/printer/PC fails (bot offline → customers get no reply; post the kitchen phone number in page bios).

---

## 5. Integration points summary

| Caller | Callee (protocol) | Phase-0 stub | Real implementation |
|---|---|---|---|
| ConversationEngine | `NLU.understand` | `StaticNLU` | `app/ai/nlu.py::LLMNLU` (meta-channels) |
| ConversationEngine | `PaymentService.start / available_methods` | `CodOnlyPaymentService` | `app/payments/service.py` (payments-kitchen) |
| OrderService | `OrderSink.on_order_confirmed / reprint / retry_excel` | `NullSink` | `app/kitchen/sink.py` (payments-kitchen) |
| OrderService, payment routes | `Notifier.send` | `LoggingNotifier` | `app/channels/registry.py` (meta-channels) |
| Payment routes, kitchen routes | `OrderService` methods | real (core) | — |
| ChannelRegistry | `MessageBudget.record / lean_mode`, `repo.within_window` | real (core) | — |
| main.py periodic loop | `PaymentService.reconcile`, `OrderService.retry_pending_excel` | no-op | payments-kitchen / core |
| webhooks `process_message` | `locks.user_lock`, `ConversationEngine.handle` (engine claims the message id) | real (core) | — |
| OrderService payment events | `locks.user_lock` | real (core) | — |
| kitchen menu reload | `Container.reload_menu` → engine, OrderService, `NLU.reload_menu` | real (core) | NLU part: meta-channels |
| all routers | `app/web/deps.get_container` | real (core) | — |

---

## 6. Definition of done (per workstream PR)

1. Only owned files changed (plus `docs/IMPLEMENTATION_PLAN.md` if a contract changed, with architect approval).
2. `ruff check .` clean, `pytest -q` green, new code covered by tests in the owned test folder.
3. No secrets, no real phone numbers, no personal data in fixtures (use `98000000xx`).
4. App starts with an empty `.env` in dev (`make dev`) and `/healthz` returns `{"status":"ok"}`.
5. PR description lists env vars added/used and manual test steps.

## 7. Phase 2: QA (`release/v0.1.0`)

* `tests/e2e/test_full_order.py`: real container (file printer, tmp Excel dir, StaticNLU or KeywordNLU), drive a **WhatsApp** order through signed webhook POSTs via `TestClient` with Graph API mocked by respx: assert ≤ 8 Graph calls for a button-driven COD order, one Excel row, one ticket file, kitchen screen shows the order, status change notifies per config.
* Same for Messenger with eSewa (mock status API) and Instagram with Khalti (mock lookup); Fonepay with staff confirmation (assert the QR step costs 2 WhatsApp calls).
* Edge cases: pay with eSewa, switch to Khalti and pay too → one order, `payment_alert` shown on the board; unpaid order auto-cancelled after `ORDER_PAYMENT_TIMEOUT_MINUTES` (fixed clock); request with `CF-Connecting-IP` to `/kitchen` → 404; kitchen POST without Origin/Referer → 403; customer address starting with `=` lands in Excel prefixed with `'`.
* Manual checklist: chat_cli run-through, simulate_webhook against a running server, test print, Excel opened in Excel/LibreOffice, kitchen screen on a phone browser.
* QA files bugs as `fix/*` branches against `develop`; release when green, merge to `main`, tag `v0.1.0`.
