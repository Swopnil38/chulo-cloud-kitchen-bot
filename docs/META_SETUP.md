# Meta setup guide (Messenger, Instagram, WhatsApp)

This is the owner's checklist for connecting Chulo to **Facebook Messenger**, **Instagram DM**
and **WhatsApp** through Meta's free official APIs. It is written for a kitchen in Nepal and assumes no
programming experience. Plan for **2–3 evenings** of clicking, plus **a few days to 2 weeks** of waiting
for Meta's business verification and App Review.

> Meta renames buttons often. If a menu item is not exactly where this guide says, look for the closest
> name, or use the search box at the top of the App Dashboard. Screens checked against Meta's developer
> documentation in December 2026 (Graph API **v26.0**).

---

## Owner checklist (follow in order, tick each box)

Each step points to the section below that explains it. You can do steps 1–6 in one evening; steps 7 and
14 involve waiting for Meta.

**Prepare first (nothing in Meta yet)**

1. [ ] Owner's personal Facebook account with two-factor authentication on (§0).
2. [ ] Business documents for Nepal, scanned clearly, with the **same legal name** on each (§0):
   * one registration proof: company registration certificate (Office of the Company Registrar),
     **or** PAN/VAT registration certificate (Inland Revenue Department), **or** ward/municipality
     business (firm) registration certificate;
   * one address proof: electricity (NEA) / water / internet bill or bank statement showing the business
     name and address.
3. [ ] A business email address and phone number you can receive a code on.
4. [ ] A **new phone number for WhatsApp** (NTC or Ncell SIM, or a landline) that is **not** registered
   on the WhatsApp or WhatsApp Business app (§5.1).
5. [ ] A public **privacy policy** web page (free GitHub Pages / Google Sites page is fine; content in
   §8.2). The same URL is used for Terms and for data-deletion instructions.
6. [ ] The bot running behind its public HTTPS address (`docs/DEPLOYMENT.md`), and the `.env` note from §0.

**Set up Meta**

7. [ ] Create the business portfolio, add the Page and Instagram account, **start business verification**
   (§1). Waiting time: 2 days to 2 weeks – continue meanwhile.
8. [ ] Create the developer app (type *Business*), copy the app secret, fill in privacy policy URL, icon,
   category (§2).
9. [ ] Invent the verify token, put the secrets in `.env`, enable the channels, restart the bot (§3).
10. [ ] Messenger: connect the Page, generate the Page token, verify the webhook, subscribe `messages` and
    `messaging_postbacks`, test with `hi` (§4).
11. [ ] WhatsApp: test with Meta's test number first (§5.2), then add display name (§5.3), register the
    real number (§5.4), create the system user and permanent token (§5.5), configure the webhook (§5.6).
12. [ ] Instagram: allow access to messages in the Instagram app, generate the token, copy the Instagram app
    secret, verify the webhook, add a tester and test (§6).
13. [ ] Run the end-to-end checks in §7.

**Go live**

14. [ ] App Review for Messenger and Instagram advanced access, with the screencast (§8). WhatsApp needs no
    App Review for your own number.
15. [ ] Switch the app to **Live** (§8.3 step 6).
16. [ ] Calendar reminders: refresh the Instagram token every ~50 days; check the WhatsApp count on the
    kitchen screen each month (§9, §10).

**What it costs** (details in §9)

| Item | Cost |
|---|---|
| Meta business portfolio, verification, developer app, App Review | Free |
| Messenger and Instagram messages (both directions) | Free |
| WhatsApp messages customers send you | Free |
| WhatsApp bot replies inside the 24 h window | First **1,000 per month per business number free** (since 1 Oct 2026), then Meta's per-message rate for Nepal |
| WhatsApp template / marketing messages | Not used by this bot |
| Phone SIM for WhatsApp | One-time SIM cost (about NPR 100) plus keeping it recharged so it stays active |

---

## 0. What you need before you start

