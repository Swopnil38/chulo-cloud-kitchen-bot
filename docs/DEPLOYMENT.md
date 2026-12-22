# Deployment guide (go live on the kitchen computer)

This guide puts the bot on the kitchen computer, makes it reachable by Meta, eSewa and Khalti through a
free **Cloudflare Tunnel**, and makes everything start by itself after a restart or power cut.

The **primary path is a Mac** (the owner's kitchen computer). Linux and Windows notes follow each step.
Plan for about **1-2 hours**, plus waiting for a domain if you do not have one yet.

What runs on the computer:

| Program | What it does | Starts automatically by |
|---|---|---|
| Chulo (`python -m scripts.serve`) | Web app: webhooks, payment pages, kitchen board on port 8000. Always **one** worker. | launchd (Mac), systemd (Linux), Task Scheduler (Windows) |
| `cloudflared` | Cloudflare Tunnel: gives the bot a public `https://` address without opening router ports | same |
| Ollama (optional) | Local AI model that reads typed orders | Ollama app at login (Mac/Windows), its own systemd service (Linux) |
| Daily backup (Mac) | Copies the database and Excel files to `backups/` at 23:50 | launchd |

Contents:

1. [Computer requirements](#1-computer-requirements)
2. [Install the bot](#2-install-the-bot)
3. [Try it locally](#3-try-it-locally)
4. [Cloudflare Tunnel](#4-cloudflare-tunnel)
5. [Production settings](#5-production-settings)
6. [Start automatically](#6-start-automatically)
7. [Updating](#7-updating)
8. [Backups](#8-backups)
9. [Troubleshooting](#9-troubleshooting)

---

## 1. Computer requirements

| | Minimum | Recommended |
|---|---|---|
| Computer | Any Mac (Intel or Apple Silicon) with macOS 12+, a Linux PC, or Windows 10/11 | Apple Silicon Mac mini / MacBook with 8 GB RAM |
| RAM | 4 GB (bot alone, or with `qwen2.5:1.5b`) | 8 GB (room for Ollama + browser + Excel) |
| Disk | 5 GB free | 10 GB free (models, Excel files, backups) |
| Python | 3.11 | 3.13 |
| Network | Any home/office internet; no public IP or port forwarding needed | Wired Ethernet for the computer and the LAN printer |
| Power | | A small UPS: a power cut otherwise stops the bot until the computer is back on |

The AI model is optional. Without it (`LLM_PROVIDER=none`) buttons and the keyword matcher still take
orders. RAM per model is in [AI_SETUP.md](AI_SETUP.md#1-which-option-should-i-choose).

---

## 2. Install the bot

### macOS (primary)

1. Install the Apple command-line tools and Homebrew (once):

   ```bash
   xcode-select --install
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   ```

2. Install Python, Git and cloudflared:

   ```bash
   brew install python@3.13 git cloudflared
   ```

3. Get the code into your **home folder** (not *Desktop*, *Documents* or *Downloads*: macOS blocks
   background services from reading those folders):

   ```bash
   cd ~
   git clone https://github.com/<your-account>/chulo-cloud-kitchen-bot.git chulo
   cd ~/chulo
   ```

4. Run the one-command setup:

   ```bash
   make setup          # same as: scripts/setup.sh
   ```

   It creates `.venv`, installs the packages, creates `.env` with random secrets (and prints the kitchen
   board password), loads **demo orders** into a new database, checks the menu and runs the doctor.
   It is safe to run again; it never overwrites your `.env` values or an existing database.

5. Optional AI model: install Ollama and pull the default model, see [AI_SETUP.md](AI_SETUP.md).

   ```bash
   # download the app from https://ollama.com/download and open it once, then:
   ollama pull qwen2.5:1.5b
   ```

### Linux (Ubuntu/Debian)

```bash
sudo apt update && sudo apt install -y python3 python3-venv git make cups-client
cd ~ && git clone https://github.com/<your-account>/chulo-cloud-kitchen-bot.git chulo
cd ~/chulo && make setup
```

Install cloudflared from Cloudflare's package repository (see Cloudflare's *Downloads* page for
cloudflared) and Ollama with the commands in [AI_SETUP.md](AI_SETUP.md#linux-ubuntudebian).

Docker alternative (Linux servers with a **network** printer only): `cp .env.example .env`, fill it in,
then `docker compose up -d --build` and `docker compose exec ollama ollama pull qwen2.5:1.5b`. The data
folder is mounted from `./data` (it must be writable by user id 1000). USB printers and the system print
queue do not work from inside the container.

### Windows 10/11

1. Install Python 3.13 from python.org (tick **Add python.exe to PATH**) or `winget install Python.Python.3.13`.
2. Install Git (`winget install Git.Git`) and cloudflared (`winget install --id Cloudflare.cloudflared`).
3. In PowerShell:

   ```powershell
   cd $HOME
   git clone https://github.com/<your-account>/chulo-cloud-kitchen-bot.git chulo
   cd chulo
   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
   ```

`make` is usually not installed on Windows; every `make <x>` in this guide has a plain command in the
[Makefile](../Makefile) (for example `make doctor` is `.venv\Scripts\python -m scripts.doctor`).

---

## 3. Try it locally

```bash
make chat        # chat with the bot in this terminal (no Meta, no AI); type "hi"
make dev         # start the web app with auto-reload
```

Open the kitchen board at <http://127.0.0.1:8000/kitchen> (user `kitchen`, password from `.env`).
The demo orders from setup appear there. Print a test ticket with `make print-test`.

Check everything with the doctor:

```bash
make doctor
```

```text
Check             Result  Details
----------------  ------  ----------------------------------------
Python            PASS    Python 3.13
Menu              PASS    data/menu.yaml: 26 items
Database          PASS    sqlite:///data/kitchen.db (writable)
Printer           PASS    file: ok (tickets saved as files only)
AI model          WARN    Ollama up but qwen2.5:1.5b is not pulled
                          -> Run: ollama pull qwen2.5:1.5b
Meta: WhatsApp    SKIP    disabled
Public URL        WARN    http://localhost:8000 is not a public https address (Meta cannot reach it)
...
```

`FAIL` lines must be fixed; `WARN` lines are fine for testing. The exit code is 1 when anything fails.

---

## 4. Cloudflare Tunnel

Meta, eSewa and Khalti must reach the bot over `https://`. A Cloudflare Tunnel makes an outgoing
connection from the kitchen computer to Cloudflare, so you need **no public IP, no port forwarding and
no router changes**. It is free.

Only these addresses are public; everything else (including the kitchen board) gets a 404:

| Public path | Used by |
|---|---|
| `/`, `/privacy`, `/static/og.png` | Customers: home page with the menu, hours and an "Order on WhatsApp" button; privacy policy; the link-preview image |
| `/webhooks/messenger`, `/webhooks/instagram`, `/webhooks/whatsapp` | Meta |
| `/pay/...` | Customers' browsers for eSewa/Khalti pages and returns, the Fonepay QR image |
| `/o/...` | Customers' personal tap-to-order links (signed, valid 2 hours; `PUBLIC_BASE_URL` must be this `https://` address) |
| `/healthz` | `make doctor`, uptime monitors |

The app itself also refuses any other path that arrives through Cloudflare, so a tunnel mistake can never
expose `/kitchen`.

### 4.1 Quick tunnel (testing only, no account)

```bash
make dev           # terminal 1
make tunnel-dev    # terminal 2: prints https://<random-words>.trycloudflare.com
```

Put that address in `.env` as `PUBLIC_BASE_URL`, restart `make dev`, and use
`https://<random-words>.trycloudflare.com/webhooks/<channel>` as the callback URL in Meta
([META_SETUP.md](META_SETUP.md#3-webhooks-same-for-all-three-channels)).

The address **changes every time** cloudflared restarts, so you would have to update `.env` and Meta each
time. Use it only to try Meta's test number or the test payment wallets.

### 4.2 Domain options

A permanent (named) tunnel needs a domain whose DNS is managed by your free Cloudflare account:

| Option | Cost | Notes |
|---|---|---|
| **`.com.np` domain** from register.com.np (Mercantile) | Free | For Nepali citizens and companies registered in Nepal. Apply with citizenship / company documents; approval takes a few days. In the domain panel set the two **nameservers Cloudflare gives you**. |
| Any normal domain (`.com`, `.net`, ...) | About USD 10-15 per year | Buy it at Cloudflare Registrar (at cost) or any registrar and point its nameservers to Cloudflare. Paid with an international-use card (Nepali "dollar card"). |
| Quick tunnel (`trycloudflare.com`) | Free | URL changes on every restart: testing only (4.1). |

Use a sub-domain for the bot, e.g. `bot.mykitchen.com.np`. Your main domain can still point to a website.

### 4.3 Named tunnel (permanent address)

1. Create a free account at dash.cloudflare.com, **Add a site** (your domain, Free plan) and change the
   domain's nameservers as shown. Wait until Cloudflare says the site is *Active*.
2. On the kitchen computer:

   ```bash
   cloudflared tunnel login                         # opens the browser; pick your domain
   cloudflared tunnel create chulo                  # prints the tunnel ID and writes ~/.cloudflared/<ID>.json
   cloudflared tunnel route dns chulo bot.mykitchen.com.np
   cp deploy/cloudflared/config.example.yml deploy/cloudflared/config.yml
   ```

3. Edit `deploy/cloudflared/config.yml`: replace `<TUNNEL_ID>` (twice), the credentials path
   (`/Users/<you>/.cloudflared/<TUNNEL_ID>.json`) and `bot.example.com.np` (three times). This file and the
   `.json` credentials are git-ignored: never commit them.
4. Check the rules and run it once in the foreground:

   ```bash
   cloudflared tunnel --config deploy/cloudflared/config.yml ingress validate
   cloudflared tunnel --config deploy/cloudflared/config.yml ingress rule https://bot.mykitchen.com.np/kitchen
   # -> must match the last rule (http_status:404)
   make tunnel
   ```

5. From your phone (on mobile data, not the kitchen Wi-Fi) open `https://bot.mykitchen.com.np/healthz`:
   it must show `{"status":"ok"}`, and `https://bot.mykitchen.com.np/kitchen` must show a 404.
   `https://bot.mykitchen.com.np/` shows the kitchen's home page with the menu.

**Upgrading from 0.3.0 or older?** Your `config.yml` has no rule for the home page yet, so `/` shows an
empty 404 page. Copy the "Customer home page" rule from `config.example.yml` into your `config.yml` (same
hostname as the other rules, above the last catch-all rule), then restart the tunnel. The home page uses
`KITCHEN_NAME`, `KITCHEN_TAGLINE`, `OPEN_HOURS`, the delivery settings, `data/menu.yaml`, the *Delivery
area* and *Delivery time* answers in `data/faq.md`, and `WHATSAPP_CHAT_NUMBER` for the order button.

Press Ctrl+C to stop the foreground tunnel; section 6 makes it start by itself.

### 4.4 Kitchen board online (optional)

The board, with its **WhatsApp** page (status, QR to link, *Disconnect WhatsApp*), normally opens
only on the kitchen computer. To use it from any phone or tablet, put it behind two locks:
Cloudflare Access first (a one-time code to your email), then the kitchen password.

1. Cloudflare dashboard, **Zero Trust** (free up to 50 people): pick a team name, choose the Free
   plan.
2. **Access > Applications > Add an application > Self-hosted**. Application domain: your store
   host (for example `order.mykitchen.com.np`) with path `kitchen`. Add a second domain line with
   path `kitchen/*`.
3. Policy: **Allow**, *Include* > *Emails*: the owner's and staff emails. Login method: *One-time
   PIN*. Save.
4. In `deploy/cloudflared/config.yml` add the kitchen rule from the example (it sits above the
   catch-all, commented out), then restart cloudflared.
5. In `.env` set `KITCHEN_PUBLIC=true` and restart the app.
6. Check from a phone on mobile data: `https://<your host>/kitchen` asks for the email code, then
   the kitchen password. Without Access in front the app answers 404, so step 5 alone exposes
   nothing.

Password only, for a quick start: set `KITCHEN_PUBLIC_REQUIRE_ACCESS=false` as well and skip steps
1 to 3. The board is then guarded by the kitchen password alone, so make it long (20+ random
characters) and add Access as soon as you can.

Ten wrong kitchen passwords from one visitor lock that visitor out for ten minutes. The WhatsApp
QR is only ever shown behind both locks: whoever scans it takes over the bot's number.

---

## 5. Production settings

Edit `.env` (it was created by setup; every variable is explained in [.env.example](../.env.example)):

```env
APP_ENV=prod
PUBLIC_BASE_URL=https://bot.mykitchen.com.np
KITCHEN_NAME=Your Kitchen Name
KITCHEN_PHONE=98XXXXXXXX
OPEN_HOURS=10:00-21:30
# APP_HOST=0.0.0.0   # only if tablets on the kitchen Wi-Fi should open the board
```

Then add the Meta values ([META_SETUP.md](META_SETUP.md)), payment keys and printer
([PAYMENTS_PRINTING_SETUP.md](PAYMENTS_PRINTING_SETUP.md)), and AI settings ([AI_SETUP.md](AI_SETUP.md)).

With `APP_ENV=prod` the app **refuses to start** if a required secret is missing, and hides eSewa/Khalti
while they are still in test mode.

Remove the demo orders before the first real customer (stop the bot first; a backup is made):

```bash
make reset-db
make doctor        # must show no FAIL
```

---

## 6. Start automatically

### macOS (launchd)

```bash
make autostart-install
```

This writes three LaunchAgents to `~/Library/LaunchAgents/` and starts them:

| Agent | Does |
|---|---|
| `np.kitchenbot.app` | the bot; restarted within 10 s if it stops |
| `np.kitchenbot.tunnel` | the named tunnel (only if `deploy/cloudflared/config.yml` exists) |
| `np.kitchenbot.backup` | `make backup` every day at 23:50 |

Templates are in [deploy/launchd/](../deploy/launchd/np.kitchenbot.app.plist). Check them:

```bash
launchctl list | grep kitchenbot          # a PID in the first column = running
tail -f data/logs/app.log                 # the bot's own log
tail -f data/logs/launchd-tunnel.err.log  # cloudflared's log
```

Restart the bot after changing `.env`: `launchctl kickstart -k gui/$(id -u)/np.kitchenbot.app`.
Remove everything: `make autostart-uninstall`.

LaunchAgents run while the kitchen user is logged in, so set up the Mac to stay on:

* **System Settings > Users & Groups > Automatically log in as**: the kitchen user (not available while
  FileVault is on; then someone must log in after each power cut).
* **System Settings > Energy** (or *Battery > Options* on a laptop): turn on *Prevent automatic sleeping
  when the display is off* and *Start up automatically after a power failure*. Terminal equivalent:
  `sudo pmset -a sleep 0 autorestart 1`. A MacBook must stay plugged in with the lid open (or use an
  external display).
* **Ollama** starts by itself at login (menu-bar llama icon). If installed with Homebrew instead, run
  `brew services start ollama` once.

### Linux (systemd)

```bash
make autostart-install     # renders deploy/out/linux/*.service and prints the sudo commands (runs them itself as root)
sudo install -m 644 deploy/out/linux/*.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now kitchen-bot.service kitchen-bot-tunnel.service
systemctl status kitchen-bot
```

Units restart the bot 5 seconds after it stops ([deploy/systemd/](../deploy/systemd/kitchen-bot.service)).
Logs: `data/logs/app.log` and `data/logs/systemd-app.log`. Ollama installs its own `ollama.service`.
Daily backup with cron (`crontab -e`):

```cron
50 23 * * * cd $HOME/chulo && .venv/bin/python -m scripts.backup >> data/logs/backup.log 2>&1
```

### Windows (Task Scheduler)

```powershell
powershell -ExecutionPolicy Bypass -File deploy\windows\install-tasks.ps1
```

It registers **KitchenBot App** and **KitchenBot Tunnel** to start at logon and restarts them 5 seconds
after they stop ([install-tasks.ps1](../deploy/windows/install-tasks.ps1)). Turn on automatic sign-in for
the kitchen user and set *Power & sleep* to **Never**. Ollama for Windows starts at logon by itself.
Remove with `-Uninstall`. Logs: `data\logs\windows-app.log`, `data\logs\windows-tunnel.log`.

---

## 7. Updating

```bash
cd ~/chulo
make backup
git pull
scripts/setup.sh --no-seed       # installs any new packages; keeps .env and the database
make doctor
launchctl kickstart -k gui/$(id -u)/np.kitchenbot.app     # macOS restart
```

* Linux restart: `sudo systemctl restart kitchen-bot`.
* Windows: `git pull`, run `scripts\setup.ps1 -NoSeed`, then `Get-Process python | Stop-Process`; the
  scheduled task starts the new version within 5 seconds.
* New settings appear in [.env.example](../.env.example) and [CHANGELOG.md](../CHANGELOG.md); copy any new
  lines you need into `.env`.
* Update during a quiet hour: the restart takes about 10 seconds, and Meta re-sends webhooks that
  failed meanwhile.

Editing the menu does **not** need a restart: change `data/menu.yaml`, check it with
`.venv/bin/python -m scripts.seed --check-menu`, then press **Reload menu** on the kitchen board.

---

## 8. Backups

```bash
make backup        # backups/<YYYYMMDD-HHMMSS>/kitchen.db + orders/*.xlsx
```

* Safe while the bot runs (SQLite online backup). The newest 30 backups are kept.
* The Mac does this daily at 23:50 by itself (section 6). `backups/` is git-ignored.
* **Copy backups off the computer** once a week (USB stick, Google Drive or iCloud folder): a stolen or
  broken computer takes its backups with it.
* Restore: stop the bot, copy `backups/<stamp>/kitchen.db` to `data/kitchen.db` (delete
  `data/kitchen.db-wal` and `-shm` first), copy the Excel files back to `data/orders/`, start the bot.
* Customer privacy: `make purge` replaces names, phones and addresses in orders older than 180 days and
  keeps the totals for accounting (`--dry-run` to preview).

---

## 9. Troubleshooting

| Problem | Check / fix |
|---|---|
| `make doctor` shows FAIL | Do what the `->` line says, then run it again. |
| Bot does not start after `APP_ENV=prod` | Read the last lines of `data/logs/launchd-app.err.log` (Mac) or `journalctl -u kitchen-bot` (Linux): it names the missing `.env` value. |
| `https://<your-domain>/healthz` does not load | Is the tunnel running (`launchctl list \| grep kitchenbot`)? Look at `data/logs/launchd-tunnel.err.log`. Is the Cloudflare site *Active*? Is the hostname in `config.yml` the same as in `route dns`? |
| `/healthz` shows a Cloudflare 502/1033 error | The tunnel runs but the bot does not: check the app agent and `data/logs/app.log`. |
| Meta "Verify and save" fails | See [META_SETUP.md troubleshooting](META_SETUP.md#11-troubleshooting). |
| Board says *Assistant: not reachable* | Ollama is not running: open the Ollama app or `brew services start ollama`. Orders still work with keywords. |
| Board says *Printer: ... not reachable* | Printer off, cable/Wi-Fi, or its IP changed: [printer guide](PAYMENTS_PRINTING_SETUP.md#7-ticket-printer). Then **Reprint** missed tickets. |
| Port 8000 already in use | Another copy is running (e.g. `make dev` in a terminal and the LaunchAgent). Stop one, or change `APP_PORT` and the tunnel `service:` port together. |
| Background service cannot read files (macOS "Operation not permitted") | The project is inside Desktop/Documents/Downloads. Move it to `~/chulo` and run `make autostart-install` again. |
| Kitchen password forgotten | It is `KITCHEN_PASSWORD` in `.env`. |
| Excel rows missing | Someone opened the live `orders-YYYY-MM.xlsx`; close it and rows are written within a minute. Use **Download Excel** instead ([USER_GUIDE.md](USER_GUIDE.md#excel-files)). |
| Computer was off for hours | Messages sent meanwhile may be answered late or not at all. Customers can message again; keep the kitchen phone number in the Page/Instagram bios. |
