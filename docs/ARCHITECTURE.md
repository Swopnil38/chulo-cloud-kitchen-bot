# Architecture: Cloud-Kitchen Ordering Bot (Nepal)

Status: **v1 design, binding for all workstreams.** If code and this document disagree, fix one of them in the same PR.

---

## 1. Overview

Customers message the kitchen on **Facebook Messenger**, **Instagram DM** or **WhatsApp**. A single Python service running on the kitchen computer:

1. receives Meta webhooks (exposed to the internet through a free **Cloudflare Tunnel**),
2. normalises them into one `IncomingMessage` shape,
3. runs a per-customer **conversation state machine** (menu → cart → details → payment → confirm),
4. uses a **local open-source LLM (Ollama)** only to understand free text, with a keyword fallback,
5. takes payment by **Cash on Delivery, eSewa, Khalti** (auto-verified) or **Fonepay QR** (staff-confirmed),
6. on confirmation appends the order to a monthly **Excel (.xlsx)** file and **prints a kitchen ticket**,
7. shows orders on a **kitchen web screen** where staff move orders through preparing → ready → delivered.

Design goals, in priority order: **zero running cost**, **reliability on a single small PC**, **few outbound WhatsApp messages**, **simple code a small team can maintain**.

Locale: Nepal. Currency NPR (stored as integer rupees). Timezone `Asia/Kathmandu` (UTC+05:45). Phone numbers are Nepali mobiles matching `9[678]XXXXXXXX` (e.g. NTC 984/985/986, Ncell 980/981/982, Smart Cell 961/962/988; optional `+977`/`977` prefix). Bot language: simple English with light Nepali greetings ("Namaste"); the NLU must understand romanised Nepali ("2 plate momo chahiyo", "kati ho?").

---

## 2. Component diagram

```mermaid
flowchart LR
    subgraph Customers
        FB[Messenger]
        IG[Instagram DM]
        WA[WhatsApp]
    end

    subgraph Meta[Meta Graph API - free]
        GAPI[Send API / Cloud API]
    end

    subgraph CF[Cloudflare Tunnel - free]
        T[cloudflared<br/>only /webhooks/* and /pay/* exposed]
    end

    subgraph PC[Kitchen computer]
        subgraph APP[FastAPI app - uvicorn]
            WH[Webhook routes<br/>app/web/webhooks.py]
            AD[Channel adapters<br/>messenger / instagram / whatsapp]
            ENG[Conversation engine<br/>app/core/conversation.py]
            NLU[NLU<br/>app/ai/*]
            CART[Menu + Cart<br/>app/core/menu.py cart.py]
            ORD[Order service<br/>app/core/orders.py]
            PAY[Payment providers<br/>cod / esewa / khalti / fonepay]
            PR[Payment routes<br/>app/web/payment_routes.py]
            SINK[Order sink<br/>Excel + Printer]
            KS[Kitchen screen<br/>app/web/kitchen_routes.py]
            BUD[Message budget<br/>app/core/budget.py]
        end
        DB[(SQLite<br/>data/kitchen.db)]
        XL[[data/orders/orders-YYYY-MM.xlsx]]
        OL[Ollama<br/>localhost:11434]
        PRN[Thermal printer 80mm<br/>ESC/POS LAN/USB or OS printer]
        STAFF[Staff browser<br/>localhost / LAN]
    end

    ESW[eSewa ePay v2]
    KHA[Khalti KPG-2]

    FB & IG & WA --> GAPI
    GAPI -- webhooks --> T --> WH
    WH --> AD --> ENG
    ENG --> NLU --> OL
    ENG --> CART
    ENG --> ORD --> DB
    ENG --> PAY
    PAY --> ESW & KHA
    ESW & KHA -- browser redirect --> T --> PR --> ORD
    ORD --> SINK --> XL & PRN
    ENG -- replies --> AD --> BUD --> GAPI
    STAFF --> KS --> ORD
```

Single process (**uvicorn `--workers 1`**, always: per-user locks, the printer lock and the Excel lock are in-process), single SQLite DB, no message broker, no Redis. Background work uses FastAPI `BackgroundTasks` plus one `asyncio` periodic task (payment reconciliation, unpaid-order expiry, Excel retry).

---

## 3. Technology choices (fixed)

| Concern | Choice |
|---|---|
| Language | Python ≥ 3.11 (dev on 3.13) |
| Web | FastAPI + uvicorn |
| DB | SQLite via SQLAlchemy 2.x ORM, **synchronous** sessions (SQLite is local and fast; keeps code simple). On every connection: `PRAGMA journal_mode=WAL`, `PRAGMA synchronous=NORMAL`, `PRAGMA busy_timeout=5000`, `PRAGMA foreign_keys=ON`. Every ORM transaction starts with `BEGIN IMMEDIATE` (see IMPLEMENTATION_PLAN §3.5). **Never hold a `Session` across an `await`**: open, do the DB work, commit, close, then await. No Alembic in v1: `create_all` + `schema_version` table. |
| Templates | Jinja2, server-rendered HTML, no JS framework, `<meta http-equiv="refresh">` |
| HTTP client | httpx (`AsyncClient`, one shared instance per app, timeout 10 s) |
| Excel | openpyxl |
| Printing | python-escpos (imported lazily), CUPS `lp` / Windows `os.startfile(..., "print")`, or file |
| Config | pydantic-settings, `.env` |
| Menu | YAML (`data/menu.yaml`) loaded at startup, hot-reload on kitchen screen button |
| AI | Ollama `/api/chat` (default `qwen2.5:1.5b`, Apache-2.0; `qwen2.5:3b` is not used because its licence forbids commercial use), or any OpenAI-compatible endpoint |
| Tests | pytest, pytest-asyncio (`asyncio_mode = auto`), respx (httpx mocking) |
| Timezone data | `tzdata` package (required on Windows for `zoneinfo`) |

---

## 4. Data model (SQLite)

All timestamps stored as timezone-aware UTC (`DateTime(timezone=True)`); displayed in `Asia/Kathmandu`. Money = `Integer` NPR.