| Item | Notes |
|---|---|
| A personal Facebook account | The owner's own account. Turn on two-factor authentication (Settings → Accounts Centre → Password and security). |
| Business documents | One of: company registration certificate (Office of the Company Registrar), PAN/VAT certificate, or ward/municipality business registration; plus a utility bill or bank statement showing the business name and address. Names must match exactly what you type into Meta. |
| A Facebook **Page** for the kitchen | Create at facebook.com/pages/create if you do not have one. |
| An **Instagram professional account** | Business (recommended) or Creator. Instagram app → Settings → Account type and tools → Switch to professional account. |
| A **phone number for WhatsApp** | See §5.1 – read it before you buy anything. |
| A public HTTPS address for the bot | From the Cloudflare Tunnel set up in `docs/DEPLOYMENT.md`, e.g. `https://bot.mykitchen.com.np`. Meta will not send webhooks to `http://` or `localhost`. |
| A **privacy policy** web page | Required for App Review. A free GitHub Pages or Google Sites page is fine (template in §8.2). |
| An international-use card (optional) | Only needed if you will ever exceed WhatsApp's 1,000 free messages per month (§9). Nepali "dollar cards" from most banks work. |

Throughout this guide you will collect values for the `.env` file. Keep a private note (not in Git!)
with these headings:

```
META_VERIFY_TOKEN=          (you invent it, §3)
META_APP_SECRET=            (§2 step 3)
MESSENGER_PAGE_ACCESS_TOKEN=(§4)
INSTAGRAM_ACCESS_TOKEN=     (§6)
INSTAGRAM_APP_SECRET=       (§6)
WHATSAPP_ACCESS_TOKEN=      (§5.5)
WHATSAPP_PHONE_NUMBER_ID=   (§5.4)
```

---

## 1. Meta Business portfolio and business verification

1. Go to **business.facebook.com** and log in with the owner's Facebook account.
2. Create a **business portfolio** (older name: *Business Manager*). Use the legal business name exactly as on
   your registration certificate, the business email, and the Kathmandu address.
3. **Business settings → Accounts → Pages → Add → Add a Page**: add the kitchen's Facebook Page.
4. **Business settings → Accounts → Instagram accounts → Add**: connect the Instagram professional account.
   Also link Instagram to the Page (Page → Settings → Linked accounts → Instagram), which Instagram
   messaging needs in the `facebook_login` mode and which makes Meta Business Suite show both inboxes.
5. **Business settings → Business info → Business verification → Start verification.**
   * Country: Nepal. Enter the legal name, address, phone and website (your privacy-policy page is fine if
     you have no website).
   * Upload the documents from §0. Choose verification by **phone call / SMS** or **email on your domain**.
   * Meta usually answers in **2 days to 2 weeks**. You can continue with every step below while you wait,
     but App Review (§8) and some WhatsApp limits need a verified business.

