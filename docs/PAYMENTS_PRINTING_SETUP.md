# Payments and Printing Setup (owner checklist)

This guide covers everything the kitchen owner has to arrange **outside the code** for payments
(eSewa, Khalti, Fonepay QR, Cash on Delivery) and for printing kitchen tickets. None of these have
a monthly fee: eSewa and Khalti take a per-transaction commission set in your merchant agreement,
Fonepay uses the free static QR from your bank, and the printer is a one-time purchase.

You can run everything in **test mode first** (the defaults, with `APP_ENV=dev`). Customers can
only pay real money after you switch `ESEWA_ENV` / `KHALTI_ENV` to `live` with your own keys.

> **Safety rule:** with `APP_ENV=prod` the bot **hides** eSewa and Khalti while they are still in
> test mode. Their test wallets and passwords are published on the internet, so a test-mode
> wallet in production would let anyone "pay" for real food. Until your live keys arrive, a
> production kitchen offers only Cash on Delivery and Fonepay QR.

---

## 1. Before you start

| You need | Why |
|---|---|
| A public HTTPS address for the bot (`PUBLIC_BASE_URL`, e.g. `https://bot.mykitchen.com.np`) through the Cloudflare Tunnel (see `docs/DEPLOYMENT.md`) | eSewa and Khalti send the customer's browser back to `/pay/...` on this address |
| `APP_SECRET_KEY` set to a long random string | signs the pay links so nobody can guess other customers' links |
| Business documents: firm or company registration certificate, PAN (or VAT) certificate, citizenship certificate of the owner/director, and a bank account in the business name (a cheque or bank letter showing the account) | merchant onboarding with eSewa, Khalti and the bank (Fonepay). Have clear scans or photos ready; both wallets ask for them during KYC |
| A website address to give eSewa and Khalti (the `PUBLIC_BASE_URL` domain, or your Facebook page) | both ask for the business website during sign-up |

`make setup` already put a random `APP_SECRET_KEY` in `.env`. To make a new one yourself (never
commit `.env`):

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

The payment methods offered to customers, in this order, come from
`PAYMENT_METHODS=cod,esewa,khalti,fonepay`. A method that is not ready is hidden automatically:
Khalti without `KHALTI_SECRET_KEY`, Fonepay until the QR image file exists, and (in `APP_ENV=prod`)
eSewa/Khalti while their `*_ENV` is still `test`. The start-up log line `payments=...` shows
which methods customers will see.

---

## 2. Cash on Delivery

Nothing to set up. A COD order is confirmed immediately: it is written to Excel and a ticket is
printed. The ticket and the kitchen board show **COD Rs X** so the rider knows how much to collect.
When staff mark the order **Delivered**, the payment is recorded as collected.

---

## 3. eSewa (ePay v2, verified automatically)

### 3.1 Test mode (default)

```env
ESEWA_ENV=test
ESEWA_PRODUCT_CODE=EPAYTEST
ESEWA_SECRET_KEY=8gBm/:&EnhH.1/q(
```

These are eSewa's **public** test values from their developer documentation.

| Test login | Value |
|---|---|
| eSewa ID | `9806800001` (also `...02` to `...05`) |
| Password | `Nepal@123` |
| Token / OTP | `123456` |
| MPIN (app) | `1122` |

### 3.2 Going live

1. Apply for an eSewa **merchant account** through the merchant section of `esewa.com.np` or an
   eSewa office/agent, with the documents from section 1. Say you need **online payment
   integration, ePay v2 (form-based, HMAC signature)** for your own website, not only a QR.
2. After the agreement (it states the per-transaction commission) eSewa gives you a live
   **product code** (merchant code) and a **secret key**. Keep the secret key private: anyone
   with it can forge payment replies (the app still double-checks every payment with eSewa's
   status API).
3. Put them in `.env`:

   ```env
   ESEWA_ENV=live
   ESEWA_PRODUCT_CODE=<your product code>
   ESEWA_SECRET_KEY=<your live secret key>
   ```

