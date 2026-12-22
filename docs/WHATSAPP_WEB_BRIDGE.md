# WhatsApp web bridge (unofficial linked-device mode)

Use this only when the official **WhatsApp Cloud API** ([META_SETUP.md](META_SETUP.md)) is not available
to you, for example because Meta blocked your business portfolio. It connects an **ordinary WhatsApp
or WhatsApp Business app number** to Chulo the way WhatsApp Web does: you scan a QR code on the phone
and the bot becomes one of its linked devices.

The official Cloud API stays the default (`WHATSAPP_PROVIDER=cloud_api`). Nothing changes unless you
switch the provider.

## Read this first: the risks

- **It is unofficial and against WhatsApp's terms of service.** The bridge uses
  [Baileys](https://github.com/WhiskeySockets/Baileys), an open-source library that talks to WhatsApp's
  servers like WhatsApp Web does. WhatsApp does not allow automated or bulk use of personal or
  WhatsApp Business app accounts.
- **The number can be banned at any time, without warning, and you may not get it back.** Use a
  **spare SIM** that you can afford to lose, never your personal number or the number printed on your
  shop signs.
- **Keep volume low and human.** The bot only answers customers who write first. Never use it to send
  bulk, promotional or unsolicited messages, never add it to groups, never message lists of numbers.
  The bridge waits 0.5 to 2 seconds and shows "typing..." before each reply and limits how fast it
  writes to one chat (20 messages a minute); Chulo ignores a customer who sends more than 12 messages a
  minute.
- **Switch back to the official Cloud API as soon as you can**: set `WHATSAPP_PROVIDER=cloud_api` in
  `.env` and restart (see [Switching back](#switching-back-to-the-official-cloud-api)).
- WhatsApp changes its protocol from time to time. When that happens the bridge stops working until
  Baileys is updated ([Updating](#updating-the-bridge)).
- The linked-device keys in `data/wa-auth/` are as sensitive as the phone itself: anyone with that
  folder can read and send messages as your number. It is in `.gitignore`; do not copy it anywhere.

## What changes for customers

| | Official Cloud API | Web bridge |
|---|---|---|
| Buttons and lists | Yes | No. Choices are WhatsApp polls the customer taps (or numbered text with `WHATSAPP_WEB_POLLS=false`); typed numbers always work |
| Tap-to-order page | Yes | Yes: the welcome and menu start with a personal order link |
| Typed numbers and words | Yes | Yes (the same engine) |
| Payment links | Button | Plain link in the message |
| Fonepay QR | Image | Image |
| Cost | First 1,000 bot replies a month free | Free (no Meta billing, no 24 hour window) |
| Status updates (`NOTIFY_STATUSES_WHATSAPP`) | Only inside 24 h of the customer's last message | Any time |
| Risk | None | Number can be banned |

### Tap-to-choose polls

WhatsApp does not show buttons or lists on a QR-linked number, but every WhatsApp app shows
**polls**. With `WHATSAPP_WEB_POLLS=true` (the default) each choice of 2 to 12 options is sent as a
single-choice poll: first the message text, then the poll with the question and the options. The
customer taps an option and the bot answers as if they had typed its number.

```text
Namaste Sita 🙏
Welcome to *Himalayan Cloud Kitchen*.
🕙 Open today 10:00 AM - 9:30 PM

[poll] What would you like today? Pick an option or type your order, e.g. 2 chicken momo.
  ( ) 1. View menu
  ( ) 2. Talk to staff
```

- Options keep the numbers of the text menu (`0. Back` is last), so typing `1` still works.
  Quantity polls show just `1`, `2`, `3` (and `Remove`).
- Poll text is plain: no bold, no pictures, up to 100 characters per option (prices are included
  after the dish name).
- A single option (for example "Use this number") and more than 12 options stay numbered text.
- The question is the message's last line when it asks something ("...?" or "...:"); otherwise it is
  `poll_question` from `data/messages.yaml` ("Tap your choice:").
- The bridge remembers each poll it sent (options and the poll's secret key) in
  `data/wa-polls.json` for 24 hours (`BRIDGE_POLL_TTL_HOURS`), so a tap still counts after a restart.
  The file is git-ignored; deleting it only means taps on older polls are ignored.
- A tap that is changed or withdrawn later is ignored; the customer can tap again on the newest poll.

To go back to numbered text menus set `WHATSAPP_WEB_POLLS=false` and restart the bot.

### Numbered menus

With polls off, or for a single option, a menu on the bridge looks like this:

```text
*Momo*

Choose an item (🟢 veg, 🔴 non-veg):

1. Chicken Steam Momo
    🔴 Rs 220 · 10 pcs with tomato achar
2. Buff Steam Momo
    🔴 Rs 200 · 10 pcs with tomato achar
0. Back

_Reply with a number, or 0 to go back_
```

`0` always means Back (or the menu when there is nothing to go back to). For quantities the customer
simply types the number they want (for example `2`), or `0` to remove the item. Every message,
including these hints, can be reworded in `data/messages.yaml`
([CUSTOMIZING_MESSAGES.md](CUSTOMIZING_MESSAGES.md)); try it with
`python -m scripts.chat_cli --channel whatsapp --no-llm --reset --bridge`.

### The tap-to-order link (optional, off by default)

Ordering happens in the chat with tappable polls. If you also want a web menu, set
`WEB_ORDER_ENABLED=true`: when a customer says hi or asks for the menu, the bot first sends their **personal order link**
(`https://<your address>/o/...`, valid 2 hours). It opens a menu page with + / - buttons, a running
total and a short checkout; the order is placed with the same rules as the chat and the receipt
comes back in WhatsApp. See [USER_GUIDE](USER_GUIDE.md#orders-from-the-tap-to-order-page). The link
is not repeated within an hour; typing **link** always sends a new one. Turn it off again with
`WEB_ORDER_ENABLED=false`.

When a customer types **staff**, the bot goes quiet in that chat and the kitchen board shows a
**Wants staff** bar: answer from the phone's normal WhatsApp app, then press **Bot back on**
([USER_GUIDE](USER_GUIDE.md#a-customer-wants-staff)).

## How it works

```text
customer's WhatsApp  <->  WhatsApp servers  <->  bridge (Node.js, 127.0.0.1:3001)  <->  Chulo (127.0.0.1:8000)
```

- `bridge/whatsapp-web/` is a small Node.js program. It keeps the linked-device session in
  `data/wa-auth/`, forwards each new one-to-one text message to Chulo at
  `/internal/whatsapp-web/inbound`, and sends Chulo's replies (`/send`, `/send-image`,
  `/send-poll`). A tap on a poll reaches the bridge as an encrypted vote; Baileys decrypts it with
  the poll's secret and the bridge forwards it to Chulo as a `poll_vote` carrying the option's id
  (for example `CAT:momo`) and its number.
- Groups, status updates, broadcasts, channels, reactions and your own messages are ignored. Photos,
  voice notes and stickers get the usual "I can only read text" reply.
- Both programs listen only on `127.0.0.1`, and they share a secret, `BRIDGE_TOKEN`. The `/internal`
  path is never reachable through the Cloudflare tunnel.
- Customers are stored under their phone number, the same id the Cloud API uses, so their saved
  name and address carry over if you switch providers later.

## Setup on the Mac

### 1. Install Node.js 20 or newer

The kitchen Mac does not need Homebrew. Pick one:

- **Official installer (simplest).** Open <https://nodejs.org/en/download>, download the **macOS
  Installer (.pkg)** for the current **LTS** version, open it and click through. It installs `node` and
  `npm` in `/usr/local/bin`.
- **nvm (no administrator password).** In Terminal:

  ```bash
  curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
  # close and reopen Terminal, then:
  nvm install --lts
  ```

- **Portable folder.** Download the **macOS Binary (.tar.gz)** for your Mac (Apple silicon: `arm64`,
  Intel: `x64`) from the same page and unpack it, for example into a `tools` folder. Then add its
  `bin` folder to `PATH` in every Terminal you use for Chulo:
  `export PATH="$HOME/Desktop/Bholiferi/tools/node-v22.12.0-darwin-arm64/bin:$PATH"` (use your
  folder's real name).

Check: `node --version` must print `v20` or higher.

### 2. Switch the provider in `.env`

In the Chulo folder, open `.env` and set:

```bash
WHATSAPP_ENABLED=true
WHATSAPP_PROVIDER=web_bridge
```

`BRIDGE_TOKEN` is filled in by the setup script. If it is empty, put any long random text there
(letters and numbers only). Leave `BRIDGE_URL=http://127.0.0.1:3001` and `BRIDGE_PORT=3001` unless
port 3001 is taken; if you change the port, change it in both lines.
The Cloud API values (`WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `META_APP_SECRET`) are not
needed in this mode.

### 3. Install the bridge packages

```bash
scripts/setup.sh          # or only the bridge: make bridge-install
```

The setup script installs the bridge's packages when `WHATSAPP_PROVIDER=web_bridge`.

### 4. Start everything and link the number

Restart the bot so it reads the new `.env` (`make run`, or if auto-start is installed:
`launchctl kickstart -k gui/$(id -u)/np.kitchenbot.app`). Then, in a second Terminal:

```bash
make bridge
```

The first time, a QR code appears in the Terminal. You can also open the page printed by
`make bridge-qr` (normally <http://127.0.0.1:3001/qr>) in a browser on the Mac; it refreshes by itself.

On the phone with the spare SIM's WhatsApp:

1. Open WhatsApp.
2. iPhone: **Settings** > **Linked devices**. Android: **three dots** > **Linked devices**.
3. Tap **Link a device** and point the phone at the QR code.

The Terminal says `WhatsApp linked and connected` and the QR page shows **Linked**. Keep the phone
charged and online at least once every two weeks, or WhatsApp unlinks the device.

### 5. Test

```bash
make doctor
```

The bridge rows must show `Node.js PASS`, `Bridge packages PASS` and `Bridge link PASS` (the
`WhatsApp bridge WARN` row is the permanent risk reminder). Then send `hi` to the number from another
phone and order something with Cash on Delivery.

### 6. Start automatically

Stop `make bridge` (Ctrl+C), then:

```bash
make autostart-install
```

With `WHATSAPP_PROVIDER=web_bridge` in `.env` this also installs the LaunchAgent
`np.kitchenbot.whatsapp-bridge` (starts at login, restarts if it stops; logs in
`data/logs/launchd-bridge.*.log`). It uses the `node` found on `PATH` when you run the command, so
run it from a Terminal where `node --version` works. Force it on or off with
`.venv/bin/python -m scripts.autostart install --bridge` or `--no-bridge`. Linux gets the systemd unit
`kitchen-bot-whatsapp-bridge.service`. On Windows start it by hand: `node bridge\whatsapp-web\index.js`.

## Link, check or disconnect from the kitchen board

Click the **WhatsApp** pill on the kitchen board (or open `/kitchen/whatsapp`). The page shows:

* **Connected as ...1234** and a **Disconnect WhatsApp** button (with a confirm step). Disconnecting
  logs the computer out of WhatsApp's *Linked devices*, forgets the saved link and shows a new QR.
* **Not linked**: the QR to scan (WhatsApp > Settings > Linked devices > Link a device). The page
  refreshes every few seconds and turns to *Connected* once linked.
* **Bridge not running**: start it (`make bridge`, or its LaunchAgent).

The page talks to the bridge's token-protected `GET /status` and `POST /logout`; the bridge itself
stays on 127.0.0.1. With the board online (docs/DEPLOYMENT.md 4.4) this works from your phone too,
behind Cloudflare Access and the kitchen password. Never show the QR to anyone else: scanning it
takes over the bot's number.

## Troubleshooting

| Problem | Fix |
|---|---|
| `make doctor`: `Node.js FAIL node not found` | Install Node.js (step 1), or add its `bin` folder to `PATH`. With a portable folder you can also run `make bridge NODE=/full/path/to/node`. |
| `Bridge packages FAIL` | `make bridge-install` |
| `Bridge link WARN bridge not running` | `make bridge`, or check `data/logs/launchd-bridge.err.log` |
| `Bridge link WARN ... not linked` | Open the QR page (`make bridge-qr`) and scan it again |
| QR keeps changing before you scan | Normal: each code lasts about 20 seconds; the page refreshes by itself |
| Bridge log: `Chulo refused the message` | `BRIDGE_TOKEN` differs between the bot and the bridge, or the bot runs without `WHATSAPP_ENABLED=true` / `WHATSAPP_PROVIDER=web_bridge`. Fix `.env` and restart both. |
| Bridge log: `Chulo is not reachable` | Start the bot (`make run`). The bridge retries each message a few times. |
| Bridge log: `logged this device out` | You removed the device on the phone, or WhatsApp unlinked it. The bridge clears `data/wa-auth/` and shows a new QR. |
| Bridge log: `Another bridge or WhatsApp Web session took over` | Only one bridge may run. Stop the other copy (for example `make bridge` in another Terminal while the LaunchAgent runs), then restart. |
| `cannot listen on port 3001` | Another bridge is already running, or change `BRIDGE_PORT` and `BRIDGE_URL`. |
| Customers see numbered menus, not polls | Restart the bridge after updating (the bot falls back to numbers while the bridge has no `/send-poll`), and check `WHATSAPP_WEB_POLLS=true`. |
| Taps on a poll do nothing | The poll is older than 24 hours or `data/wa-polls.json` was deleted: the customer types the number or *menu*. Bridge log level `debug` shows "vote on an unknown or expired poll". |
| The number was banned | Stop the bridge, delete `data/wa-auth/`, and either link another spare number or switch back to the Cloud API. Do not keep re-linking banned numbers. |

To unlink completely: stop the bridge, remove the device in WhatsApp > Linked devices, delete
`data/wa-auth/`.

## Updating the bridge

The Baileys version is pinned in `bridge/whatsapp-web/package.json` and `package-lock.json`. When the
bridge stops connecting after a WhatsApp update, a developer updates the pin (check the
[Baileys releases](https://github.com/WhiskeySockets/Baileys/releases)), runs `make bridge-test`, commits
the new lock file, and you run `make bridge-install` and restart the bridge.

## Switching back to the official Cloud API

1. Finish [META_SETUP.md](META_SETUP.md) for WhatsApp. Use a new number, or move this one after
   deleting its account in the WhatsApp app (the Cloud API refuses numbers that are still in use there).
2. In `.env`: `WHATSAPP_PROVIDER=cloud_api` and fill in the Cloud API values.
3. Remove the auto-start services and install them again without the bridge:
   `make autostart-uninstall`, then `make autostart-install`.
4. Restart the bot and run `make doctor`.