### `customers`
| column | type | notes |
|---|---|---|
| id | int PK | |
| channel | str(16) | `messenger` \| `instagram` \| `whatsapp` \| `cli` |
| channel_user_id | str(64) | PSID / IGSID / wa_id |
| display_name | str(120) null | from WhatsApp `contacts.profile.name` when available |
| name | str(120) null | name given for delivery |
| phone | str(20) null | normalised 10 digits `9[678]XXXXXXXX` |
| address | text null | last delivery address |
| created_at, updated_at | datetime | |

Unique (`channel`, `channel_user_id`).

### `sessions` (conversation state)
| column | type | notes |
|---|---|---|
| id | int PK | |
| channel, channel_user_id | str | unique together |
| state | str(32) | `ConvState` value |
| cart_json | text | `[{"code": "MOMO-CHK-STEAM", "qty": 2}]` |
| context_json | text | scratch: selected category, pending item, draft name/phone/address, pending order id, etc. |
| last_options_json | text | options last shown, so the user can type `1`, `2`, … |
| last_inbound_at | datetime | used for the 24 h messaging window |
| updated_at | datetime | sessions idle > `SESSION_TIMEOUT_MINUTES` reset to `IDLE` (cart kept for 24 h), except in `AWAITING_PAYMENT` (§5) |

### `processed_messages` (idempotency)
| column | type | notes |
|---|---|---|
| message_id | str(128) PK | Meta `mid` / `wamid` |
| channel | str(16) | |
| received_at | datetime | rows older than 7 days purged daily |

### `orders`
| column | type | notes |
|---|---|---|
| id | int PK | |
| order_ref | str(24) unique | `{ORDER_PREFIX}-{YYMMDD}-{NNN}` e.g. `CK-261219-007` (daily counter, Kathmandu date) |
| customer_id | FK customers | |
| channel, channel_user_id | str | where to notify |
| customer_name, phone, address | str/text | snapshot at order time |
| note | text null | "less spicy" etc. |
| subtotal, delivery_fee, total | int | NPR |
| payment_method | str(16) | `cod` \| `esewa` \| `khalti` \| `fonepay` |
| payment_status | str(16) | `unpaid` \| `pending` \| `paid` \| `failed` \| `cod_due` \| `refunded` |
| status | str(24) | `OrderStatus` (below) |
| excel_written | bool | false → retried by the periodic task |
| print_count | int | |
| print_error | text null | last print failure text; cleared on a successful print; shown on the kitchen board with **Reprint** |
| payment_claimed | bool | Fonepay: customer tapped *I have paid* / sent a screenshot |
| payment_alert | str(80) null | staff alert shown in red on the kitchen board, e.g. `DOUBLE PAYMENT - refund`; cleared by staff |
| paid_ref | str(64) null | `payments.provider_ref` of the payment that paid the order (`staff` for Fonepay) |
| source_message_id | str(128) null unique | inbound message id that created the order (replay guard, §11) |
| last_printed_at | datetime null | |
| created_at, confirmed_at, updated_at | datetime | |

`OrderStatus`: `awaiting_payment` → `confirmed` → `preparing` → `ready` → `out_for_delivery` → `delivered`; any non-final → `cancelled`.

### `order_items`
| column | type |
|---|---|
| id | int PK |
| order_id | FK orders (cascade) |
| item_code | str(40) |
| name | str(120) (snapshot) |
| unit_price | int |
| qty | int |
| line_total | int |

### `payments`
| column | type | notes |
|---|---|---|
| id | int PK | |
| order_id | FK orders | |
| provider | str(16) | `esewa` \| `khalti` \| `fonepay` \| `cod` |
| provider_ref | str(64) | eSewa `transaction_uuid` / Khalti `pidx` / Fonepay staff note |
| provider_txn_id | str(64) null | eSewa `transaction_code` / Khalti `transaction_id` |
| amount | int | NPR |
| status | str(16) | `initiated` \| `pending` \| `completed` \| `failed` \| `expired` \| `cancelled` |
| raw_json | text | last provider response (no secrets) |
| created_at, verified_at | datetime | |

Unique (`provider`, `provider_ref`).

### `outbound_log` (message budget + audit)
| column | type |
|---|---|
| id | int PK |
| channel | str(16) |
| channel_user_id | str(64) |
| kind | str(16) (`text`, `buttons`, `list`, `url`, `image`) |
| billable | bool (true for WhatsApp non-template sends) |
| ok | bool |
| error | text null |
| created_at | datetime |

### `schema_version`
single row `version int`.

---

## 5. Conversation state machine

State is per (`channel`, `channel_user_id`). The engine is **deterministic first**: button/list payloads and typed option numbers are handled without the LLM. Only unmatched free text goes to NLU.

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> BROWSE_CATEGORIES: hi / menu / MENU payload
    BROWSE_CATEGORIES --> BROWSE_ITEMS: CAT:<id>
    BROWSE_ITEMS --> CHOOSE_QTY: ITEM:<code>
    BROWSE_ITEMS --> BROWSE_CATEGORIES: NAV:back
    CHOOSE_QTY --> CART_REVIEW: QTY:<n> / typed number
    CART_REVIEW --> BROWSE_CATEGORIES: CART:add_more
    CART_REVIEW --> EDIT_CART: CART:edit
    EDIT_CART --> CHOOSE_QTY: LINE:<code> (QTY:0 = Remove)
    EDIT_CART --> CART_REVIEW: NAV:back
    CART_REVIEW --> IDLE: CART:clear
    CART_REVIEW --> ASK_NAME: CART:checkout (no saved details)
    CART_REVIEW --> CONFIRM_DETAILS: CART:checkout (saved details)
    CONFIRM_DETAILS --> CHOOSE_PAYMENT: DETAILS:use_saved
    CONFIRM_DETAILS --> ASK_NAME: DETAILS:change
    ASK_NAME --> ASK_PHONE: valid name
    ASK_PHONE --> ASK_ADDRESS: valid NP phone / PHONE:use_wa
    ASK_ADDRESS --> CHOOSE_PAYMENT: address (>= 8 chars)
    CHOOSE_PAYMENT --> CONFIRM_ORDER: PAY:<method>
    CONFIRM_ORDER --> ORDER_PLACED: CONFIRM:yes and method=cod
    CONFIRM_ORDER --> AWAITING_PAYMENT: CONFIRM:yes and method in esewa,khalti,fonepay
    CONFIRM_ORDER --> CART_REVIEW: CONFIRM:edit
    AWAITING_PAYMENT --> ORDER_PLACED: payment verified (web return / poller / staff), only if context.pending_order_id == order id
    AWAITING_PAYMENT --> CHOOSE_PAYMENT: PAY:change / payment failed (same order kept)
    CHOOSE_PAYMENT --> AWAITING_PAYMENT: PAY:<method> with context.pending_order_id set (change_method + start on the SAME order)
    AWAITING_PAYMENT --> IDLE: cancel (unpaid order cancelled) / order expired after ORDER_PAYMENT_TIMEOUT_MINUTES
    ORDER_PLACED --> IDLE: next message
