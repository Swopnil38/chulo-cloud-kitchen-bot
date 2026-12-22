# Web store

Your tunnel address (for example `https://order.mykitchen.com`) opens an ordering website that works
like a delivery app on the phone: an orange top card with the greeting and search, two big tiles
(**Food** and **Liquor**), round category bubbles (each opens like a restaurant page with a banner
and sticky tabs), your **Offers**, a *Trending* list, *All / Under Rs 500 / Veg / Offers* filters and
dish rows with a heart and a round **+** that turns into - 1 +, a
cart, checkout, order tracking, an *Orders* list and a *Profile* page with an optional phone login,
with a tab bar at the bottom. On a laptop the cart stays open on
the right. Customers can add it to their home screen like an app.

Web orders land on the same kitchen board, ticket printer and Excel file as chat orders, marked
**Web**. WhatsApp ordering keeps working next to it.

<img src="images/store-home-mobile.png" width="300" alt="Store home on a phone: an orange top card with Craving something? and the search box, a white Food tile with a Hot deals badge, a dark Liquor tile with an 18+ badge, and the start of the offer cards">
<img src="images/store-cart-mobile.png" width="300" alt="Cart on a phone: veg momo and beer in white cards with - and + buttons, the items total, offer discounts in green and the total">
<img src="images/store-login-mobile.png" width="300" alt="Login on a phone in test mode for an allowed test number: Enter the code, a dark note saying the login code is 123456 and no SMS is sent, a code box and a Log in button">

## How an order goes

1. The customer browses or searches (results narrow as they type, with **All / Under Rs 500 /
   Offers** filters), taps a dish for its details, and taps **Add**. The cart is kept in their
   phone's browser (nothing is sent until checkout), so it survives closing the page.
2. **Cart** shows every line priced by the server, each offer discount on its own green line, the
   delivery charge, how much more for free delivery, the minimum order and, if the cart has liquor,
   the 18+ note.
3. **Checkout** asks for name, mobile number (Nepali mobiles only, `98XXXXXXXX`), address, an optional
   landmark and note for the kitchen, **when** (*As soon as possible* or a time *Later today*) and the
   payment method. Logged-in customers get their name, number and saved addresses filled in (one tap
   to switch address); guests' details are remembered on the phone.
4. **Place order** creates the order on the kitchen computer:
   * **Cash on delivery**: confirmed at once, the ticket prints and the order appears under *New*.
   * **eSewa / Khalti**: the order page shows a **Pay** button (the same `/pay` links as the chat);
     the order goes to the kitchen when the payment is verified.
   * **Fonepay QR**: the order page shows your QR; the customer taps **I have paid** and staff confirm
     on the board as usual.
5. The customer lands on the **order page** (`/track/...`) with a timeline: Placed, Confirmed, Cooking,
   On the way, Delivered. It refreshes by itself every 20 seconds.
6. If WhatsApp is linked (`WHATSAPP_NOTIFY_WEB_ORDERS=true`, the default), the customer also gets the
   order number and the tracking link on WhatsApp, at the number they typed, plus updates for the
   statuses in `NOTIFY_STATUSES_WEB` (default: cooking and on the way). If WhatsApp is not linked
   nothing breaks: the order page is always up to date. With the QR-linked number, only customers who
   have messaged the kitchen on WhatsApp in the last 90 days get these notices, so the bot never writes
   first to a stranger's number (that gets linked numbers banned). With the official Cloud API, Meta only lets
   you write to people who messaged you in the last 24 hours, so first-time web customers get no
   WhatsApp message.

The **Orders** tab lists orders placed on that phone, or, for a logged-in customer, every order placed
with their number (website and WhatsApp) with its live status. Anyone can find an order with its
number and the mobile number used. **Profile** has the login, the name and up to 5 saved addresses
(or, for guests, details kept on the phone and a **Clear my data** button).

### Delivery times