Common rejection reasons: name on documents differs from the name typed (even "Pvt. Ltd." vs "Private
Limited"), blurry scans, or an address with no business name on the utility bill.

---

## 2. Create the developer app

1. Go to **developers.facebook.com**, click **Get started** and register as a developer with the same
   Facebook account (verify by phone).
2. **My Apps → Create app.**
   * App name: e.g. `Himalayan Kitchen Bot` (must not contain "Facebook", "Insta", "WhatsApp" or "Meta").
   * Contact email: the business email.
   * Use cases: pick **Other** → app type **Business** (this lets you add all three products in one app).
     If your screen only shows use cases, add **"Engage with customers on Messenger from Meta"**,
     **"Manage messaging & content on Instagram"** and **"Connect with customers through WhatsApp"**.
   * Business portfolio: select the portfolio from §1.
3. **App settings → Basic**:
   * **App secret** → *Show* → copy to `META_APP_SECRET`. Treat it like a bank password.
   * Privacy Policy URL, Terms of Service URL (can be the same page), User data deletion instructions URL
     (same page, §8.2), App icon (1024×1024), Category: *Business and pages* or *Food and drink*.
   * Save.
4. Add the products from the dashboard (**Add product** or the use-case screen): **Messenger**,
   **Instagram** (choose *API setup with Instagram login*), **WhatsApp**, and **Webhooks**.

> Keep the app in **Development** mode until §8 is done. In Development mode only people who have a role on
> the app (Admin / Developer / Tester) can talk to the bot on Messenger and Instagram – perfect for testing.

---

## 3. Webhooks (same for all three channels)

The bot exposes one webhook URL per channel:

| Channel | Callback URL | Fields to subscribe |
|---|---|---|
| Messenger | `https://<your-host>/webhooks/messenger` | `messages`, `messaging_postbacks` |
| Instagram | `https://<your-host>/webhooks/instagram` | `messages`, `messaging_postbacks` |
| WhatsApp | `https://<your-host>/webhooks/whatsapp` | `messages` |

1. Invent a **verify token**: any long random text, e.g. run
   `python3 -c "import secrets; print(secrets.token_urlsafe(24))"` (`make setup` already
   put a random one in `.env`; you can keep it). Put it in `.env` as `META_VERIFY_TOKEN`.
2. Put `META_APP_SECRET` in `.env`, enable the channel (`MESSENGER_ENABLED=true` etc.) and **restart the bot**
   so it is running and reachable through the tunnel *before* you click *Verify* in Meta.
   A disabled channel answers 404 and Meta's verification will fail.
3. In each product's webhook screen enter the callback URL and the verify token and click
   **Verify and save**. Meta calls `GET /webhooks/<channel>?hub.mode=subscribe&hub.verify_token=…`; the bot
   answers only when the token matches.
4. Subscribe the fields in the table. Do **not** subscribe `message_deliveries`, `message_reads` or
   `messaging_reactions`: the bot ignores them and they only add traffic.

Every webhook POST is signed by Meta with `X-Hub-Signature-256`; the bot rejects (403) anything whose
signature does not match the app secret, so a stranger who finds the URL cannot fake orders.

---

## 4. Messenger

1. App Dashboard → **Messenger → Messenger API settings** (or *Use cases → Messenger → Customize*).
2. **Access tokens → Connect / Add Page** → choose the kitchen Page → allow the permissions
   `pages_messaging`, `pages_manage_metadata`, `pages_show_list`, `pages_read_engagement`.
3. **Generate token** for the Page. For a token that does not expire, use the **system user** from §5.5:
   *Business settings → Users → System users → (your system user) → Assign assets → Pages → your Page
   (full control)*, then **Generate new token** for this app with the four permissions above and expiry
   **Never**. When a system user generates a token for a Page it is a Page access token.
   Put it in `MESSENGER_PAGE_ACCESS_TOKEN`.
4. **Webhooks** in the same screen: callback URL + verify token (§3), then **Add subscriptions** for the
   Page: `messages`, `messaging_postbacks`.
5. Test: from the Facebook account that owns the app, open the Page in Messenger and send `hi`. The bot
   replies with the greeting and buttons.
6. Optional but useful: Page → *Professional dashboard → Messaging → Welcome message / FAQ*: leave
   Meta's automatic replies **off** so they do not answer before the bot.

---

## 5. WhatsApp (Cloud API)

### 5.1 Choosing the number (read first)

* The number must receive an **SMS or voice call** for verification. A new NTC or Ncell SIM is the
  simplest choice; a landline works with the voice-call option.
* A number that is **already active on the WhatsApp app or the WhatsApp Business app cannot be used
  directly**. Either:
  * use a **new number** (recommended: customers keep the old number for calls), or
  * **migrate** the existing number: back up the chats, then in the app go to *Settings → Account →
    Delete my account*. Wait about 3 minutes and register it in WhatsApp Manager (below). All chat
    history on that phone is lost and the number then works **only** through the API (the bot and the
    kitchen screen), not in the phone app. Meta also has a "coexistence" option that keeps a number on
    the WhatsApp Business app and the API at the same time; it is set up through Embedded Signup, which
    this guide does not cover, so use a new number.
* Once registered with the Cloud API the number cannot be used in the WhatsApp app until you deregister it.

### 5.2 Try it with Meta's test number (free, 10 minutes)

1. App Dashboard → **WhatsApp → API Setup** (or *Getting started*).
2. Meta creates a **test WhatsApp Business Account** with a **test phone number**.
3. **To** → *Manage phone number list* → add up to 5 personal numbers (with `+977`) and confirm each by code.
4. Copy the **temporary access token** (valid 24 hours) and the test **Phone number ID** into `.env`
   (`WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`), set `WHATSAPP_ENABLED=true`, restart the bot.
5. Configure the webhook (§5.6), then message the test number from one of the added phones.

### 5.3 Display name and profile

In **WhatsApp Manager** (business.facebook.com → WhatsApp accounts → *WhatsApp Manager*) →
*Phone numbers → Add phone number*: enter the **display name** (the kitchen's real brand name; Meta
reviews it against your Page/website), category *Restaurant*, and description. Display names are
approved in about 1–2 days.

### 5.4 Register the real number

1. *WhatsApp Manager → Phone numbers → Add phone number* → `+977 98XXXXXXXX` → verify by SMS/voice code.
2. Set the **two-step verification PIN** when asked (store it safely; needed to re-register).
3. Open the number's settings and copy the **Phone number ID** (a long number, *not* the phone number
   itself) into `WHATSAPP_PHONE_NUMBER_ID`.
