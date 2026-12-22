# Web store

Your tunnel address (for example `https://order.mykitchen.com`) opens an ordering website that works
like a shopping app on the phone: a search bar, two big doors (**Food** and **Liquor**), category
chips, a *Popular* row, product cards with **Add** and + / - buttons, a cart, checkout, order tracking,
an *Orders* list and a *Profile* page, with a tab bar at the bottom. On a laptop the cart stays open on
the right. Customers can add it to their home screen like an app.

Web orders land on the same kitchen board, ticket printer and Excel file as chat orders, marked
**Web**. WhatsApp ordering keeps working next to it.

<img src="images/store-home-mobile.png" width="300" alt="Store home on a phone: search bar, a clay Food door with the stove and a dark Liquor door with bottles and an 18+ badge, category chips and Popular dishes with Add buttons">
<img src="images/store-cart-mobile.png" width="300" alt="Cart on a phone: momo, sekuwa and beer with + and - buttons, items, delivery and total, a free-delivery progress bar, an 18+ ID note and a Checkout button">

## How an order goes

1. The customer taps **Add** on dishes. The cart is kept in their phone's browser (nothing is sent
   until checkout), so it survives closing the page.
2. **Cart** shows every line priced by the server, the delivery charge, how much more for free
   delivery, the minimum order and, if the cart has liquor, the 18+ note.
3. **Checkout** asks for name, mobile number (Nepali mobiles only, `98XXXXXXXX`), address, an optional
   landmark and note for the kitchen, and the payment method. Details are remembered on the phone for
   next time.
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
   nothing breaks: the order page is always up to date. With the official Cloud API, Meta only lets
   you write to people who messaged you in the last 24 hours, so first-time web customers get no
   WhatsApp message.

The **Orders** tab lists orders placed on that phone. Anyone can find an order with its number and
the mobile number used (also for WhatsApp orders). **Profile** keeps the saved details and has a
**Clear my data** button.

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

## Settings

| Setting | Default | What it does |
|---|---|---|
| `WEB_STORE_ENABLED` | `true` | `false` keeps the website as a menu to look at (with the WhatsApp button) and turns off cart and checkout. |
| `WHATSAPP_NOTIFY_WEB_ORDERS` | `true` | Send web customers their order number, tracking link and updates on WhatsApp (needs WhatsApp linked). |
| `NOTIFY_STATUSES_WEB` | `preparing,out_for_delivery` | Which status changes those customers hear about. |
| `STORE_MAX_ORDERS_PER_PHONE_HOUR` | `5` | Orders one mobile number may place per hour. |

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
* Pages send a strict Content-Security-Policy, and only the store's own paths are reachable through
  the tunnel. The kitchen board stays private.
* The installable-app service worker caches only the style sheet, script, icons and menu photos.
  Prices, carts, checkout and order pages always come fresh from the kitchen computer.

For developers: routes are in `app/web/store_routes.py`, pricing and checkout rules in
`app/core/store.py`, liquor rules in `app/core/liquor.py`, the browser script in
`app/static/store/store.js`.