*Later today* lists times every `DELIVERY_SLOT_MINUTES` (default 30), starting
`DELIVERY_LEAD_MINUTES` (default 45) from now, up to closing time (`OPEN_HOURS`). Orders are only
taken while you are open. A scheduled order prints **DELIVER AT 19:30** at the top of the ticket and
shows a yellow **Deliver at 19:30** badge on the board; cook it for that time. A cart with liquor cannot
be scheduled outside `LIQUOR_HOURS`. Set `DELIVERY_SLOT_MINUTES=0` to offer *As soon as possible* only.

## Editing products and photos

Products come from `data/menu.yaml`, the same file the chat bot uses. Press **Reload menu** on the
kitchen board after editing. New optional fields:

```yaml
  - id: beer
    title: Beer
    section: liquor          # food (default) or liquor, for the whole category
    items:
      - {code: BEER-GORKHA-650, name: Gorkha Beer, price: 450, size: "650 ml", abv: 5.0,
         popular: true, tags: [lager, nepali], image: beer/gorkha-650.webp}
```

| Field | Meaning |
|---|---|
| `section` | On a category: `food` or `liquor`. Liquor follows the rules below, on the website and in the chat. |
| `image` | A photo in `app/static/menu/`, written as the path inside that folder (lower case, `.webp`, `.jpg` or `.png`). Without one the store draws a simple picture for the category. |
| `size` | Shown under the name, e.g. `650 ml`, `10 pcs`, `Full plate` (16 characters at most). |
| `abv` | Alcohol in percent, shown next to the size for liquor. |
| `tags` | Up to 5 words, shown on the product and used by search (`spicy`, `soup`, `nepali`). |
| `popular` | `true` puts a food item in the *Popular* row on the home page. |

**Photos**: square pictures look best (at least 600 x 600 pixels). Keep each under 150 KB: save as
WebP or a compressed JPEG. Put them in `app/static/menu/` (sub-folders are fine), set `image:` and
reload the menu. Photos are public on the website, so use your own pictures, not ones from other
shops.

The chat bot's limits still apply (at most 9 categories and 9 available items per category, names up
to 24 characters), so a WhatsApp customer can see everything too.

## Offers

Offers live in `data/offers.yaml`. They show as cards in the *Offers* row on the home page, put a
yellow badge (*10% off*, *Buy 2 get 1*) on the dishes they cover, and the server takes them off in the
cart, at checkout and on the order. Press **Reload menu** on the kitchen board after editing.

```yaml
offers:
  - id: momo-monday                 # a-z, 0-9, - or _, unique
    title: Every plate of momo      # up to 40 characters
    description: Steam, fried, jhol or C-momo. Taken off in the cart automatically.
    type: percent_off               # N % off every item of one menu category
    category: momo                  # a category id from menu.yaml
    percent: 10
  - id: veg-momo-3for2
    title: Veg Steam Momo
    type: buy_x_get_y               # buy X of one item, get Y more of it free
    item: MOMO-VEG-STEAM            # an item code from menu.yaml
    buy: 2
    get: 1
  - id: free-delivery-1200
    title: On orders over Rs 1,200
    type: free_delivery_over        # no delivery charge from this amount (after discounts)
    amount: 1200
    starts: 2026-12-24              # optional first day
    ends: 2026-12-31                # optional last day
    active: true                    # false pauses the offer
```

Rules: a cart line gets at most one item offer (the one that saves the customer most); free delivery
is measured on the items after discounts; the minimum order is measured before discounts. The
ticket shows an **Offer discount** line, the board's order page names the offers, and the Excel
file has **Discount** and **Offer** columns, so the totals always add up: items - discount + delivery
= total. The file ships with **sample offers**: change or delete them before going live (the doctor
warns while the `SAMPLE OFFERS` line is there). A mistake in the file never stops the shop: that
offer is skipped and the doctor says why. `OFFERS_FILE=` (empty) switches offers off.

Only promise offers you will honour. Offers on liquor are allowed by the file but check your licence
conditions first.

