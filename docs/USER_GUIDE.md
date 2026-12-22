# Kitchen staff guide

How to use the **kitchen board** during service. No computer knowledge needed.

Customers order on Messenger, Instagram or WhatsApp. The bot takes the order and payment, then the
order appears on the board and a ticket prints. Staff move the order along until it is delivered.

Customers can also open the kitchen's web address (for example `https://order.mykitchen.com`) to see
the menu, prices, order hours and delivery charge, then tap **Order on WhatsApp**. That page updates by
itself when the owner changes the menu and presses **Reload menu**; staff do not need to do anything.

Customers on WhatsApp also get a **personal order link** when they say hi or ask for the menu. It
opens a menu page on their phone where they tap + and -, then place the order. These orders arrive on
the board and print exactly like chat orders; see
[Orders from the tap-to-order page](#orders-from-the-tap-to-order-page).

---

## Opening the board

* On the kitchen computer: open <http://127.0.0.1:8000/kitchen> in the browser (bookmark it).
* On a tablet or phone on the kitchen Wi-Fi: `http://<computer's IP>:8000/kitchen` (the owner sets this up).
* Log in with user **kitchen** and the kitchen password. The owner has it; it is `KITCHEN_PASSWORD` in the
  `.env` file on the computer.
* The board refreshes itself every 10 seconds. You do not need to press reload.

The board only works inside the kitchen. It cannot be opened from the internet, which is on purpose.

---

## What you see

**Top bar**

| Item | Meaning |
|---|---|
| Orders / revenue | Today's confirmed orders and money (cancelled and unpaid orders are not counted) |
| *Printer: ok* | The ticket printer is ready. Red = there is a problem (see below) |
| *Assistant: ...* | The AI helper that reads typed messages. If it says *not reachable*, ordering still works with buttons |
| *WhatsApp 120 of 1000* | Free WhatsApp replies used this month. From 800 it shows a warning; at 1,000 the bot sends fewer messages (*lean mode*) |
| **Reload menu** | Press after the owner changes the menu file or the bot's messages |
| **Download Excel** | Pick a month, then press it: makes a copy of that month's orders for you to open (see [Excel files](#excel-files)) |

**Columns** (left to right)

| Column | Meaning | Button(s) on the card |
|---|---|---|
| Awaiting payment | Customer chose eSewa, Khalti or Fonepay and has not paid yet. **Do not cook yet.** | Fonepay: **Confirm payment** / **Payment not found** |
| New | Confirmed: paid online or Cash on Delivery. The ticket has printed. | **Start preparing** |
| Preparing | Being cooked | **Mark ready** |
| Ready | Packed, waiting for the rider or for pickup | **Send out** (rider leaves) or **Picked up** (customer collected) |
| Out for delivery | With the rider | **Delivered** |

Delivered and cancelled orders of today are in the list at the bottom.

Each card shows the big **order number** (e.g. `007`, call this out in the kitchen), the full reference
(e.g. `CK-261219-007`), the minutes since the order came in (red after 30 minutes), the items, the note,
the customer's name, phone and address, and a payment badge:

| Badge | Meaning |
|---|---|
| **PAID eSewa / PAID Khalti / PAID Fonepay** | Money received. Rider collects nothing. |
| **COD Rs 970** | Cash on Delivery: rider collects this amount. |
| **FONEPAY CLAIMED - verify** | Customer says they paid by Fonepay QR. Check it (below). |
| **UNPAID / PENDING / FAILED** | Not paid. Do not cook. Unpaid orders cancel themselves after 60 minutes (a little later if the customer is still on the eSewa/Khalti page) and the customer is told. |

The customer gets a message automatically when you press some buttons (for example *Send out*), so press
them at the right time.

**Cancel**: on cards that are not yet out for delivery. The customer is told. If the order was already
paid online, a red *CANCELLED AFTER PAYMENT - refund* alert appears so the owner refunds it.

---

## Orders from the tap-to-order page

Nothing changes for the kitchen: the order appears in the same lane, prints the same ticket and is
written to the same Excel file. The customer gets the usual receipt in WhatsApp, and *status* and
*cancel* in the chat work for it.

What customers should know (tell them if they ask):

* The link is theirs alone and works for **2 hours**. Typing **link** in the chat sends a new one.
* One link places one order. Pressing *Place order* twice, or reloading, never orders twice; the page
  shows the receipt instead.
* Their name, phone and address are filled in from their last order; they can change them.
* Prices and the total are always worked out by the bot from the menu, never taken from the page.
* If the kitchen is closed, they can look at the menu but *Place order* is greyed out.
* "This order link has expired": send *menu* in the chat for a new link.

## Orders from the website

Orders placed on the website (your tunnel address) appear in the same lanes and print the same
ticket, marked **via Web**. Look for three extras on the ticket and the card:

* **LIQUOR - CHECK ID** (black badge *Liquor: check ID* on the board): the order has liquor. The rider
  must see a photo ID showing the customer is 18 or older **before** handing over the bottles. No ID,
  or under 18: keep the bottles, deliver the food only, and tell the kitchen so the bill is corrected.
* **DELIVER AT 19:30** (yellow *Deliver at 19:30* badge): the customer chose a time later today. Start
  cooking so it leaves on time, not straight away.
* **Offer discount**: an offer was taken off. The total on the ticket is already the amount to
  collect; do not take the offer off again.

The customer follows the order on a tracking page that moves with your status buttons, so keep
pressing *Cooking*, *Out for delivery* and *Delivered* as usual. If they call to ask, the order number
is on their screen.

## Confirming a Fonepay payment

Fonepay QR payments are not checked automatically. When a card shows **FONEPAY CLAIMED - verify**:

1. Open the **Fonepay merchant app** (or the bank's merchant app) on the kitchen phone.
2. Find a payment of **exactly the order total** with the **order number** (e.g. `CK-261219-007`) in the
   remarks. If there are no remarks, match the exact amount, the time and the customer's name.
3. Found it: press **Confirm payment Rs ...** and confirm. The ticket prints and the customer is told.
4. Not there after a few minutes: press **Payment not found**. The customer is asked to pay another way.
   If the money shows up later, **Confirm payment** still works while the order is in *Awaiting payment*.

Never confirm a payment you cannot see in the app. Orders where the customer said "I have paid" are never
cancelled automatically: staff decide.

---

## Reprinting a ticket

* If printing failed, the card shows a red **Print failed** line and a **Reprint** button. Fix the
  printer (paper, power, cable), then press **Reprint**.
* To print a ticket again for any order (e.g. a second copy for the rider), press **Reprint** on the card.
* The order is never lost when printing fails: it is still on the board and in Excel.

---

## A customer wants staff

When a customer types **staff** (or *talk to staff*, *human*, *call me*), the bot tells them someone
will reply and then **stays quiet in that chat** for 30 minutes (`HANDOFF_MINUTES`). A yellow
**Wants staff since 12:05: WhatsApp: Sita (9779800000001)** bar appears at the top of the board.

1. Reply to the customer yourself:
   * **WhatsApp web bridge**: on the kitchen phone, open the chat in the normal WhatsApp app and type.
     The bot does not answer while you talk.
   * **Official WhatsApp Cloud API**: the bot's number cannot be used from the phone app. Call the
     customer on the number shown in the bar.
   * **Messenger / Instagram**: reply from the Page inbox (Meta Business Suite).
2. When you are done, press **Bot back on**. The bot answers that customer again.

If you forget, the bot comes back by itself after 30 minutes, or as soon as the customer types
**menu**. Their cart is kept.

---

## Red alerts

Alerts appear in red on the card, and in the red bar at the top for orders that are already finished
(tap it to open the order).

| Alert | What happened | What to do |
|---|---|---|
| **Print failed** | The ticket did not print | Fix the printer, press **Reprint** |
| **DOUBLE PAYMENT - refund** | The customer paid twice, or paid after the order was cancelled | Tell the owner. Refund the extra payment in the eSewa / Khalti merchant app or by bank transfer, then press **Clear alert** |
| **AMOUNT MISMATCH - check payment** | The wallet reported a different amount than the order total | Owner checks the merchant app and contacts the customer; then **Clear alert** |
| **CANCELLED AFTER PAYMENT - refund** | A paid order was cancelled | Owner refunds it; then **Clear alert** |
| **PAYMENT UNCLEAR - check provider app** | eSewa/Khalti still said "pending" after 3 hours | Look the payment up in the merchant app; if paid, sort it out with the customer; then **Clear alert** |
| **PAID ONLINE - do not collect cash** | A Cash on Delivery order was paid online later | Tell the rider not to collect cash |

Press **Clear alert** only after the problem is handled. The full owner details are in
[PAYMENTS_PRINTING_SETUP.md](PAYMENTS_PRINTING_SETUP.md#6-alerts-you-may-see-on-the-kitchen-board).

---

## Excel files

Every confirmed order is added to a monthly Excel file on the computer:

* Folder: `data/orders/` inside the bot folder (on the kitchen Mac: `~/chulo/data/orders/`).
* Live file: `orders-YYYY-MM.xlsx`, e.g. `orders-2026-12.xlsx`, with sheets **Orders** and **Items**.

**Never open the live file while the bot is running.** Excel locks it and new orders cannot be added
until it is closed. Instead press **Download Excel** on the board: it creates
`orders-YYYY-MM-export.xlsx` from the database, which you can open, sort and print freely. (If someone
opens the live file by mistake, just close it: the waiting rows are written within a minute.)

The live file gets one row when an order is confirmed and is not changed afterwards, so its *Status*
column shows the status at that moment (usually *confirmed*). **Download Excel** always shows the
current status and payment of every order.

The database is the real record; Excel is a copy for accounts. Backups of both are made every night.

---

## When something goes wrong

| Problem | What to do |
|---|---|
| Board does not open | Is the computer on and logged in? Wait one minute after a restart. Still not: tell the owner. |
| No new orders for a long time at a busy hour | Check the internet. Send *hi* to the kitchen's own Page from a personal phone: if the bot does not answer, tell the owner. |
| Printer shows a problem | Check paper, power and cable; turn the printer off and on; press **Reprint** on missed orders. You can still cook from the screen. |
| Internet is down | The bot cannot receive messages. Customers can call the kitchen phone (the number is in the Page and Instagram bios). Take phone orders by hand. |
| Power cut / computer off | Same as internet down. When the computer is back, the bot, the tunnel and the AI start by themselves within a few minutes. |
| A customer wants to change an order | The bot tells them to call. Change it by phone, cancel and let them re-order if needed. |
| A dish runs out | Tell the owner; they mark it `available: false` in the menu file and press **Reload menu**. |

---

## Daily routine

* **Opening**: open the board, check *Printer: ok*, check the Fonepay app is logged in.
* **During service**: move cards along as you work; check *Awaiting payment* for Fonepay claims.
* **Closing**: every order should be *Delivered* or *Cancelled*; tell the owner about any red alerts.