4. In the App Dashboard → *WhatsApp → API Setup*, pick the real number in the **From** list to confirm the
   app can use it.

### 5.5 Permanent token (system user)

The 24-hour test token is not suitable for the kitchen. Create a permanent one:

1. **Business settings → Users → System users → Add.** Name `chulo`, role **Admin**.
2. **Assign assets**:
   * *Apps* → your app → **Full control**.
   * *WhatsApp accounts* → your WhatsApp Business Account → **Full control**.
   * *Pages* → your Page → **Full control** (lets the same system user create the Messenger token, §4).
3. **Generate new token** → choose the app → **Token expiration: Never** → permissions:
   * `whatsapp_business_messaging` (send/receive messages)
   * `whatsapp_business_management` (phone number and webhook settings)
   * plus, for Messenger, `pages_messaging`, `pages_manage_metadata`, `pages_show_list`,
     `pages_read_engagement` if you generate the Page token from here too.
4. Copy the token **now** (Meta shows it once) into `WHATSAPP_ACCESS_TOKEN`.

### 5.6 WhatsApp webhook

1. App Dashboard → **WhatsApp → Configuration → Webhook → Edit**: callback
   `https://<your-host>/webhooks/whatsapp`, verify token from §3 → **Verify and save**.
2. **Webhook fields → Manage** → subscribe **`messages`** (this also delivers message status updates,
   which the bot ignores).
3. Make sure your WhatsApp Business Account is subscribed to the app: when you configure the webhook from
   the dashboard this is done for you. If messages still do not arrive, run once (replace the IDs/token):
   ```bash
   curl -X POST "https://graph.facebook.com/v26.0/<WABA_ID>/subscribed_apps" \
        -H "Authorization: Bearer <WHATSAPP_ACCESS_TOKEN>"
   ```

### 5.7 WhatsApp rules the bot already follows

* The bot only **replies** inside the **24-hour customer service window** (it never starts conversations
  and never sends paid template messages).
* **Read receipts** (blue ticks) are sent when `WHATSAPP_MARK_READ=true`; they are free and not counted.
* Every reply is counted in the monthly budget (§9). The kitchen screen warns at 800 and the bot switches
  to *lean mode* at 1,000 (drops optional status updates; still answers every customer).
* WhatsApp has no App Review for a business using **its own** number through its own app: standard
  access is enough. You only need business verification for higher limits and the green badge is optional.

---

## 6. Instagram (API with Instagram Login, recommended)

`INSTAGRAM_API_MODE=instagram_login` (default) talks to `graph.instagram.com` and does not need the Page.

1. In the Instagram app on the kitchen's phone: **Settings → Messages and story replies → Message
   controls → Connected tools → Allow access to messages = ON.** Without this, no DMs reach the bot.
2. App Dashboard → **Instagram → API setup with Instagram login**.
3. **Generate access tokens → Add account** → log in to the kitchen's Instagram professional account →
   allow `instagram_business_basic` and `instagram_business_manage_messages`.
4. Copy the generated token into `INSTAGRAM_ACCESS_TOKEN`. It is a **long-lived token valid 60 days**:
   put a reminder in your calendar to refresh it every ~50 days (§10).
5. On the same screen, copy the **Instagram app secret** into `INSTAGRAM_APP_SECRET`. (It is different from
   the main app secret; the bot uses it to check Instagram webhook signatures. If empty, the bot falls back
   to `META_APP_SECRET`.)
6. **Configure webhooks**: callback `https://<your-host>/webhooks/instagram`, verify token (§3) → verify;
   subscribe **`messages`** and **`messaging_postbacks`**. Turn on the toggle that subscribes the
   Instagram account (*Webhook subscription* → **On**).
7. Test from a personal Instagram account that has a **Tester** role on the app (App roles → Roles →
   Add Instagram tester, then accept the invite in that account's *Settings → Website permissions → Apps
   and websites*).

**Alternative `facebook_login` mode** (only if your Instagram account is managed through the Page): set
`INSTAGRAM_API_MODE=facebook_login`, use a Page token (same as Messenger) in `INSTAGRAM_ACCESS_TOKEN`,
leave `INSTAGRAM_APP_SECRET` empty, and request `instagram_basic`, `instagram_manage_messages`,
`pages_manage_metadata`, `pages_show_list` instead.