4. Restart the app. In `APP_ENV=prod` the app refuses to start if `ESEWA_ENV=live` still uses the
   public test key.
5. Make one small real payment and check the order turns **PAID eSewa** on the kitchen board.

If eSewa changes their hosts, override `ESEWA_FORM_URL` / `ESEWA_STATUS_URL` without code changes.

### 3.3 How it works (for reference)

* The bot sends a short link `PUBLIC_BASE_URL/pay/esewa/start/<order>?t=<token>`. Opening it creates
  a new attempt and forwards the customer to eSewa with a signed form.
* After paying, eSewa sends the customer back to `/pay/esewa/success`. The app checks eSewa's
  signature, then **asks eSewa's status API itself** using the order total from our database.
  Only `COMPLETE` with the exact amount counts as paid.
* If the customer closes the browser before coming back, a background job re-checks open attempts
  every minute for 45 minutes, so the order is still confirmed.
* If eSewa itself still answers `PENDING` / `AMBIGUOUS` (money may be on the way), the job keeps
  checking for up to 3 hours and the order is not cancelled meanwhile. If it is still unclear then, the order shows the red alert
  **PAYMENT UNCLEAR - check provider app**: look the transaction up in the eSewa merchant portal.
* If eSewa's server cannot be reached when the customer comes back, nothing is cancelled: the
  background job decides once eSewa answers.

---

## 4. Khalti (ePayment, verified automatically)

### 4.1 Test mode

1. Create a sandbox merchant account at `https://test-admin.khalti.com` (use OTP `987654`).
2. Copy the **test secret key** from the dashboard into `.env`:

   ```env
   KHALTI_ENV=test
   KHALTI_SECRET_KEY=<test secret key>
   ```

| Test login | Value |
|---|---|
| Khalti ID | `9800000000` (also `...01` to `...05`) |
| MPIN | `1111` |
| OTP | `987654` |

### 4.2 Going live

1. Sign up as a merchant at `https://admin.khalti.com` and complete KYC with the documents from
   section 1 (Khalti verifies them before live keys work).
2. Copy the **live secret key** (merchant dashboard, keys section; never the *public* key) and set:

   ```env
   KHALTI_ENV=live
   KHALTI_SECRET_KEY=<live secret key>
   ```

3. Khalti needs at least **Rs 10** per payment (the minimum order is far above this).
4. Restart and make one small real payment; check the order turns **PAID Khalti**.

### 4.3 How it works

The pay link creates a Khalti payment session only when the customer opens it (and reuses it while
it is valid), then redirects to Khalti. When the customer comes back to `/pay/khalti/return`, the
app ignores the values in the address and asks Khalti's **lookup API**; only `Completed` with the
exact amount (in paisa) counts as paid. Khalti sessions that were never paid (`Initiated`)
expire after 45 minutes; a `Pending` payment is re-checked for up to 3 hours like eSewa.

---

## 5. Fonepay QR (staff confirm)

Fonepay has no free merchant API, so staff confirm these payments by hand.

