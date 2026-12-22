/* Chulo web store: cart in localStorage, instant search, product sheet, age check, checkout
   helpers and the installable-app bits. No framework, no network calls except our own
   /api/store/quote (the server prices every cart; numbers here are only for display). */
(function () {
  'use strict';
  var dataEl = document.getElementById('store-data');
  if (!dataEl) return;
  var D = JSON.parse(dataEl.textContent);
  var ITEMS = D.items || {};
  var KEY = { cart: 'chulo.cart', orders: 'chulo.orders', profile: 'chulo.profile', a2hs: 'chulo.a2hs', favs: 'chulo.favs' };
  var AGE_KEY = 'chulo.age';

  // ---------------------------------------------------------------- storage
  function load(key, fallback, store) {
    try { var v = (store || localStorage).getItem(key); return v ? JSON.parse(v) : fallback; }
    catch (e) { return fallback; }
  }
  function save(key, value, store) {
    try { (store || localStorage).setItem(key, JSON.stringify(value)); } catch (e) { /* private mode */ }
  }
  function drop(key, store) { try { (store || localStorage).removeItem(key); } catch (e) { /* */ } }

  function money(n) { return 'Rs ' + Number(n || 0).toLocaleString('en-US'); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  // ---------------------------------------------------------------- cart
  function getCart() {
    var raw = load(KEY.cart, {}), out = {};
    Object.keys(raw).forEach(function (code) {
      var q = parseInt(raw[code], 10);
      if (ITEMS[code] && q > 0) out[code] = Math.min(q, D.maxQty);
    });
    return out;
  }
  function setCart(cart) { save(KEY.cart, cart); refresh(); }
  function cartString(cart) {
    return Object.keys(cart).map(function (c) { return c + ':' + cart[c]; }).join(',');
  }
  function count(cart) { return Object.keys(cart).reduce(function (n, c) { return n + cart[c]; }, 0); }
  function localTotal(cart) {
    return Object.keys(cart).reduce(function (n, c) { return n + ITEMS[c].p * cart[c]; }, 0);
  }

  function ageOk() { return load(AGE_KEY, '', sessionStorage) === 'yes'; }

  function changeQty(code, delta) {
    var item = ITEMS[code];
    if (!item) return;
    var cart = getCart(), now = cart[code] || 0;
    if (delta > 0) {
      if (item.b) return;
      if (item.l && !ageOk()) { askAge(function () { changeQty(code, delta); }); return; }
      if (!now && Object.keys(cart).length >= D.maxLines) {
        flash('Your cart is full: at most ' + D.maxLines + ' different items per order.');
        return;
      }
      if (now >= D.maxQty) { flash('At most ' + D.maxQty + ' of one item per order.'); return; }
    }
    var next = Math.max(0, now + delta);
    if (next) cart[code] = next; else delete cart[code];
    setCart(cart);
  }

  function stepper(code, qty, name) {
    return '<span class="step"><button type="button" data-dec="' + esc(code) + '" aria-label="One less ' + esc(name) +
      '">&minus;</button><output aria-live="polite">' + qty + '</output><button type="button" data-inc="' + esc(code) +
      '" aria-label="One more ' + esc(name) + '">+</button></span>';
  }

  function renderBuys(cart) {
    if (!D.ordering) return;
    $$('[data-buy]').forEach(function (el) {
      var code = el.getAttribute('data-buy'), item = ITEMS[code], qty = cart[code] || 0;
      if (!item) return;
      var want = qty ? 'step' + qty : 'add';
      if (el.getAttribute('data-shown') === want) return;
      el.setAttribute('data-shown', want);
      el.innerHTML = qty ? stepper(code, qty, item.n)
        : '<button class="add" type="button" data-add="' + esc(code) + '"' + (item.b ? ' disabled' : '') +
          ' aria-label="Add ' + esc(item.n) + '">Add</button>';
    });
  }

  function renderBadges(cart) {
    var n = count(cart);
    $$('[data-cart-count]').forEach(function (b) { b.textContent = n; b.hidden = !n; });
    var bar = $('[data-cartbar]');
    if (bar) {
      bar.hidden = !n;
      // the count only: offers and delivery are worked out by the server in the cart
      $('[data-cart-total]', bar).textContent = n + (n === 1 ? ' item' : ' items');
      $('[data-cart-items]', bar).textContent = 'in your cart';
    }
  }

  function refresh() {
    var cart = getCart();
    renderBuys(cart);
    renderBadges(cart);
    renderCartViews(cart);
  }

  // a short message in a live region (cart full, removed items...)
  var flashEl;
  function flash(msg) {
    if (!flashEl) {
      flashEl = document.createElement('p');
      flashEl.className = 'note';
      flashEl.setAttribute('role', 'status');
      flashEl.style.cssText = 'position:fixed;left:12px;right:12px;bottom:150px;z-index:40;max-width:520px;margin:0 auto';
      document.body.appendChild(flashEl);
    }
    flashEl.textContent = msg;
    flashEl.hidden = false;
    clearTimeout(flash.t);
    flash.t = setTimeout(function () { flashEl.hidden = true; }, 3500);
  }

  // ---------------------------------------------------------------- server quote
  var quoteSeq = 0, lastQuote = null;
  function fetchQuote(cart, done) {
    var seq = ++quoteSeq;
    fetch('/api/store/quote?items=' + encodeURIComponent(cartString(cart)), { credentials: 'same-origin', cache: 'no-store' })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (q) { if (seq === quoteSeq) { lastQuote = q; done(q); } })
      .catch(function () { if (seq === quoteSeq) done(null); });
  }

  function artHtml(item, cls) {
    return '<span class="art art-' + esc(item.a) + (cls ? ' ' + cls : '') + '">' + (item.img
      ? '<img src="' + esc(item.img) + '" alt="" loading="lazy">'
      : '<svg viewBox="0 0 120 120" aria-hidden="true"><use href="#art-' + esc(item.a) + '"/></svg>') + '</span>';
  }

  function linesHtml(q, editable) {
    return '<ul class="lines">' + q.lines.map(function (ln) {
      var item = ITEMS[ln.code] || { a: 'bowl', n: ln.name };
      return '<li class="line' + (editable ? '' : ' plain') + '">' + (editable ? artHtml(item) : '') +
        '<span class="line-name">' + (editable ? '' : ln.qty + ' &times; ') + esc(ln.name) +
        (ln.size ? '<small>' + esc(ln.size) + '</small>' : '') + '</span>' +
        '<span class="price">' + money(ln.total) + '</span>' +
        (editable ? stepper(ln.code, ln.qty, ln.name) : '') +
        (ln.blocked ? '<p class="line-warn">' + esc(ln.blocked) + '</p>' : '') + '</li>';
    }).join('') + '</ul>';
  }

  function sumHtml(q) {
    var s = '<dl class="sum"><dt>Items</dt><dd>' + money(q.subtotal) + '</dd>';
    (q.offers || []).forEach(function (o) {
      s += '<dt class="save">' + esc(o.label) + '</dt><dd class="save">&minus;' + money(o.amount) + '</dd>';
    });
    s += '<dt>Delivery</dt><dd>' + (q.delivery_fee ? money(q.delivery_fee) : 'Free') + '</dd>' +
      '<dt>Total</dt><dd class="total">' + money(q.total) + '</dd></dl>';
    if (q.discount) s += '<p class="saved-line">You save ' + money(q.discount) + ' with offers.</p>';
    var items = q.subtotal - (q.discount || 0);
    if (items > 0 && (q.free_above || q.free_delivery_offer || q.to_free_delivery)) {
      var goal = items + (q.to_free_delivery || 0);
      var pct = q.to_free_delivery ? Math.min(100, Math.round(items * 100 / goal)) : 100;
      s += '<div class="progress">' + (q.to_free_delivery ? 'Add ' + money(q.to_free_delivery) + ' more for free delivery.'
        : 'Free delivery unlocked.') +
        '<div class="bar" aria-hidden="true"><i style="width:' + pct + '%"></i></div></div>';
    }
    return s;
  }

  function problemsHtml(q) {
    var out = '';
    if (q.has_liquor) out += '<p class="note dark"><b>' + q.min_age + '+ only.</b> Your cart has liquor: the rider checks ID at the door.</p>';
    return out + q.problems.map(function (p) { return '<p class="note">' + esc(p) + '</p>'; }).join('');
  }

  function renderCartViews(cart) {
    var views = $$('[data-cart-view]');
    if (!views.length) return;
    var codes = Object.keys(cart);
    if (!codes.length) {
      views.forEach(function (v) {
        var mode = v.getAttribute('data-cart-view');
        v.innerHTML = (mode === 'side' ? '<h2>Your cart</h2>' : '') +
          '<div class="empty"><b>Your cart is empty</b>' + (mode === 'side' ? 'Tap Add on a dish and it shows up here.'
            : 'Find something good on the <a href="/">menu</a>.') + '</div>';
      });
      checkoutState(null);
      return;
    }
    fetchQuote(cart, function (q) {
      if (!q) {   // offline or server busy: show our own estimate, clearly labelled
        q = { lines: codes.map(function (c) { var i = ITEMS[c]; return { code: c, name: i.n, size: i.s, qty: cart[c], total: i.p * cart[c], blocked: i.b }; }),
              subtotal: localTotal(cart), delivery_fee: D.fee, total: localTotal(cart) + D.fee, free_above: 0,
              problems: ['We could not check prices just now. Check your connection and try again.'],
              can_checkout: false, has_liquor: false, removed: [] };
      }
      if (q.removed && q.removed.length) {
        var c2 = getCart();
        q.removed.forEach(function (code) { delete c2[code]; });
        save(KEY.cart, c2);
        flash('Some items are no longer available and were taken out of your cart.');
      }
      views.forEach(function (v) {
        var mode = v.getAttribute('data-cart-view');
        if (mode === 'summary') { v.innerHTML = linesHtml(q, false) + sumHtml(q) + problemsHtml(q); return; }
        v.innerHTML = (mode === 'side' ? '<h2>Your cart</h2>' : '') + linesHtml(q, true) + sumHtml(q) + problemsHtml(q) +
          '<a class="btn wide" href="/checkout"' + (q.can_checkout ? '' : ' aria-disabled="true" data-blocked') +
          ' style="margin-top:14px">Checkout ' + money(q.total) + '</a>';
      });
      checkoutState(q);
    });
  }

  // ---------------------------------------------------------------- checkout page
  function checkoutState(q) {
    var form = $('[data-checkout]');
    if (!form) return;
    var field = $('[data-cart-field]', form);
    field.value = cartString(getCart());
    var age = $('[data-age-field]', form);
    if (age && q) age.hidden = !q.has_liquor;
    var place = $('[data-place]', form);
    place.disabled = !q || !q.can_checkout;
    if (q) place.textContent = 'Place order, ' + money(q.total);
  }

  function initCheckout() {
    var form = $('[data-checkout]');
    if (!form) return;
    var p = load(KEY.profile, {});
    ['name', 'phone', 'address', 'landmark'].forEach(function (k) {
      var el = form.elements[k];
      if (el && !el.value && p[k]) el.value = p[k];
    });
    form.addEventListener('click', function (e) {
      var chip = e.target.closest('[data-fill-address]');
      if (!chip) return;
      form.elements.address.value = chip.getAttribute('data-fill-address');
      form.elements.landmark.value = chip.getAttribute('data-fill-landmark') || '';
      $$('[data-fill-address]', form).forEach(function (c) { c.setAttribute('aria-pressed', c === chip ? 'true' : 'false'); });
    });
    var later = $('[data-slot-later]', form), select = $('[data-slot-select]', form);
    if (later && select) {
      select.addEventListener('change', function () { later.checked = true; });
      select.addEventListener('focus', function () { later.checked = true; });
    }
    if (form.elements.age) form.elements.age.addEventListener('change', function () {
      var age = $('[data-age-field]', form), why = $('[data-age-err]', form);
      if (this.checked) { age.classList.remove('bad'); if (why) why.hidden = true; }
    });
    form.addEventListener('submit', function (e) {
      $('[data-cart-field]', form).value = cartString(getCart());
      var age = $('[data-age-field]', form);
      if (age && !age.hidden && !form.elements.age.checked) {
        e.preventDefault();
        age.classList.add('bad');
        var why = $('[data-age-err]', age);
        if (why) why.hidden = false;
        form.elements.age.focus();
        return;
      }
      save(KEY.profile, { name: form.elements.name.value.trim(), phone: form.elements.phone.value.trim(),
        address: form.elements.address.value.trim(), landmark: form.elements.landmark.value.trim() });
      var btn = $('[data-place]', form);
      setTimeout(function () { btn.disabled = true; btn.textContent = 'Placing order...'; }, 0);
    });
  }

  // ---------------------------------------------------------------- age check
  function askAge(onYes, onNo) {
    var dlg = document.getElementById('agegate');
    if (!dlg || typeof dlg.showModal !== 'function') {
      if (window.confirm('Liquor is for adults only. Are you ' + D.liquor.age + ' or older?')) {
        save(AGE_KEY, 'yes', sessionStorage); if (onYes) onYes();
      } else if (onNo) onNo();
      return;
    }
    dlg.returnValue = '';
    dlg.onclose = function () {
      if (dlg.returnValue === 'yes') { save(AGE_KEY, 'yes', sessionStorage); if (onYes) onYes(); }
      else if (onNo) onNo();
    };
    dlg.showModal();
  }

  // ---------------------------------------------------------------- product sheet
  function openSheet(code) {
    var item = ITEMS[code], dlg = document.getElementById('sheet');
    if (!item || !dlg || typeof dlg.showModal !== 'function') return false;
    var meta = [];
    if (item.s) meta.push(esc(item.s) + (item.abv != null ? ', ' + item.abv + '% alc' : ''));
    var diet = item.l ? '' : '<i class="diet ' + (item.v ? 'veg' : 'nonveg') + '"></i><span class="sr-only">' +
      (item.v ? 'Vegetarian.' : 'Non-vegetarian.') + '</span>';
    $('[data-sheet-body]', dlg).innerHTML = artHtml(item) +
      (item.o ? '<span class="tag-offer in-sheet">' + esc(item.o) + '</span>' : '') +
      '<h2 id="sheet-h">' + esc(item.n) + '</h2><p class="card-meta">' + diet + meta.join('') + '</p>' +
      (item.d ? '<p class="desc">' + esc(item.d) + '</p>' : '') +
      (item.t && item.t.length ? '<ul class="tags">' + item.t.map(function (t) { return '<li>' + esc(t) + '</li>'; }).join('') + '</ul>' : '') +
      (item.l ? '<p class="note dark"><b>' + D.liquor.age + '+ only.</b> ID checked at delivery.</p>' : '') +
      '<div class="buyrow"><span class="price">' + money(item.p) + '</span>' +
      (D.ordering ? '<div class="buy" data-buy="' + esc(code) + '"></div>' : '') + '</div>' +
      (item.b ? '<p class="note">' + esc(item.b) + '</p>' : '') +
      '<p class="area"><a href="/p/' + encodeURIComponent(code) + '">Open full page</a></p>';
    renderBuys(getCart());
    dlg.showModal();
    return true;
  }

  // ---------------------------------------------------------------- search
  function norm(s) { return String(s || '').toLowerCase().replace(/[^\w\s]+/g, ' ').replace(/\s+/g, ' ').trim(); }

  var FILTER_LABEL = { '': '', under500: ' under Rs 500', veg: ' vegetarian', offers: ' on offer' };
  function pillOk(card, f) {
    if (f === 'under500') return +card.getAttribute('data-price') < 500;
    if (f === 'offers') return card.hasAttribute('data-offer');
    if (f === 'veg') return card.hasAttribute('data-veg');
    return true;
  }

  function filterCards(query, f) {
    f = f || '';
    var words = norm(query).split(' ').filter(Boolean);
    var narrowing = words.length > 0 || f !== '';
    var shown = 0;
    $$('[data-filterable]').forEach(function (grid) {
      var visible = 0;
      $$('.card', grid).forEach(function (card) {
        var hay = card.getAttribute('data-search') || '';
        var ok = words.every(function (w) { return hay.indexOf(w) !== -1; }) && pillOk(card, f);
        card.hidden = !ok;
        if (ok) visible++;
      });
      shown += visible;
      var section = grid.closest('section');
      if (section) section.hidden = !visible;
      else if (grid.previousElementSibling && grid.previousElementSibling.tagName === 'H2') {
        grid.previousElementSibling.hidden = !visible || narrowing;
        grid.hidden = !visible || narrowing;   // the Popular row steps aside while searching
      }
    });
    var none = $('[data-no-results]');
    if (none) none.hidden = shown > 0;
    var countEl = $('[data-result-count]');
    if (countEl) countEl.textContent = narrowing ? shown + (shown === 1 ? ' result' : ' results') + FILTER_LABEL[f] +
      (words.length ? ' for "' + query.trim() + '"' : '') + '.' : 'Everything on the menu. Type above to narrow it down.';
    var chips = $('.chips');
    if (chips) chips.hidden = words.length > 0;
  }

  function initSearch() {
    var input = $('[data-search-input]');
    if (!input || !$('[data-filterable]')) return;
    var page = $('[data-search-page]');
    var f = page ? page.getAttribute('data-active-filter') || '' : '';
    function sync() {
      if (!page || !window.history.replaceState) return;
      var q = input.value.trim(), parts = [];
      if (q) parts.push('q=' + encodeURIComponent(q));
      if (f) parts.push('f=' + f);
      history.replaceState(null, '', '/search' + (parts.length ? '?' + parts.join('&') : ''));
      var hidden = $('[data-filter-field]');
      if (hidden) hidden.value = f;
    }
    input.addEventListener('input', function () { filterCards(input.value, f); sync(); });
    var pills = $('[data-filter-pills]');
    if (pills) pills.addEventListener('click', function (e) {
      var a = e.target.closest('[data-filter]');
      if (!a || e.metaKey || e.ctrlKey) return;
      e.preventDefault();
      f = a.getAttribute('data-filter');
      $$('[data-filter]', pills).forEach(function (p) {
        if (p === a) p.setAttribute('aria-current', 'true'); else p.removeAttribute('aria-current');
      });
      filterCards(input.value, f);
      sync();
    });
    if (page && !input.value && !f) input.focus();
  }

  // ---------------------------------------------------------------- orders, tracking, profile
  function initTrack() {
    var el = $('[data-track]');
    if (!el) return;
    var list = load(KEY.orders, []).filter(function (o) { return o && o.ref !== el.getAttribute('data-ref'); });
    list.unshift({ ref: el.getAttribute('data-ref'), url: el.getAttribute('data-url'),
      total: +el.getAttribute('data-total'), at: el.getAttribute('data-at') });
    save(KEY.orders, list.slice(0, 20));
    if (el.hasAttribute('data-placed')) {
      drop(KEY.cart);
      renderBadges({});
      if (window.history.replaceState) history.replaceState(null, '', el.getAttribute('data-url'));
    }
  }

  function initOrders() {
    var ul = $('[data-orders]');
    if (!ul) return;
    var list = load(KEY.orders, []);
    $('[data-orders-empty]').hidden = list.length > 0;
    ul.innerHTML = list.map(function (o) {
      var when = o.at ? new Date(o.at) : null;
      var day = when && !isNaN(when) ? when.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) + ', ' +
        when.toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }) : '';
      return '<li><a href="' + esc(o.url) + '"><span><b>' + esc(o.ref) + '</b><small>' + esc(day) + '</small></span>' +
        '<span class="price">' + money(o.total) + '</span></a></li>';
    }).join('');
  }

  function initProfile() {
    var form = $('[data-profile]');
    if (form) {
      var p = load(KEY.profile, {});
      ['name', 'phone', 'address', 'landmark'].forEach(function (k) { if (p[k]) form.elements[k].value = p[k]; });
      form.addEventListener('submit', function (e) {
        e.preventDefault();
        save(KEY.profile, { name: form.elements.name.value.trim(), phone: form.elements.phone.value.trim(),
          address: form.elements.address.value.trim(), landmark: form.elements.landmark.value.trim() });
        $('[data-saved]').hidden = false;
      });
    }
    var clear = $('[data-clear]');
    if (clear) clear.addEventListener('click', function () {
      if (!window.confirm('Remove your saved details, cart and order list from this phone?')) return;
      [KEY.cart, KEY.orders, KEY.profile, KEY.a2hs].forEach(function (k) { drop(k); });
      drop(AGE_KEY, sessionStorage);
      window.location.reload();
    });
  }

  // ---------------------------------------------------------------- installable app
  function initInstall() {
    var box = $('[data-a2hs]');
    var standalone = window.matchMedia && window.matchMedia('(display-mode: standalone)').matches;
    if (!box || standalone || load(KEY.a2hs, '') === 'no') return;
    function show(text, action) {
      box.className = 'a2hs';
      box.innerHTML = '<svg class="mark-svg" width="28" height="28" viewBox="0 0 32 32" aria-hidden="true"><path d="M3 28C3 14 9 7 16 7s13 7 13 21Z" fill="#c25a2c"/><path d="M16 27c-3-1.5-2.6-4.4 0-6.8 0 2 2.6 2.6 2.6 4.6 0 1.4-1.2 2.2-2.6 2.2Z" fill="#f26b1d"/></svg><p>' +
        text + '</p>' + (action ? '<button type="button" data-a2hs-go>' + action + '</button>' : '') +
        '<button type="button" data-a2hs-no aria-label="Hide this tip">&times;</button>';
      box.hidden = false;
    }
    var prompt = null;
    window.addEventListener('beforeinstallprompt', function (e) {
      e.preventDefault();
      prompt = e;
      show('Add us to your home screen for one-tap ordering.', 'Add');
    });
    var ios = /iphone|ipad|ipod/i.test(navigator.userAgent) && !window.MSStream;
    if (ios && !navigator.standalone) show('Add us to your home screen: tap Share, then Add to Home Screen.');
    box.addEventListener('click', function (e) {
      if (e.target.closest('[data-a2hs-no]')) { save(KEY.a2hs, 'no'); box.hidden = true; }
      if (e.target.closest('[data-a2hs-go]') && prompt) {
        prompt.prompt();
        prompt = null;
        box.hidden = true;
      }
    });
  }

  // ---------------------------------------------------------------- events
  document.addEventListener('click', function (e) {
    var t = e.target;
    var add = t.closest('[data-add]');
    if (add) { var addCode = add.getAttribute('data-add') || add.closest('[data-buy]').getAttribute('data-buy'); changeQty(addCode, 1); addedToast(addCode); return; }
    var inc = t.closest('[data-inc]');
    if (inc) { changeQty(inc.getAttribute('data-inc'), 1); return; }
    var dec = t.closest('[data-dec]');
    if (dec) { changeQty(dec.getAttribute('data-dec'), -1); return; }
    var blocked = t.closest('a[data-blocked]');
    if (blocked) { e.preventDefault(); flash((lastQuote && lastQuote.problems[0]) || 'Your cart cannot be ordered yet.'); return; }
    var liquorLink = t.closest('[data-liquor-link]');
    if (liquorLink && !ageOk() && !e.metaKey && !e.ctrlKey) {
      e.preventDefault();
      askAge(function () { window.location.href = liquorLink.href; });
      return;
    }
    var sheet = t.closest('[data-sheet]');
    if (sheet && !e.metaKey && !e.ctrlKey && !e.shiftKey) {
      if (openSheet(sheet.getAttribute('data-sheet'))) e.preventDefault();
    }
  });
  var sheetDlg = document.getElementById('sheet');
  if (sheetDlg) sheetDlg.addEventListener('click', function (e) { if (e.target === sheetDlg) sheetDlg.close(); });

  window.addEventListener('storage', function (e) { if (e.key === KEY.cart) refresh(); });

  // pages behind the age check (the Liquor shop, a bottle's own page)
  if ($('[data-gate="liquor"]') && !ageOk()) askAge(null, function () { window.location.href = '/shop/food'; });

  // ---------------------------------------------------------------- "Added to cart" toast
  var toastEl = null, toastTimer = 0;
  function addedToast(code) {
    var item = ITEMS[code], bar = $('[data-cartbar]');
    if (!item || !D.ordering || !bar) return;
    if (!toastEl) {
      toastEl = document.createElement('div');
      toastEl.className = 'toast';
      toastEl.setAttribute('role', 'status');
      toastEl.innerHTML = '<span></span><a href="/cart">View cart</a>';
      document.body.appendChild(toastEl);
    }
    $('span', toastEl).textContent = 'Added ' + item.n + ' to cart';
    toastEl.hidden = false;
    bar.style.visibility = 'hidden';
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () {
      toastEl.hidden = true;
      bar.style.visibility = '';
    }, 2200);
  }

  // ---------------------------------------------------------------- Food / Liquor page: banners and tabs
  function initShopPage() {
    var track = $('[data-carousel-track]');
    if (track) {
      var dots = $$('.dots i'), n = track.children.length, i = 0;
      var still = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      track.addEventListener('scroll', function () {
        var k = Math.round(track.scrollLeft / Math.max(track.clientWidth, 1));
        dots.forEach(function (d, j) { d.className = j === k ? 'on' : ''; });
        i = k;
      }, { passive: true });
      if (n > 1 && !still) setInterval(function () {
        if (document.hidden) return;
        i = (i + 1) % n;
        track.scrollTo({ left: i * track.clientWidth, behavior: 'smooth' });
      }, 4500);
    }
    var tabs = $('[data-cattabs]');
    if (tabs && !tabs.hidden && 'IntersectionObserver' in window) {
      var links = $$('a', tabs);
      var io = new IntersectionObserver(function (entries) {
        entries.forEach(function (en) {
          if (!en.isIntersecting) return;
          links.forEach(function (a) {
            if (a.getAttribute('href') === '#' + en.target.id) {
              a.setAttribute('aria-current', 'true');
              tabs.scrollLeft = a.offsetLeft - 14;
            } else a.removeAttribute('aria-current');
          });
        });
      }, { rootMargin: '-130px 0px -60% 0px' });
      links.forEach(function (a) {
        var h = document.getElementById(a.getAttribute('href').slice(1));
        if (h) io.observe(h);
      });
    }
  }

  // ---------------------------------------------------------------- saved dishes (hearts)
  function initFavs() {
    var favs = load(KEY.favs, {});
    function paint() {
      $$('[data-fav]').forEach(function (b) {
        var on = !!favs[b.getAttribute('data-fav')];
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
    }
    document.addEventListener('click', function (e) {
      var b = e.target.closest('[data-fav]');
      if (!b) return;
      e.preventDefault();
      var code = b.getAttribute('data-fav');
      if (favs[code]) delete favs[code]; else favs[code] = 1;
      save(KEY.favs, favs);
      paint();
    });
    paint();
  }

  initFavs();
  initShopPage();
  initSearch();
  initCheckout();
  initTrack();
  initOrders();
  initProfile();
  initInstall();
  refresh();

  if ('serviceWorker' in navigator && location.protocol === 'https:') {
    navigator.serviceWorker.register('/sw.js').catch(function () { /* the site works without it */ });
  }
})();
