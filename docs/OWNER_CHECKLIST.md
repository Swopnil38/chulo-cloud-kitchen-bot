# Owner checklist: everything you must do yourself

The software is ready. These are the things only **you** (the kitchen owner) can do: accounts, documents,
buying hardware and typing in your own keys. Do them **in this order**. Each line links to a guide with
the detailed steps. Tick the boxes as you go.

Some steps involve waiting (Meta business verification, wallet merchant approval, a `.com.np` domain).
**Start steps 1, 2, 9, 11, 12 and 16 early** so the waiting happens at the same time.

---

## A. Get your papers ready (day 1)

1. [ ] Scan clearly, with the **same business name** on each:
   * company registration certificate **or** PAN/VAT certificate **or** ward business registration;
   * an electricity/water/internet bill **or** bank statement with the business name and address;
   * the owner's citizenship certificate;
   * a cheque or bank letter for the **business bank account**.

   Used by Meta, eSewa, Khalti and the bank. Details: [META_SETUP.md](META_SETUP.md#0-what-you-need-before-you-start),
   [PAYMENTS_PRINTING_SETUP.md](PAYMENTS_PRINTING_SETUP.md#1-before-you-start).
2. [ ] Buy a **new SIM** (NTC or Ncell) for WhatsApp. It must **not** be used on the WhatsApp app.
   [Why](META_SETUP.md#51-choosing-the-number-read-first).

## B. The kitchen computer and printer (week 1)

3. [ ] **Computer**: your Mac is fine. For the free AI model it needs **8 GB RAM** (4 GB works with the
   small model or without AI). Keep 10 GB of disk free. A small **UPS** is recommended.
   [Requirements](DEPLOYMENT.md#1-computer-requirements), [AI model sizes](AI_SETUP.md#1-which-option-should-i-choose).
4. [ ] **Ticket printer**: buy an **80 mm thermal printer with ESC/POS and a LAN (Ethernet) port**.
   Common in Kathmandu shops: Xprinter (e.g. XP-N160II LAN), Rongta (Ethernet models), Gprinter, or
   Epson TM-T82 (LAN model, more expensive). Ask for the LAN version, not USB-only. Connect it to the
   router and give it a fixed IP. [Printer setup](PAYMENTS_PRINTING_SETUP.md#72-option-a-lan-printer-recommended).
5. [ ] Install the bot on the Mac (one command: `make setup`) and try it: `make chat`, then
   `make dev` and open the kitchen board. [Install guide](DEPLOYMENT.md#2-install-the-bot).
6. [ ] Install **Ollama** and download the model (`ollama pull qwen2.5:1.5b`). Free.
   [AI setup](AI_SETUP.md#2-install-ollama).

## C. Your real menu and answers

7. [ ] Replace the sample menu in **`data/menu.yaml`** with your real dishes and prices (keep the same
   format: at most 9 categories, 9 dishes each, names up to 24 letters). Check it with
   `.venv/bin/python -m scripts.seed --check-menu`, then press **Reload menu** on the board.
8. [ ] Edit **`data/faq.md`** with your real opening hours, delivery areas, delivery time and contact
   details. Never put prices there (they come from the menu).
   Optional: reword the bot's messages (greeting, receipt, delivery time) in **`data/messages.yaml`**,
   see [CUSTOMIZING_MESSAGES.md](CUSTOMIZING_MESSAGES.md).

## D. Internet address (domain + Cloudflare)

9. [ ] Get a domain. Free: a **`.com.np`** domain from register.com.np (Nepali business/citizen).
   Or buy any domain (about USD 10-15 per year). [Domain options](DEPLOYMENT.md#42-domain-options).
10. [ ] Create a free **Cloudflare** account, add the domain, and create the tunnel
    (`bot.yourdomain.com.np`). [Tunnel guide](DEPLOYMENT.md#43-named-tunnel-permanent-address).

## E. Payments

11. [ ] **eSewa merchant**: apply for a merchant account with online payment integration (ePay v2).
    You receive a product code and secret key. [eSewa guide](PAYMENTS_PRINTING_SETUP.md#32-going-live).
12. [ ] **Khalti merchant**: sign up at admin.khalti.com, finish KYC, copy the **live secret key**.
    [Khalti guide](PAYMENTS_PRINTING_SETUP.md#42-going-live).
13. [ ] **Fonepay QR**: ask your bank for a Fonepay merchant QR and the merchant app. Save the QR as
    `data/fonepay_qr.png`. [Fonepay guide](PAYMENTS_PRINTING_SETUP.md#5-fonepay-qr-staff-confirm).

Cash on Delivery needs nothing.

## F. Meta (Facebook, Instagram, WhatsApp)

14. [ ] Facebook Page and Instagram **professional** account for the kitchen; two-factor login on your
    personal Facebook account.
15. [ ] Publish a **privacy policy page** (free Google Sites or GitHub Pages page; what to write is in
    [META_SETUP.md](META_SETUP.md#82-prepare)).
16. [ ] Create the **Meta business portfolio** and start **business verification** with the papers from
    step 1 (takes 2 days to 2 weeks). [Guide](META_SETUP.md#1-meta-business-portfolio-and-business-verification).
17. [ ] Create the **developer app** and copy the app secret. [Guide](META_SETUP.md#2-create-the-developer-app).
18. [ ] Connect Messenger, WhatsApp (register the new SIM number) and Instagram, and copy the **tokens**.
    [Guide](META_SETUP.md#owner-checklist-follow-in-order-tick-each-box).
    If Meta blocks WhatsApp for your account, appeal in Account quality and, meanwhile, you can link a
    spare WhatsApp number by QR code instead (unofficial, the number may be banned):
    [WhatsApp web bridge](WHATSAPP_WEB_BRIDGE.md).
19. [ ] Submit **App Review** for Messenger and Instagram (needs a short screen recording; 1-7 days).
    [Guide](META_SETUP.md#8-going-live-app-review).

## G. Fill in `.env` and go live

20. [ ] Open `.env` in the bot folder (setup created it with random secrets) and fill in: kitchen name and
    phone, `PUBLIC_BASE_URL` (your tunnel address), the Meta tokens, eSewa/Khalti keys, printer settings,
    and set `APP_ENV=prod`. Every line is explained in [.env.example](../.env.example).
    [Production settings](DEPLOYMENT.md#5-production-settings).
21. [ ] Remove the demo orders: `make reset-db`. Then `make doctor` must show **no FAIL**.
22. [ ] Make everything start by itself: `make autostart-install`, set the Mac to log in automatically and
    never sleep. [Auto-start](DEPLOYMENT.md#6-start-automatically).
23. [ ] Test from your own phone: order on Messenger, Instagram and WhatsApp, and pay one real order each
    with eSewa, Khalti and Fonepay. The bot only accepts orders of at least `MIN_ORDER_NPR` (Rs 300), so
    either order a real meal or lower `MIN_ORDER_NPR` and `DELIVERY_FEE_NPR` in `.env` for the test
    (restart the bot, and put them back afterwards). Check the ticket prints, the order is in Excel and
    the money reached your merchant account.
24. [ ] Train staff with the [kitchen staff guide](USER_GUIDE.md). Put the kitchen phone number in the
    Page and Instagram bios (for when the internet is down).
25. [ ] Calendar reminders: refresh the **Instagram token every 50 days**
    ([how](META_SETUP.md#10-tokens-security-and-maintenance)); copy `backups/` to a USB stick or cloud
    drive every week ([backups](DEPLOYMENT.md#8-backups)).

---

## What it costs

| Item | Cost |
|---|---|
| Messenger and Instagram messages | **Free** |
| WhatsApp | Customer messages free; bot replies: **first 1,000 per month free**, then Meta's per-message rate. The bot counts them and saves messages. [Details](META_SETUP.md#9-costs-target-npr-0-per-month) |
| Meta business account, app, App Review | Free |
| eSewa, Khalti | No monthly fee; a **percentage per payment** (commission) set in your merchant agreement. Ask them for the current rate. |
| Fonepay QR | Static QR from your bank, usually free; ask the bank about any merchant fee or percentage. |
| Cash on Delivery | Free |
| Cloudflare account and tunnel | **Free** |
| Ollama and the AI model | **Free** (runs on your computer; open-source model `qwen2.5:1.5b`, Apache-2.0 licence) |
| Domain | `.com.np` free; other domains about USD 10-15 per year; optional for testing |
| Hosting | Free: the bot runs on the kitchen computer |
| One-time hardware | 80 mm LAN thermal printer (shop price, check locally), WhatsApp SIM (about NPR 100), optional UPS |
| Electricity and internet | What you already pay |

Expected monthly running cost: **NPR 0** plus the payment commissions, as long as WhatsApp stays under
1,000 bot replies a month (about 130 WhatsApp orders; Messenger and Instagram orders are unlimited and free).