1. Ask the bank that holds the kitchen's business account for a **Fonepay merchant QR**
   (static QR). Most Nepali commercial banks issue it with the documents from section 1; ask the
   bank about any merchant fee, and ask for access to the **Fonepay merchant app** (or the
   bank's merchant portal) so staff can see incoming QR payments with their remarks.
2. Export the QR as a PNG (a clear, square image, at least 600 x 600 px) and save it as
   `data/fonepay_qr.png` (or set `FONEPAY_QR_IMAGE` to another path). **Fonepay is not offered
   to customers until this file exists.**
3. Check it is served: open `PUBLIC_BASE_URL/pay/fonepay/qr.png` on your phone, and pay Rs 1 to
   it from a banking app to make sure the money lands in the right account.

Customer flow: the bot sends the QR image and asks the customer to write the order number
(e.g. `CK-261219-007`) in the remarks, then tap **I have paid** (or send a screenshot).
On WhatsApp this step costs 2 messages (image + buttons).

**Staff routine** (also in [USER_GUIDE.md](USER_GUIDE.md#confirming-a-fonepay-payment)):

1. A yellow **FONEPAY CLAIMED - verify** badge appears on the order in *Awaiting payment*.
2. Open the Fonepay merchant app / bank statement and find a payment of exactly that amount with
   that order number in the remarks.
   Customers sometimes forget the remarks: then match by exact amount, time and the customer's
   name.
3. Found: press **Confirm payment**. The ticket prints and the customer is told.
4. Not found after a reasonable wait: press **Payment not found**. The customer is asked to pick
   another method. If the money shows up later, **Confirm payment** still works on that order
   while it is in *Awaiting payment*.

The two buttons only work while the order is still waiting for a Fonepay payment; if the
customer switched to eSewa or Khalti meanwhile, the board says so and changes nothing.

Orders where the customer tapped *I have paid* are never cancelled automatically; staff decide.

---

## 6. Alerts you may see on the kitchen board

| Red alert | Meaning | What to do |
|---|---|---|
| `DOUBLE PAYMENT - refund` | Money arrived twice (two methods) or after the order was cancelled | Refund the extra payment in the eSewa / Khalti merchant portal or by bank transfer, then press **Clear alert** |
| `AMOUNT MISMATCH - check payment` | The provider reported a different amount than the order total | Check the merchant portal; refund or contact the customer; **Clear alert** |
| `CANCELLED AFTER PAYMENT - refund` | Staff cancelled an order that was already paid online | Refund it in the provider's merchant portal; **Clear alert** |
| `PAYMENT UNCLEAR - check provider app` | eSewa/Khalti still said "pending" 3 hours after the attempt | Look the transaction up in the merchant portal; if paid, confirm with the customer or refund; **Clear alert** |
| `PAID ONLINE - do not collect cash` | A COD order was later paid online | Tell the rider not to collect cash |

Alerts on orders that are already delivered or cancelled appear in the red bar at the top of the
board; tap one to open the order page, which has the **Clear alert** button.

Unpaid online orders are cancelled automatically after `ORDER_PAYMENT_TIMEOUT_MINUTES`
(default 60) and the customer is told once. An order whose eSewa/Khalti payment is still in
progress at that moment waits until the attempt is finished or closed (at most 45 minutes, or
3 hours when the provider says *pending*).

---

## 7. Ticket printer

### 7.1 What to buy

An **80 mm thermal receipt printer with ESC/POS** and an **Ethernet (LAN)** port is the most
reliable choice (common brands in Kathmandu electronics shops: Xprinter, Epson TM-T82, Rongta,
Gprinter). 58 mm printers also work: set `PRINTER_COLUMNS=32`.

### 7.2 Option A: LAN printer (recommended)

1. Connect the printer to the same router as the kitchen PC.
2. Print its self-test page (hold FEED while switching on) to see its IP address.
3. Give it a **fixed IP**: either in the router's DHCP reservation page, or with the vendor's
   network tool. Example: `192.168.1.50`.
4. Make sure the kitchen PC can reach it: `ping 192.168.1.50`. The board header shows
   *Printer: printer 192.168.1.50:9100 not reachable* when it cannot (each print then waits at
   most about 5 seconds before reporting **Print failed**).
5. Set:

   ```env
   PRINTER_BACKEND=escpos_network
   PRINTER_HOST=192.168.1.50
   PRINTER_PORT=9100
   PRINTER_COLUMNS=48
   ```

### 7.3 Option B: USB printer, direct ESC/POS

```env
PRINTER_BACKEND=escpos_usb
PRINTER_USB_VENDOR_ID=0x0416
PRINTER_USB_PRODUCT_ID=0x5011
```

* Install the extra: `.venv/bin/pip install -e ".[usb]"` (needs `libusb`: `brew install libusb` on
  a Mac, `sudo apt install libusb-1.0-0` on Ubuntu).
* Find the IDs: Linux `lsusb`, macOS *System Information > USB*, Windows *Device Manager >
  Details > Hardware Ids* (`VID_0416&PID_5011`).
* Linux: allow the app user to use the printer with a udev rule, e.g.
  `/etc/udev/rules.d/99-escpos.rules`:
  `SUBSYSTEM=="usb", ATTRS{idVendor}=="0416", ATTRS{idProduct}=="5011", MODE="0666"`
  then `sudo udevadm control --reload-rules` and re-plug the printer.
* Windows: install the **WinUSB** driver for the printer with Zadig. This replaces the vendor
  driver, so the printer will no longer appear as a normal Windows printer.

### 7.4 Option C: the computer's normal printer

```env
PRINTER_BACKEND=system
PRINTER_NAME=Kitchen_80mm   # optional; empty = default printer
```

* macOS / Linux: install the printer in the system settings (CUPS). The app writes the ticket to
  `data/tickets/` and runs `lp` (or `lpr`). Check the queue name with `lpstat -p`.
* Windows: the ticket is sent to the **default printer** through Windows' "print" action. This is
  **best-effort**: Windows does not report errors back, so the board cannot show "print failed".
  Use a LAN printer (Option A) if you want error reporting.

### 7.5 No printer yet

`PRINTER_BACKEND=file` (default) only writes `data/tickets/<order>-<n>.txt`.
`PRINTER_BACKEND=none` turns printing off.

### 7.6 Test it

```bash
make print-test                                          # uses PRINTER_BACKEND from .env
.venv/bin/python -m scripts.test_print --backend escpos_network   # try another backend
```

It prints a sample ticket and says `OK` or why it failed. The kitchen board header also shows the
printer status. Cheap printers cannot print Devanagari: names typed in Nepali script appear as `?`
on paper (the `.txt` copy keeps the original text).

If a print fails during service, the order card shows a red **Print failed** banner with a
**Reprint** button; the order itself is never lost.

---

## 8. Excel order log

* Every confirmed order is appended to `data/orders/orders-YYYY-MM.xlsx` (Kathmandu month),
  sheets **Orders** and **Items**. Rows are written once, at confirmation; later status changes
  (preparing, delivered, COD collected) are only in the database and in **Download Excel**.
* **Never open the live monthly file** while the bot runs. Use **Download Excel** on the kitchen
  board: it creates `orders-YYYY-MM-export.xlsx` from the database for you to open.
* If someone opens the live file anyway, new rows wait and are written automatically within a
  minute after the file is closed.
* Text typed by customers that starts with `=`, `+`, `-` or `@` is stored with a leading `'` so
  spreadsheet programs never run it as a formula.

---

## 9. Kitchen screen access

* Open `http://<kitchen-pc-ip>:8000/kitchen` on the kitchen PC or a tablet on the same Wi-Fi
  (set `APP_HOST=0.0.0.0` to allow tablets). It is never reachable through the tunnel.
* Log in with `KITCHEN_USERNAME` / `KITCHEN_PASSWORD`. `make setup` puts a random password in `.env`;
  change it there if you like. With `APP_ENV=prod` the bot refuses to start without one (in `dev`
  an empty password gets a random one per run, shown only in the terminal).

---

## 10. Go-live checklist

- [ ] `APP_ENV=prod`, `APP_SECRET_KEY` set, `PUBLIC_BASE_URL` is the HTTPS tunnel address
- [ ] Business documents scanned (registration, PAN/VAT, owner citizenship, bank account)
- [ ] eSewa live product code + secret key, `ESEWA_ENV=live`, one real test payment
- [ ] Khalti live secret key, `KHALTI_ENV=live`, one real test payment
- [ ] `data/fonepay_qr.png` in place, opens at `/pay/fonepay/qr.png`, a Rs 1 test payment
      reached the kitchen account, staff can open the Fonepay merchant app
- [ ] Start-up log `payments=...` lists exactly the methods you want customers to see
- [ ] Printer configured, `make print-test` prints
- [ ] Staff know the Fonepay routine and what the red alerts mean
- [ ] `KITCHEN_PASSWORD` set and shared only with staff