Instagram limits the bot respects: messages ≤ 1,000 bytes (Nepali Devanagari uses 3 bytes per letter),
quick-reply buttons ≤ 13, payment links are sent as plain clickable links.

---

## 7. Fill in `.env` and test end to end

```dotenv
PUBLIC_BASE_URL=https://bot.mykitchen.com.np
META_GRAPH_VERSION=v26.0
META_VERIFY_TOKEN=<from §3>
META_APP_SECRET=<from §2 step 3>

MESSENGER_ENABLED=true
MESSENGER_PAGE_ACCESS_TOKEN=<from §4>

INSTAGRAM_ENABLED=true
INSTAGRAM_API_MODE=instagram_login
INSTAGRAM_ACCESS_TOKEN=<from §6>
INSTAGRAM_APP_SECRET=<from §6>

WHATSAPP_ENABLED=true
WHATSAPP_ACCESS_TOKEN=<from §5.5>
WHATSAPP_PHONE_NUMBER_ID=<from §5.4>
WHATSAPP_MARK_READ=true
```

Checks, in order:

1. **Without Meta**: `.venv/bin/python -m scripts.chat_cli --channel whatsapp` – walk through a full order.
2. **HTTP path without Meta**: start the bot, then
   `.venv/bin/python -m scripts.simulate_webhook --channel whatsapp --text "2 chicken momo"`. It signs the request
   with your `META_APP_SECRET`; expect `200 EVENT_RECEIVED`. (The reply send fails without real tokens;
   that is expected.) Use `--print` to see the signed request without sending it.
3. **Handshake through the tunnel**: open
   `https://<your-host>/webhooks/whatsapp?hub.mode=subscribe&hub.verify_token=<token>&hub.challenge=42`
   in a browser – it must show `42`.
4. **Real chat**: message the Page, the Instagram account and the WhatsApp number from a tester account.

---

## 8. Going live (App Review)

### 8.1 What needs review

| Channel | Permission | Access level needed to talk to **all** customers |
|---|---|---|
| Messenger | `pages_messaging` (+ `pages_manage_metadata`, `pages_show_list`) | **Advanced Access** via App Review |
| Instagram | `instagram_business_manage_messages` (+ `instagram_business_basic`) | **Advanced Access** via App Review |
| WhatsApp | `whatsapp_business_messaging`, `whatsapp_business_management` | Standard access is enough for your own number |

Until Advanced Access is approved, Messenger and Instagram only reply to people with a role on the app.

### 8.2 Prepare

* **Business verification** finished (§1).
* **Privacy policy** page that says: what you collect (name, phone, address, order details, chat
  messages), why (to deliver orders), how long you keep it, that you do not sell it, and how a customer
  can ask for deletion (e.g. "message *staff* or call 98XXXXXXXX and we delete your data within 7 days").
  The same page can serve as the **data deletion instructions URL**. A ready-made one is in
  [`PRIVACY.md`](../PRIVACY.md). Once the tunnel runs, the bot shows it on your own domain at
  `https://<your-domain>/privacy`: use that as the privacy policy URL.
* App icon, category and contact email filled in (§2 step 3).

### 8.3 Submit

1. App Dashboard → **App Review → Permissions and features** → *Request advanced access* for the
   permissions in the table.
2. For each permission explain the use in plain words, for example:
   *"Customers message our cloud kitchen's Page to order food. The app replies with the menu, takes the
   order, and sends order status updates (preparing, out for delivery) only in reply to the customer
   within 24 hours. No marketing messages are sent."*
3. Upload a **screencast** (1–3 minutes, screen recording on a phone is fine): a tester account sends
   `hi`, taps through the menu, places a Cash on Delivery order, and the reply arrives; show the kitchen
   screen receiving the order.
4. Give reviewers test instructions: "Send *hi* to our Page/Instagram account; the bot replies within a
   few seconds; type *menu*, choose any item, tap *Checkout*."
5. Submit. Reviews usually take **1–7 days**. If rejected, read the note, fix exactly that point and
   resubmit.
6. After approval switch the app to **Live** (toggle at the top of the App Dashboard / *Publish*).

---

## 9. Costs (target: NPR 0 per month)