```

**Cart editing**: `CART_REVIEW` offers `Edit cart` (`CART:edit`). `EDIT_CART` lists the cart lines as options `LINE:<item_code>` (title = item name, description = `x2 · Rs 440`) plus `Back` (`NAV:back`). Picking a line goes to `CHOOSE_QTY` for that item in *set* mode (`context.qty_mode = "set"`): buttons `1`, `2`, `Remove` (`QTY:0`); a typed number 0–20 also works. `QTY:0` removes the line; any other qty replaces it (`Cart.set_qty`), then `CART_REVIEW`. From the menu path `CHOOSE_QTY` is in *add* mode (`Cart.add`) and does not offer `Remove`.

**Session timeout**: sessions idle > `SESSION_TIMEOUT_MINUTES` reset to `IDLE` (cart kept for 24 h) **except** when the state is `AWAITING_PAYMENT`: that state is kept so a late payment still lands on the right order. Unpaid orders are instead expired by reconciliation after `ORDER_PAYMENT_TIMEOUT_MINUTES` (default 60): order → `cancelled`, customer notified ("Order CK-… was cancelled because payment was not received. Type *menu* to order again."), session → `IDLE` if `context.pending_order_id` matches. Orders with `payment_claimed=true` are **not** auto-cancelled (staff must confirm or reject).

**Global commands** (accepted in any state, matched before state handling, case-insensitive, English + romanised Nepali): `menu`/`khana` → BROWSE_CATEGORIES; `cart`/`basket` → CART_REVIEW; `cancel`/`reset`/`restart` → clear cart & context → IDLE, with two special cases: in `AWAITING_PAYMENT` the pending order is cancelled via `orders.cancel` **if it is still unpaid** (if it was paid meanwhile, reply as below); if the latest order is already **confirmed** (paid or COD, not delivered/cancelled) the bot does **not** cancel it and replies with the hand-off message ("Your order CK-… is already confirmed. To change or cancel it please call <KITCHEN_PHONE>."); `help`; `status`/`order status` → latest order status; `staff`/`human`/`call` → hand-off message with kitchen phone number (sets `context.handoff_until`, bot stays silent for `HANDOFF_MINUTES`).

**Free text inside a state**: first try the state's own parser (number, name, phone, address). If that fails, call NLU. NLU intents: `greet`, `show_menu`, `add_items` (list of `{code, qty}`), `view_cart`, `checkout`, `faq` (with grounded `answer`), `order_status`, `handoff`, `cancel`, `unknown`. `add_items` jumps straight to CART_REVIEW ("Added 2 × Chicken Steam Momo. Cart total Rs 640.") so a single typed sentence can replace 3–4 button round-trips.

**Shortcuts that save messages**: saved customer details offered as one button ("Deliver to Sita, 98XXXXXXXX, Baneshwor?"), WhatsApp phone pre-filled from `wa_id` when it starts with `977`, quantity offered as `1 / 2 / 3` buttons (typing any number 1–20 also works).

**Business rules**: `MIN_ORDER_NPR`, flat `DELIVERY_FEE_NPR` (0 above `FREE_DELIVERY_ABOVE_NPR`), opening hours `OPEN_HOURS` (e.g. `10:00-21:30`, Kathmandu time). Outside hours the bot still shows the menu but refuses checkout with the opening time. Items with `available: false` are hidden.

---

## 6. Channel adapter contracts

All types live in `app/contracts.py` (see IMPLEMENTATION_PLAN §3 for exact code).

### Inbound

```
IncomingMessage(channel, user_id, message_id, kind, text, payload, media_id, profile_name, timestamp, raw)
kind ∈ {"text", "payload", "media", "unsupported"}
```

* Button / quick-reply / list-row / postback taps → `kind="payload"`, `payload="<ID>"` (and `text` = visible title).
* Images (e.g. Fonepay screenshot) → `kind="media"`.
* Ignored entirely (return no message): Messenger/IG `is_echo`, `delivery`, `read`, reactions; WhatsApp `statuses`.

### Outbound (normalised)

```
OutgoingMessage(text, options: list[Option], style: "auto"|"buttons"|"list", list_button: str, header: str|None, footer: str|None, url_button: UrlButton|None, image_path: str|None)
Option(id, title, description=None)
```

**Engine rules** (so adapters never have to drop data): at most **10 options** per message; option titles ≤ **20 chars**; descriptions ≤ 72 chars; body text ≤ 1000 chars; at most **2 `OutgoingMessage`s per inbound**, normally 1. Option ids use the payload grammar below.

**Payload grammar** (ids ≤ 64 chars, ASCII): `MENU`, `CAT:<category_id>`, `ITEM:<item_code>`, `QTY:<n>` (`n` 1–20; `QTY:0` = remove line, cart-edit only), `NAV:back`, `CART:view|add_more|edit|checkout|clear`, `LINE:<item_code>` (cart line to edit), `DETAILS:use_saved|change`, `PHONE:use_wa`, `PAY:cod|esewa|khalti|fonepay|change`, `CONFIRM:yes|edit`, `PAID:fonepay` (customer says they paid), `STATUS`, `HANDOFF`.

**Typed numbers**: when the previous bot message had options, the engine stores them in `last_options_json`; a reply of `1`…`10` maps to that option. Every channel therefore works even if buttons fail to render.

### Rendering per channel

| | Messenger | Instagram | WhatsApp |
|---|---|---|---|
| Endpoint | `POST https://graph.facebook.com/{v}/me/messages` (Page access token) | `instagram_login` mode: `POST https://graph.instagram.com/{v}/me/messages` (IG user token, Bearer). `facebook_login` mode: same URL as Messenger with Page token. | `POST https://graph.facebook.com/{v}/{PHONE_NUMBER_ID}/messages` (Bearer system-user token) |
| Text limit | 2000 chars | **1000 bytes** UTF-8 | 4096 (interactive body: 1024 for buttons/cta_url, 4096 for lists) |
| ≤3 options | quick replies (title ≤20) | quick replies | `interactive.type=button` (≤3, title ≤20) |
| 4–10 options | quick replies (max 13) + numbered lines with descriptions in text | quick replies + numbered lines in text | `interactive.type=list` (≤10 rows, row title ≤24, desc ≤72, button ≤20, section title ≤24) |
| url_button | button template (`web_url`), text ≤640 | plain text with link appended (conservative) | `interactive.type=cta_url` (`display_text` ≤20) |
| image_path (a public path such as `/pay/fonepay/qr.png`) | `attachment` type image with `payload.url` | `attachment` type image with `payload.url` | `type=image` with `image.link` + caption (1 call) |
| Webhook object | `page` → `entry[].messaging[]` | `instagram` → `entry[].messaging[]` | `whatsapp_business_account` → `entry[].changes[].value.messages[]` |