## Liquor

The sample menu has a **Beer**, **Whisky, Rum & Vodka** and **Wine** list. **The brands and prices
are samples**: replace them with your own stock and prices before selling (the doctor warns while the
`SAMPLE DATA` comment is still in `data/menu.yaml`).

> **Legal note.** Selling liquor in Nepal needs the relevant excise licence for your premises and for
> delivery, and you must follow local rules on selling hours, sales to minors and dry days. Chulo only
> gives you the switches below; it is not legal advice. If you do not hold a licence, set
> `LIQUOR_ENABLED=false` and the bottles disappear from the website and the chat.

| Setting | Default | What it does |
|---|---|---|
| `LIQUOR_ENABLED` | `true` | `false` hides every liquor category on the website and in the chat. |
| `LIQUOR_HOURS` | `11:00-22:00` | Selling hours, Kathmandu time. Outside them bottles stay visible on the website but cannot be added, with a note; the chat does not offer them and takes them out of carts. Equal times (`00:00-00:00`) mean all day. |
| `LIQUOR_MIN_AGE` | `18` | Age shown in the age check and on tickets. |
| `LIQUOR_DRY_DAYS` | empty | Dates with no liquor sales, `YYYY-MM-DD` separated by commas, e.g. election days. |

What customers see:

* Opening the **Liquor** door or adding the first bottle asks *Are you 18 or older?* once per visit.
  *No* goes back to the food.
* Checkout with liquor in the cart requires the box **I am 18 or older and will show ID to the rider**.
* In the chat the bot asks the same question before the first bottle (*Yes, I am 18+* / *No*).

What the kitchen sees: the ticket prints **LIQUOR - CHECK ID** with "Rider: see ID, customer must be
18+", the board shows a **Liquor: check ID** badge, and the Excel file has an **Age Check** column.
Riders must check ID at the door and keep the bottles if the customer can't show one.

## Customer login (test mode now, real SMS later)

Logging in is optional: guests can always order with name and phone. A customer taps **Profile, Log
in**, types their mobile number (`+977 98XXXXXXXX`) and then the code. Logged in, they get their name
and addresses filled in at checkout, can save up to 5 addresses, and see all orders placed with their
number on the **Orders** tab. A login lasts 30 days (`CUSTOMER_SESSION_DAYS`) or until **Log out**.

**Test mode** (`OTP_MODE=test`, the default) sends **no SMS** and costs nothing: the code is always
`TEST_OTP_CODE` (default `123456`). Because that code is not secret, test mode only lets the numbers
in `TEST_LOGIN_PHONES` log in (yours and your staff's, comma separated, e.g.
`TEST_LOGIN_PHONES=9801234567,9812345678`). The login page shows the code in a dark note only after
one of those numbers is typed. Anyone else sees **Login is coming soon. You can still order as a
guest.** and can't request or type a code, so nobody can open another customer's orders or
addresses. With `TEST_LOGIN_PHONES` empty (the default), login is off for everyone and guests order
as usual; `python -m scripts.doctor` warns about this when `APP_ENV=prod`.

Protection either way: 5 codes per number per hour (`OTP_CODES_PER_PHONE_HOUR`), 8 code requests and
20 tries per internet address per 10 minutes, codes expire after 10 minutes (`OTP_MINUTES`), and
after 5 wrong codes (`OTP_MAX_ATTEMPTS`) the number is locked for 30 minutes (`OTP_LOCKOUT_MINUTES`).
Codes and login tokens are stored only as keyed hashes; the login cookie is HttpOnly, SameSite=Lax and
Secure on https.

### Real SMS codes later

Nepali SMS gateways such as **Sparrow SMS** or **Aakash SMS** charge per message (roughly Rs 0.5-1.5)
and need a sender ID approved for your business. When you have an account:

1. A developer fills in `SmsOtpSender.send` in `app/core/accounts.py` (the class describes both
   APIs): one HTTP call with the token, the number and the text "<code> is your <kitchen> login
   code", raising `OtpError` when the gateway refuses.