| What | Cost |
|---|---|
| Meta developer app, App Review, business verification | Free |
| Messenger Send API | Free |
| Instagram Messaging API | Free |
| WhatsApp: customer messages to you (inbound) | Free |
| WhatsApp: bot replies inside the 24 h window ("service messages") | **From 1 Oct 2026: first 1,000 per month per business number free**, then charged per message at Meta's rate for Nepal |
| WhatsApp template messages | Not used by this bot (utility templates inside the window are also charged from 1 Oct 2026) |

Source for the October 2026 change: Twilio, *Notice: Changes to WhatsApp's Pricing October 2026*,
https://support.twilio.com/hc/en-us/articles/53100462475931-Notice-Changes-to-WhatsApp-s-Pricing-October-2026
(re-check Meta's own pricing page and the rate card for Nepal before launch, prices change).

How the bot stays inside the free 1,000:

* one reply per customer message, menus as one interactive list instead of several texts;
* a typical button-driven WhatsApp order costs about 6–8 replies; Fonepay QR adds 1 (image + buttons);
* typed orders ("2 chicken momo ra 1 coke, cash") take about 4;
* status updates on WhatsApp default to *out for delivery* only (`NOTIFY_STATUSES_WHATSAPP`);
* the kitchen screen shows the month's count; at 1,000 the bot goes lean. With `WHATSAPP_HARD_STOP=true`
  it stops sending on WhatsApp entirely after the free quota (customers then get no reply – only use this if
  you have no payment method).
* Put "Order on Messenger or Instagram" in your bios: those channels are always free.
* Conversations that a customer starts from a **free entry point** – the *WhatsApp* button on your
  Facebook Page, or a Click-to-WhatsApp ad – open a free 72-hour window that the October 2026 change
  leaves free (same Twilio notice). Add the WhatsApp button to the Page (Page → *Edit action button*).

If you expect more than ~130 WhatsApp orders a month, add a payment method in **WhatsApp Manager →
Billing / Payment settings** (international card) so Meta does not pause the number once the free tier is
used.

---

## 10. Tokens, security and maintenance

* Never paste tokens or secrets into chats, screenshots or Git. `.env` is in `.gitignore`.
* System-user tokens (WhatsApp, Messenger) do not expire but are **revoked** if the system user is removed,
  the asset is unassigned, or the app secret is reset. If replies suddenly fail with error code **190**,
  generate a new token (§5.5) and restart.
* **Instagram token (Instagram Login) expires after 60 days.** Refresh it before then (any time after it is
  24 hours old):
  ```bash
  curl "https://graph.instagram.com/refresh_access_token?grant_type=ig_refresh_token&access_token=<CURRENT_TOKEN>"
  ```
  Put the new `access_token` from the answer into `.env` and restart the bot.
* If a token or the app secret leaks: App Dashboard → App settings → Basic → **Reset app secret**, generate
  new tokens, update `.env`, restart.
* Graph API versions are supported for about two years. When Meta announces the end of `v26.0`, change
  `META_GRAPH_VERSION` in `.env` (e.g. `v27.0`) and run the test chat again – no code change needed.

---

## 11. Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| *Verify and save* fails | Bot not running, tunnel down, channel not enabled in `.env`, or verify token differs. Test the URL in §7 step 3. |
| Webhook verified but no messages arrive | Fields not subscribed (§3); Instagram *Allow access to messages* off (§6 step 1); WABA not subscribed (§5.6 step 3); app in Development mode and the sender has no app role. |
| Bot logs `bad or missing signature` | `META_APP_SECRET` (or `INSTAGRAM_APP_SECRET`) wrong. Copy it again from App settings → Basic / Instagram API setup. |
| WhatsApp error **131047** | Customer's last message is older than 24 h. The bot never sends outside the window; nothing to fix. |
| WhatsApp error **131030** | Test number: recipient is not in the allowed list (§5.2). |
| Error **190** | Token expired or revoked (§10). |
| Error **10** or **200** | Permission missing or not approved (§8). |
| Messenger error **551** / Instagram "user unavailable" | Customer blocked the Page or deleted the chat. |
| Bot replies twice | Another tool (Meta's automatic replies, another app) is also answering. Turn it off. |

The bot logs every failed send with Meta's error code in `data/logs/app.log` and in the `outbound_log`
table, which the kitchen screen uses for the monthly WhatsApp count.