`messaging_type: "RESPONSE"` is used for Messenger/IG replies. Outbound outside the 24 h window is **not attempted** in v1 (engine/notifier checks `sessions.last_inbound_at`); we never send paid templates.

Default Graph API version: **`v26.0`** (`META_GRAPH_VERSION`; v26.0 is the newest version, released 29 July 2026; bump in config only).

### WhatsApp message budget

From **1 Oct 2026** Meta charges WhatsApp **service** (free-form, in-window) messages again: the first **1,000 per month per business number are free**, after that each is billed; **utility templates sent inside the 24 h window are also charged** (we send no templates). Source: Twilio, *Notice: Changes to WhatsApp's Pricing October 2026*, https://support.twilio.com/hc/en-us/articles/53100462475931-Notice-Changes-to-WhatsApp-s-Pricing-October-2026 (re-check Meta's pricing page and the Nepal rate card before launch). Messenger and Instagram sends are free. Every Graph API send call counts as one message: e.g. the **Fonepay QR step = 2 billable messages** (image + buttons). Rules:

1. One inbound → normally **one** outbound. Combine confirmation + next question in the same message ("Added 2 × Chicken Momo (Rs 640). What next?" + buttons).
2. Use interactive list/buttons instead of sending menu text in several messages.
3. Never send "typing…", "please wait", greetings followed by a menu, or separate receipts. Read receipts (`status: read`) are free and optional (`WHATSAPP_MARK_READ`).
4. Status notifications to customers (preparing/ready/…) are **config-driven per channel**: default WhatsApp notifies only `out_for_delivery`; Messenger/IG notify `confirmed`, `ready`, `out_for_delivery`.
5. `app/core/budget.py` counts billable sends per calendar month (UTC) from `outbound_log`. At `WHATSAPP_BUDGET_WARN_AT` (default 800) the kitchen screen shows a warning; at `WHATSAPP_MONTHLY_FREE` (1000) the engine switches to **lean mode**: no optional notifications, FAQ answers merged into the next required prompt. The bot never stops answering customers; the cap is a cost signal, not a hard block (`WHATSAPP_HARD_STOP=false`).
6. Encourage customers to use Messenger/Instagram in the kitchen's bios (free channels).

Target metric: a full WhatsApp order ≤ **8 outbound messages** with buttons (Fonepay adds 1 because the QR step is 2 messages), ≤ 4 when the customer types "2 chicken momo and 1 coke, deliver to my saved address, cash".

---

## 7. AI / NLU

* Interface `NLU.understand(text, ctx) -> NLUResult` (contracts).
* `LLMClient` protocol with two implementations:
  * `OllamaClient`: `POST {OLLAMA_BASE_URL}/api/chat` with `{"model", "messages", "stream": false, "format": "json", "options": {"temperature": 0.1}}`.
  * `OpenAICompatClient`: `POST {LLM_BASE_URL}/chat/completions` with `Authorization: Bearer {LLM_API_KEY}`, `response_format: {"type":"json_object"}`. Works with Groq, OpenRouter, LM Studio, vLLM, llama.cpp server.
* `LLM_PROVIDER = ollama | openai_compat | none`.
* Prompt = system prompt + compact menu (code, name, price, aliases) + `data/faq.md` + the customer's text. The model must return JSON `{"intent": ..., "items": [{"code": ..., "qty": ...}], "answer": ...}`.
* **Validation**: unknown item codes dropped, qty clamped 1–20, `answer` truncated to 600 chars; FAQ answers must not invent prices — prices in the reply text are always rendered from the menu by the engine, not by the model.
* **Fallback**: `KeywordNLU` (aliases from `menu.yaml`, Nepali/English keywords, number words "ek/dui/tin", FAQ keyword sections in `faq.md`). Used when provider is `none`, on timeout (`LLM_TIMEOUT_SECONDS`, default 8), on HTTP error or invalid JSON. Circuit breaker: after 3 consecutive failures skip the LLM for 5 minutes.
* Cost: Ollama on the kitchen PC = 0. The default `qwen2.5:1.5b` (Apache-2.0) needs ~2 GB RAM; stronger PCs can use `qwen2.5:7b` (Apache-2.0); very weak PCs use `LLM_PROVIDER=none`. Do not use `qwen2.5:3b` (Qwen Research Licence, non-commercial). See docs/AI_SETUP.md.

---

## 8. Payment flows

`PaymentProvider` per method; the engine calls `PaymentService.start(order)` after the customer taps **Confirm**. All pay links point at **our own** short URL (`{PUBLIC_BASE_URL}/pay/{provider}/start/{order_ref}?t={token}`) so links are short, can be re-opened, and provider sessions are created lazily when the customer actually clicks. `token` = HMAC-SHA256(`APP_SECRET_KEY`, order_ref)[:16] to stop enumeration.

