# Customizing the bot's messages

Every message the bot sends to customers is in one file, **`data/messages.yaml`**. You can change the
wording (greeting, receipt, delivery time, "talk to staff" reply ...) without touching any code.

Prices, items and categories are not here: they come from `data/menu.yaml`. Answers to questions
(opening hours, delivery area ...) are in `data/faq.md`.

## Change a message in 4 steps

1. Open `data/messages.yaml` in a text editor (TextEdit: **Format → Make Plain Text** first).
2. Change the text after the colon. Keep the key on the left exactly as it is.
3. Check the file:

   ```bash
   .venv/bin/python -m scripts.seed --check-messages
   ```

   It prints `OK`, or the exact line to fix, for example
   `welcome: unknown placeholder {shop} (allowed: {kitchen})`.
4. On the kitchen board press **Reload menu** (it reloads the messages too), or restart Chulo.
   If the file has a mistake, the board says so and keeps the old wording; customers never see a
   broken message.

Try the result in the terminal before customers do:

```bash
.venv/bin/python -m scripts.chat_cli --channel whatsapp --no-llm --reset --bridge
```

## The rules

| Rule | Example |
|---|---|
| Text with a `:` , `#`, `{` or an emoji at the start goes in double quotes | `hello: "Namaste 🙏"` |
| A text over several lines starts with `\|-` and every line is indented by two spaces | see `help:` |
| `{name}` style placeholders are filled in by the bot. Use only the ones the key already has | `welcome: "Welcome to *{kitchen}*."` |
| `*bold*` and `_italic_` work on WhatsApp. Messenger and Instagram show plain text | `"*Total: {amount}*"` |
| Button labels (keys starting with `opt_`, the `method_` names and `*_list_button`) are 20 characters at most | `opt_menu: "View menu"` |
| Keep every key. A missing or unknown key is an error | |

If you get stuck, compare with the original file on GitHub, or copy it back with
`git checkout data/messages.yaml`.

## The messages customers see most

| Key | When | Placeholders |
|---|---|---|
| `hello`, `hello_named`, `welcome` | First lines of the welcome | `{name}` (first name), `{kitchen}` (`KITCHEN_NAME`) |
| `hours_open`, `hours_closed` | Welcome, open or closed now | `{hours}` from `OPEN_HOURS` |
| `delivery_info`, `delivery_info_flat`, `delivery_info_free` | Welcome | `{fee}`, `{free_above}` from `.env` |
| `greeting_prompt`, `home_prompt` | Last line of the welcome / after cancel | |
| `help` | Customer types *help* | |
| `items_text`, `item_row`, `veg_marker`, `nonveg_marker` | Item lists | `{marker}`, `{price}`, `{description}` |
| `cart_title`, `line`, `subtotal`, `delivery`, `total`, `free_delivery_progress` | Cart and receipts | `{qty}`, `{item}`, `{amount}` |
| `saved_details` | Returning customer at checkout | `{name}`, `{phone}`, `{address}` |
| `ask_name`, `ask_phone_wa`, `ask_address` | Checkout questions | `{masked}` (their WhatsApp number, partly hidden) |
| `review_title`, `review_prompt` | Order check before confirming | |
| `order_confirmed`, `cod_due`, `eta`, `track_hint` | Cash on Delivery receipt | `{name}`, `{amount}` |
| `online_pay`, `pay_button`, `pay_footer` | eSewa / Khalti link | `{amount}`, `{method}` |
| `fonepay_qr` | Caption of the Fonepay QR | `{amount}`, `{ref}` |
| `payment_received` | Online payment confirmed | `{amount}`, `{method}`, `{name}` |
| `status_*` | *status* reply and order updates from the board | `{ref}`, `{amount}` |
| `handoff`, `handoff_call`, `handoff_closed` | Customer types *staff* | `{minutes}` (`HANDOFF_MINUTES`), `{phone}` (`KITCHEN_PHONE`), `{hours}` |
| `not_understood`, `text_only`, `generic_error` | Something went wrong | |
| `web_order_link` | Before the welcome and the menu: the personal tap-to-order link | `{url}` (the link), `{valid}` (`web_order_hours` or `web_order_minutes`, e.g. "2 hours") |
| `web_order_empty`, `web_order_failed`, `web_order_expired`, `web_order_placed` | Shown on the tap-to-order page | `{ref}` (order number) in `web_order_placed` |
| `poll_question` | Question of a tap-to-choose poll (web bridge) when the message has no question of its own | |

The full list of keys and placeholders is in `SPEC` in
[app/core/messages.py](../app/core/messages.py). The file itself has a comment above each group.

### Delivery time

The receipt says `eta: "⏱️ Delivery in about 30–45 minutes."`. Change it when it rains or during
festivals; press **Reload menu** and new receipts use it.

### Status updates

Which order updates are sent is set in `.env`, not here: `NOTIFY_STATUSES_WHATSAPP` (default
`out_for_delivery`). With the free [WhatsApp web bridge](WHATSAPP_WEB_BRIDGE.md) you can send more,
for example `NOTIFY_STATUSES_WHATSAPP=preparing,out_for_delivery,delivered`. On the official Cloud API
each update counts against the monthly free messages.

## How menus look on WhatsApp

With the web bridge (`WHATSAPP_PROVIDER=web_bridge`) there are no buttons. Each choice is sent as a
WhatsApp poll the customer taps (`WHATSAPP_WEB_POLLS=true`, the default; see
[WHATSAPP_WEB_BRIDGE](WHATSAPP_WEB_BRIDGE.md#tap-to-choose-polls)). The poll options are the same
numbered lines, so typing the number works too. With polls off, or for a single option, the choice is
a numbered text menu, and **0 always means Back** (or the menu when there is nothing to go back to):

```text
*Momo*

Choose an item (🟢 veg, 🔴 non-veg):

1. Chicken Steam Momo
    🔴 Rs 220 · 10 pcs with tomato achar
2. Veg Steam Momo
    🟢 Rs 170 · 10 pcs, cabbage and paneer
0. Back

_Reply with a number, or 0 to go back_
```

The hint lines are `reply_hint`, `reply_hint_back`, `qty_hint` and `qty_hint_remove` (numbered menus
only; polls need no hint). Polls show text as typed, so `*bold*` and `_italic_` markers are removed
from poll questions and options. With the official
Cloud API the same options are real buttons and lists, and typed numbers still work.

Full example chats (a Cash on Delivery order and an eSewa order) are kept as test files in
[tests/fixtures/transcripts/](../tests/fixtures/transcripts/web_bridge_cod.txt); they show every
message in order.