2. Set `OTP_MODE=sms`, `SMS_PROVIDER` (e.g. `sparrow`), `SMS_API_TOKEN` and `SMS_SENDER_ID` in
   `.env` and restart. Codes become random, anyone can log in, and `TEST_LOGIN_PHONES` is ignored.

Until step 1 is done, `OTP_MODE=sms` makes the login page say codes cannot be sent (guests can still
order) and the doctor warns.

## Settings

| Setting | Default | What it does |
|---|---|---|
| `WEB_STORE_ENABLED` | `true` | `false` keeps the website as a menu to look at (with the WhatsApp button) and turns off cart and checkout. |
| `WHATSAPP_NOTIFY_WEB_ORDERS` | `true` | Send web customers their order number, tracking link and updates on WhatsApp (needs WhatsApp linked). |
| `NOTIFY_STATUSES_WEB` | `preparing,out_for_delivery` | Which status changes those customers hear about. |
| `STORE_MAX_ORDERS_PER_PHONE_HOUR` | `5` | Orders one mobile number may place per hour. |
| `OFFERS_FILE` | `data/offers.yaml` | The offers file; empty = no offers. |
| `DELIVERY_SLOT_MINUTES` | `30` | Length of a *Later today* slot; `0` = as soon as possible only. |
| `DELIVERY_LEAD_MINUTES` | `45` | Earliest *Later today* slot, in minutes from now. |
| `OTP_MODE` | `test` | `test`: no SMS, fixed code, only `TEST_LOGIN_PHONES` can log in. `sms`: real codes (needs a provider, see above). |
| `TEST_OTP_CODE` | `123456` | The code in test mode (4-8 digits). |
| `TEST_LOGIN_PHONES` | empty | Numbers allowed to log in while `OTP_MODE=test`, comma separated; empty = login off. |
| `OTP_MINUTES`, `OTP_MAX_ATTEMPTS`, `OTP_LOCKOUT_MINUTES`, `OTP_CODES_PER_PHONE_HOUR` | `10`, `5`, `30`, `5` | Code lifetime, wrong codes before the lock, lock length, codes per number per hour. |
| `CUSTOMER_SESSION_DAYS` | `30` | How long a login lasts. |
| `SMS_PROVIDER`, `SMS_API_TOKEN`, `SMS_SENDER_ID` | empty | For real SMS codes later. |

Opening hours, minimum order, delivery charge and payment methods are the same settings the chat uses
(`OPEN_HOURS`, `MIN_ORDER_NPR`, `DELIVERY_FEE_NPR`, `FREE_DELIVERY_ABOVE_NPR`, `PAYMENT_METHODS`).

## Safety

* **Prices are always the server's.** The phone only stores item codes and quantities; every total
  is computed again from `menu.yaml` before the order is created.
* Checkout needs a signed form token (valid 3 hours) and a same-site origin, has a hidden field that
  only robots fill, caps quantities (20 of one item, 15 different items) and is rate limited per
  address and per mobile number. Submitting the same form twice places one order.
* Order pages need a signed link (`/track/<order>?t=...`); the lookup form needs the order number
  **and** the mobile number and is rate limited.
* Offers, delivery times and the 18+ box are checked again on the server when the order is placed.
* Login, profile and logout forms need a same-site origin; profile changes need a valid login.
* Pages send a strict Content-Security-Policy, and only the store's own paths are reachable through
  the tunnel. The kitchen board stays private.
* The installable-app service worker caches only the style sheet, script, icons and menu photos.
  Prices, carts, checkout and order pages always come fresh from the kitchen computer.

For developers: routes are in `app/web/store_routes.py`, pricing and checkout rules in
`app/core/store.py`, offers in `app/core/offers.py`, delivery times in `app/core/slots.py`, login in
`app/core/accounts.py`, liquor rules in `app/core/liquor.py`, the browser script in
`app/static/store/store.js`.