### 8.1 Cash on Delivery
`start` → order `status=confirmed`, `payment_status=cod_due`, sink runs immediately (Excel + print). Reply: order summary + "Pay Rs X on delivery".

### 8.2 eSewa ePay v2 (auto-verified)

```mermaid
sequenceDiagram
    participant C as Customer
    participant B as Bot
    participant S as Our server /pay
    participant E as eSewa
    B->>C: "Pay Rs 640 with eSewa" [link /pay/esewa/start/CK-261219-007?t=..]
    C->>S: GET link
    S->>S: create payments row (transaction_uuid = order_ref-attempt)
    S-->>C: HTML auto-submitting form (POST)
    C->>E: POST form (signed)
    E-->>C: redirect success_url?data=<base64 json> / failure_url (?u=<transaction_uuid>&t=<link_token>)
    C->>S: GET /pay/esewa/success?data=...
    S->>S: decode + verify response signature
    S->>E: GET status API (product_code,total_amount,transaction_uuid)
    E-->>S: {"status":"COMPLETE", "ref_id": ...}
    S->>S: orders.mark_paid → sink (Excel+print) → notify customer
    S-->>C: "Payment received" HTML page
```

* Form URL: UAT `https://rc-epay.esewa.com.np/api/epay/main/v2/form`, prod `https://epay.esewa.com.np/api/epay/main/v2/form`.
* Status API: UAT `https://uat.esewa.com.np/api/epay/transaction/status/` (as in eSewa's developer docs; some integrations use `https://rc.esewa.com.np/api/epay/transaction/status/`, so it is configurable via `ESEWA_STATUS_URL`), prod `https://epay.esewa.com.np/api/epay/transaction/status/`. Query: `?product_code=..&total_amount=..&transaction_uuid=..`. Statuses: `COMPLETE`, `PENDING`, `FULL_REFUND`, `PARTIAL_REFUND`, `AMBIGUOUS`, `NOT_FOUND`, `CANCELED`. Only `COMPLETE` = paid.
* Form fields (all required): `amount`, `tax_amount` (0), `product_service_charge` (0), `product_delivery_charge` (delivery fee), `total_amount`, `transaction_uuid` (alphanumeric + hyphen, unique per attempt), `product_code`, `success_url`, `failure_url`, `signed_field_names="total_amount,transaction_uuid,product_code"`, `signature`.
* Signature: `base64(HMAC_SHA256(secret, "total_amount={t},transaction_uuid={u},product_code={p}"))`. Amount strings must be byte-identical between form and signature (use plain integers, e.g. `640`).
* `success_url` = `{PUBLIC_BASE_URL}/pay/esewa/success`; `failure_url` = `{PUBLIC_BASE_URL}/pay/esewa/failure?u={transaction_uuid}&t={link_token(order_ref)}`. The failure route changes nothing unless `t` is valid for the order that owns `u`; with a missing/invalid token it only renders the result page and reconciliation decides later.
* Response verification on `/pay/esewa/success`, in this order:
  1. decode `data` (base64 JSON: `transaction_code, status, total_amount, transaction_uuid, product_code, signed_field_names, signature`); rebuild the message from the fields named in `signed_field_names` in that order using the **raw** string values; compare with `hmac.compare_digest`;
  2. look up our `Payment` row by `provider_ref == transaction_uuid` (unknown → error page, no state change) and load its order from the DB;
  3. check `product_code == ESEWA_PRODUCT_CODE`;
  4. call the status API with `total_amount` = **the order total from our DB** (never the callback value) and our `transaction_uuid`;
  5. parse every provider amount with `Decimal` (strip `,`; eSewa may send `"640.0"`) and require `Decimal(amount) == Decimal(order.total)`; only `status == COMPLETE` counts as paid.
* UAT test values (public docs): `product_code=EPAYTEST`, secret `8gBm/:&EnhH.1/q(`, eSewa IDs `9806800001`–`9806800005`, password `Nepal@123`, token `123456` (MPIN `1122` for app).

### 8.3 Khalti ePayment (KPG-2, auto-verified)

* Base: sandbox `https://dev.khalti.com/api/v2/`, prod `https://khalti.com/api/v2/`. Header `Authorization: Key <SECRET_KEY>` (sandbox keys from `test-admin.khalti.com`).
* `POST epayment/initiate/` JSON: `return_url` (`{PUBLIC_BASE_URL}/pay/khalti/return`), `website_url` (`PUBLIC_BASE_URL`), `amount` (**paisa** = NPR × 100, minimum 1000 paisa), `purchase_order_id` (order_ref), `purchase_order_name` ("Order CK-261219-007"), `customer_info` {name, phone}. Response `pidx`, `payment_url`, `expires_at`, `expires_in` (1800 s).
* Our `/pay/khalti/start/{order_ref}` initiates (or reuses an unexpired `pidx`) and 302-redirects to `payment_url`.
* Return: `GET return_url?pidx=..&status=..&transaction_id=..&amount=..&purchase_order_id=..` — **never trust these**, call `POST epayment/lookup/` `{"pidx"}`. Statuses: `Completed` (only success), `Pending`, `Initiated`, `Refunded`, `Partially Refunded`, `Expired` (HTTP 400), `User canceled` (HTTP 400). Check `total_amount` == order total × 100.
* Sandbox test: Khalti IDs `9800000000`–`9800000005`, MPIN `1111`, OTP `987654`.

### 8.4 Fonepay QR (manual)
No free merchant API, so: `start` sends the kitchen's static Fonepay QR image (`FONEPAY_QR_IMAGE`, default `data/fonepay_qr.png`, served publicly at `/pay/fonepay/qr.png`) with "Scan, pay Rs X, write **CK-261219-007** in remarks, then tap *I have paid*." Order stays `awaiting_payment` / `payment_status=pending`. The `payments` row (`provider=fonepay`, `provider_ref=order_ref`) is **get-or-create** (the customer may come back to Fonepay after switching method), and `orders.set_payment_pending(order_id)` sets `payment_status=pending`. Customer tap `PAID:fonepay` or an image (screenshot) sets `orders.payment_claimed=true` (via `orders.set_payment_claimed`) and flags the order on the kitchen screen ("Customer says paid"). Staff check the Fonepay merchant app and press **Confirm payment** → `orders.mark_paid` → sink + notify. **Reject** → customer gets "payment not found, choose another method".

### 8.5 Reconciliation
A periodic task every 60 s re-checks `payments` in `initiated|pending` younger than 45 min (eSewa status API, Khalti lookup). Older ones become `expired`. Then it calls `orders.expire_unpaid(older_than_minutes=ORDER_PAYMENT_TIMEOUT_MINUTES)`: orders still `awaiting_payment` and unpaid, older than 60 min (default) and **not** `payment_claimed`, are cancelled and the customer is notified (§5). This covers customers who paid but closed the browser before the redirect, and stops abandoned orders from sitting on the board.

`orders.mark_paid(order_id, method=…, payment_ref=…)` rules (the return URL, poller and staff button may all fire):

* same `payment_ref` as `orders.paid_ref` → **no-op** (idempotent);
* order already paid by a **different** payment, or order `cancelled` → money taken twice / after cancel: set `orders.payment_alert = "DOUBLE PAYMENT - refund"` (shown in red on the kitchen board, logged at ERROR); nothing else changes;
* order unpaid but `method != orders.payment_method` (customer switched method after paying) → accept the payment, set `payment_method = method`, and set `payment_alert = "DOUBLE PAYMENT - refund"` only if a later payment for the other method also completes (covered by the rule above);
* otherwise → `payment_status=paid`, `paid_ref=payment_ref`, confirm (§9), notify.

`orders.mark_payment_failed(order_id, payment_ref=…)` is a **no-op** if the order is already paid/confirmed/cancelled or `payment_ref` is not the order's latest payment attempt (highest `payments.id`). Session changes from either method (`ORDER_PLACED` / `CHOOSE_PAYMENT`) only happen if the session's `context.pending_order_id` equals the order id. Both acquire the per-user lock (§11).

---

## 9. Kitchen output pipeline

`OrderSink.on_order_confirmed(order: OrderView) -> SinkResult` is called exactly once per order. The guard is a single conditional update in `OrderService`:

```sql
UPDATE orders SET status='confirmed', confirmed_at=:now, updated_at=:now
WHERE id=:id AND confirmed_at IS NULL
```

The sink runs only if `rowcount == 1`; a concurrent second confirm sees `rowcount == 0` and does nothing.

1. **Excel** (`app/kitchen/excel.py`): file `EXCEL_DIR/orders-YYYY-MM.xlsx` (Kathmandu month). Sheet `Orders`: `Order Ref | Date | Time | Channel | Customer | Phone | Address | Items | Subtotal | Delivery | Total | Payment Method | Payment Status | Status | Note`. Sheet `Items`: `Order Ref | Item Code | Item | Qty | Unit Price | Line Total`. Header row bold + frozen, created on first write. Writes guarded by a process-wide `threading.Lock`. **Formula injection**: any string cell value starting with `=`, `+`, `-` or `@` is written with a leading `'` (customer names, addresses and notes are untrusted). **Locked file**: if `~$orders-YYYY-MM.xlsx` (Excel) or `.~lock.orders-YYYY-MM.xlsx#` (LibreOffice) exists next to the file, or saving raises `PermissionError`, raise `ExcelLocked`: the order keeps `excel_written=false` (queued) and the periodic task retries. Staff must only open the **`-export`** copy, never the live monthly file (USER_GUIDE). Status changes later do **not** rewrite rows (Excel is an append-only log; the DB is the truth). A kitchen-screen button **Export** regenerates the month from DB into `orders-YYYY-MM-export.xlsx`.
2. **Ticket** (`app/kitchen/ticket.py`): pure function `render_ticket(order) -> Ticket` (list of styled lines; width `PRINTER_COLUMNS`, default 48 for 80 mm Font A, 32 for 58 mm). Content: kitchen name, big order ref, time, channel, items (`2 x Chicken Steam Momo   640`), note, totals, payment method + PAID/COD DUE/UNPAID, customer name, phone, address (wrapped).
3. **Printer** (`app/kitchen/printer.py`), `PRINTER_BACKEND`:
   * `escpos_network` – `escpos.printer.Network(PRINTER_HOST, PRINTER_PORT=9100)`, bold/double-height for ref, cut.
   * `escpos_usb` – `escpos.printer.Usb(PRINTER_USB_VENDOR_ID, PRINTER_USB_PRODUCT_ID)` (needs `pyusb` + libusb; Windows needs a WinUSB driver via Zadig).
   * `system` – write ticket as `.txt` to `data/tickets/` and send to OS printer: macOS/Linux `lp [-d PRINTER_NAME] -n COPIES file`; Windows `os.startfile(file, "print")` (default printer).
   * `file` – only write `data/tickets/{order_ref}-{n}.txt` (dev/CI default).
   * `none` – disabled.
   Print runs in a worker thread (`anyio.to_thread.run_sync`), `PRINT_COPIES` (default 1), under **one printer-wide `threading.Lock`** so two tickets never interleave. ESC/POS backends replace every non-ASCII character with `?` before sending (cheap printers have no Devanagari code page; the `.txt` file keeps the original text). Failures are logged, stored in `orders.print_error`, and shown on the kitchen screen with a **Reprint** button; they never break the order. Windows `os.startfile(file, "print")` is **best-effort**: it only hands the file to the default printer's app and reports no printer errors, so success means "sent to Windows", not "printed".

### Kitchen screen
`GET /kitchen` (HTTP Basic auth `KITCHEN_USERNAME`/`KITCHEN_PASSWORD`; LAN/localhost only, unless `KITCHEN_PUBLIC=true`, which lets it through the tunnel only with Cloudflare Access's `Cf-Access-Jwt-Assertion` header; 10 wrong passwords per visitor in 10 minutes give 429). `KITCHEN_PASSWORD` is **always** enforced: if unset, a random password (`secrets.token_urlsafe(12)`) is generated at startup and logged once at WARNING. Every kitchen `POST` checks `Origin` (or, if absent, `Referer`) and rejects with 403 when neither is present or its host differs from the request `Host` (CSRF). `orders.payment_alert` and `orders.print_error` are shown in red on the order card; the alert has a **Clear alert** button. Auto-refresh every `KITCHEN_REFRESH_SECONDS` (10). Columns: Awaiting payment, New (confirmed), Preparing, Ready, Out for delivery; delivered/cancelled today in a collapsed list. Actions (HTML forms, POST + redirect): advance status, cancel, confirm/reject Fonepay payment, reprint, reload menu, export Excel. Header shows today's order count/revenue, printer/LLM status and the WhatsApp budget meter.

---

## 10. Configuration (`.env`)

| Variable | Default | Purpose |
|---|---|---|
| `APP_ENV` | `dev` | `dev` \| `prod` |
| `APP_HOST` / `APP_PORT` | `127.0.0.1` / `8000` | uvicorn bind (`0.0.0.0` to allow LAN tablets) |
| `APP_SECRET_KEY` | — (required in prod) | signs pay-link tokens |
| `PUBLIC_BASE_URL` | `http://localhost:8000` | tunnel URL, e.g. `https://bot.mykitchen.com.np` |
| `DATABASE_URL` | `sqlite:///data/kitchen.db` | |
| `LOG_LEVEL` | `INFO` | |
| `KITCHEN_NAME` | `Himalayan Cloud Kitchen` | ticket/bot text |
| `KITCHEN_PHONE` | — | hand-off number |
| `WHATSAPP_CHAT_NUMBER` | — | international number for the "Return to WhatsApp" button on payment pages |
| `TIMEZONE` | `Asia/Kathmandu` | |
| `OPEN_HOURS` | `10:00-21:30` | |
| `ORDER_PREFIX` | `CK` | |
| `MIN_ORDER_NPR` | `300` | |
| `DELIVERY_FEE_NPR` | `100` | |
| `FREE_DELIVERY_ABOVE_NPR` | `2000` | 0 = never free |
| `SESSION_TIMEOUT_MINUTES` | `60` | not applied in `AWAITING_PAYMENT` |
| `ORDER_PAYMENT_TIMEOUT_MINUTES` | `60` | unpaid, unclaimed orders auto-cancelled after this |
| `HANDOFF_MINUTES` | `30` | |
| `MENU_FILE` / `FAQ_FILE` | `data/menu.yaml` / `data/faq.md` | |
| `MESSAGES_FILE` | `data/messages.yaml` | Customer wording ([CUSTOMIZING_MESSAGES](CUSTOMIZING_MESSAGES.md)) |
| `META_GRAPH_VERSION` | `v26.0` | |
| `META_VERIFY_TOKEN` | — | webhook GET handshake |
| `META_APP_SECRET` | — | X-Hub-Signature-256 for Messenger + WhatsApp (and IG in `facebook_login` mode) |
| `MESSENGER_ENABLED` | `false` | |
| `MESSENGER_PAGE_ACCESS_TOKEN` | — | long-lived Page token |
| `INSTAGRAM_ENABLED` | `false` | |
| `INSTAGRAM_API_MODE` | `instagram_login` | or `facebook_login` |
| `INSTAGRAM_ACCESS_TOKEN` | — | IG user token (`instagram_login`) or Page token |
| `INSTAGRAM_APP_SECRET` | — | falls back to `META_APP_SECRET` |
| `WHATSAPP_ENABLED` | `false` | |
| `WHATSAPP_ACCESS_TOKEN` | — | permanent System User token |
| `WHATSAPP_PHONE_NUMBER_ID` | — | |
| `WHATSAPP_MARK_READ` | `true` | |
| `WHATSAPP_MONTHLY_FREE` | `1000` | |
| `WHATSAPP_BUDGET_WARN_AT` | `800` | |
| `WHATSAPP_HARD_STOP` | `false` | |
| `NOTIFY_STATUSES_MESSENGER` / `_INSTAGRAM` / `_WHATSAPP` | `confirmed,ready,out_for_delivery` / same / `out_for_delivery` | |
| `LLM_PROVIDER` | `ollama` | `ollama` \| `openai_compat` \| `none` |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434` | |
| `LLM_MODEL` | `qwen2.5:1.5b` | Apache-2.0 licence (see AI_SETUP.md) |
| `LLM_BASE_URL` / `LLM_API_KEY` | — | openai_compat only |
| `LLM_TIMEOUT_SECONDS` | `8` | |
| `PAYMENT_METHODS` | `cod,esewa,khalti,fonepay` | order shown to customer |
| `ESEWA_ENV` | `test` | `test` \| `live` |
| `ESEWA_PRODUCT_CODE` | `EPAYTEST` | |
| `ESEWA_SECRET_KEY` | `8gBm/:&EnhH.1/q(` (test only) | |
| `ESEWA_FORM_URL` / `ESEWA_STATUS_URL` | derived from `ESEWA_ENV` | override if eSewa changes hosts |
| `KHALTI_ENV` | `test` | |
| `KHALTI_SECRET_KEY` | — | |
| `KHALTI_BASE_URL` | derived | |
| `FONEPAY_QR_IMAGE` | `data/fonepay_qr.png` | |
| `EXCEL_DIR` | `data/orders` | |
| `PRINTER_BACKEND` | `file` | `escpos_network` \| `escpos_usb` \| `system` \| `file` \| `none` |
| `PRINTER_HOST` / `PRINTER_PORT` | — / `9100` | |
| `PRINTER_USB_VENDOR_ID` / `PRINTER_USB_PRODUCT_ID` | — | hex, e.g. `0x0416` |
| `PRINTER_NAME` | — | CUPS queue (system backend) |
| `PRINTER_COLUMNS` | `48` | |
| `PRINT_COPIES` | `1` | |
| `KITCHEN_USERNAME` / `KITCHEN_PASSWORD` | `kitchen` / — | always enforced; random one generated and logged at startup if unset |
| `KITCHEN_REFRESH_SECONDS` | `10` | |

In `APP_ENV=prod` the app refuses to start if `APP_SECRET_KEY`, `META_VERIFY_TOKEN`, `KITCHEN_PASSWORD` or an enabled channel's token/secret is missing, or if `ESEWA_ENV=live` while the secret is still the public test key.

---

## 11. Error handling & idempotency

* **Webhook ack fast**: `POST /webhooks/*` verifies the signature, parses, schedules `process_message` per message with `BackgroundTasks`, returns `200 "EVENT_RECEIVED"` in < 100 ms. Meta retries non-200 responses, so we return 200 even for events we ignore. Invalid signature → 403 and nothing processed.
* **Idempotency (claim inside processing)**: the route does **not** claim message ids. `process_message` takes the per-user lock, skips the message if `processed_messages` already has its id, and the engine inserts the id in **the same DB transaction that saves the session/cart state** at the end of handling (`IntegrityError` → duplicate → roll back, send nothing). Behaviour: a message whose handling was interrupted (crash/restart) is not marked processed, so a redelivery by Meta is handled instead of dropped; a message already acked with 200 and lost in a crash before handling is not redelivered by Meta, and the customer simply sends it again. Orders carry `source_message_id` (unique), so replaying a `CONFIRM:yes` returns the existing order instead of creating a second one.
* **Per-user serialisation**: `app/core/locks.py` (core) owns one `asyncio.Lock` per (`channel`, `user_id`). The webhook `process_message` and the order service's payment events (`mark_paid`, `mark_payment_failed`, `expire_unpaid`) use it, so a payment callback never races a customer tap on the same session.
* **Order refs**: `next_order_ref` runs inside the `BEGIN IMMEDIATE` order-creation transaction; on `IntegrityError` (unique `order_ref`) retry up to 3 times.
* **Engine never raises to the router**: any exception → log with traceback → send one generic "Sorry, something went wrong. Type *menu* to start again." → session reset to `IDLE` (cart kept).
* **Send failures**: retry once on 5xx/timeout (backoff 1 s); 4xx logged in `outbound_log` (e.g. code 131047 = outside 24 h window, 10 = permission) and not retried.
* **Payments**: every state change goes through `orders.mark_paid` / `orders.mark_payment_failed`, both idempotent; amounts verified server-side; provider callbacks never trusted without lookup/status API.
* **Sink**: Excel and print failures are isolated (try/except each), flagged on the order, retried (Excel automatically, print via button).
* **Startup**: create DB/dirs, load menu (invalid menu → refuse to start with a clear error), log a one-line config summary (never secrets).
* **Logging**: stdlib `logging`, rotating file `data/logs/app.log` (5 × 2 MB) + console. Phone numbers masked in logs (`98******12`).

---

## 12. Cost notes (target: NPR 0/month)

| Item | Cost |
|---|---|
| Messenger Send API, Instagram Messaging API | Free |
| WhatsApp Cloud API | Inbound free; service replies in 24 h window: first 1,000/month/number free, then charged (from 1 Oct 2026, see §6 and the Twilio notice cited there). Utility templates in the window are also charged; templates are **not used**. Fonepay QR step = 2 billable messages. Budget counter + lean mode keep us inside the free 1,000. |
| Hosting | Kitchen PC + Cloudflare Tunnel (free). Named tunnel needs a domain on Cloudflare: free `.com.np` from register.com.np (Nepali citizens/companies) or any cheap domain; quick tunnels (`trycloudflare.com`) are free but the URL changes on restart (dev only). |
| AI | Ollama local: free. Optional OpenAI-compatible free tiers (e.g. Groq) for weak PCs. |
| eSewa / Khalti | No monthly fee; per-transaction merchant commission set in their merchant agreement. |
| Fonepay | Free static QR via the kitchen's bank. |
| Printer | One-time hardware. |

---

## 13. Security notes

* Repo is **public**: secrets only in `.env` (git-ignored); `.env.example` holds placeholders and the public eSewa test key only. `data/` (DB, Excel, tickets, logs, QR) is git-ignored except `data/menu.yaml`, `data/faq.md`, `data/messages.yaml`, `data/.gitkeep`.
* Webhooks: `X-Hub-Signature-256: sha256=<hex HMAC-SHA256(app_secret, raw_body)>`, compared with `hmac.compare_digest` on the **raw bytes** before JSON parsing. GET handshake: `hub.mode == "subscribe"` and `hub.verify_token == META_VERIFY_TOKEN` → return `hub.challenge` as plain text, else 403.
* Tunnel ingress exposes only the web store (`/`, `/search`, `/shop/*`, `/p/*`, `/cart`, `/checkout`, `/track/*`, `/orders`, `/orders/lookup`, `/profile`, `/profile/*`, `/login`, `/login/verify`, `/logout`, `/api/store/*`, `/manifest.webmanifest`, `/sw.js`, `/static/store/*`, `/static/icons/*`, `/static/menu/*`), `/privacy`, `/static/og.png`, `/webhooks/*`, `/pay/*`, `/o/*` (tap-to-order page: HMAC-signed per-customer links with expiry, form key + same-site origin on POST, rate limits, server-side prices) and `/healthz`; everything else returns 404 at Cloudflare. Defence in depth in the app (`app/web/middleware.py`, core): any request carrying a `CF-Connecting-IP` header whose path is not in `PUBLIC_EXACT` or under `PUBLIC_PREFIXES` gets **404**, so a tunnel misconfiguration never exposes `/kitchen`. Kitchen screen additionally behind Basic auth (always on), CSRF-checked POSTs, and should be accessed on localhost/LAN.
* Pay links carry an HMAC token; payment status only changes after server-to-server verification.
* Input limits: inbound text truncated to 1000 chars before NLU; names/addresses stripped of control characters; Jinja2 autoescape on.
* LLM prompt injection: the model only returns an intent + item codes + a short FAQ answer; it can't change prices, orders or state directly.
* Personal data (name/phone/address) stays on the kitchen PC; `scripts/purge_old.py` (deploy workstream) can delete customer PII older than N days.
* Tokens: WhatsApp via a System User permanent token; Page token long-lived; document rotation in META_SETUP.md.
