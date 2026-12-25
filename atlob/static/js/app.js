(function () {
  'use strict';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var AR_DIGITS = '٠١٢٣٤٥٦٧٨٩';
  var pageInits = [];   // حاجات خاصة بمحتوى الصفحة: بتشتغل أول مرة وبعد كل تنقّل
  function onPage(fn) { pageInits.push(fn); fn(); }
  document.documentElement.classList.add('js');

  // ---------- ظهور الصور بنعومة (وبدون ما تتحجب لو JS فشل) ----------
  function markImgs(root) {
    $$('img', root).forEach(function (im) {
      if (im.complete && im.naturalWidth) { im.classList.add('ld'); if (im.parentNode) im.parentNode.classList.add('ok'); }
    });
  }
  function imgDone(e) {
    var t = e.target;
    if (t && t.tagName === 'IMG') { t.classList.add('ld'); if (t.parentNode) t.parentNode.classList.add('ok'); }
  }
  document.addEventListener('load', imgDone, true);
  document.addEventListener('error', imgDone, true);
  markImgs();

  // ---------- عين إظهار/إخفاء كلمة السر ----------
  function enhancePw(root) {
    $$('input[type=password]', root).forEach(function (inp) {
      if (inp.parentNode.classList.contains('pw')) return;
      var wrap = document.createElement('span'); wrap.className = 'pw';
      inp.parentNode.insertBefore(wrap, inp); wrap.appendChild(inp);
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'pw-eye'; b.setAttribute('aria-label', 'إظهار كلمة السر'); b.setAttribute('aria-pressed', 'false');
      b.textContent = '👁️';
      b.addEventListener('click', function () {
        var show = inp.type === 'password';
        // لو الحقل فيه كلمة السر والتأكيد: نظهرهم مع بعض عشان المستخدم يتأكد إنهم متطابقين
        var form = inp.form;
        $$('input[name=password],input[name=password2]', form || document).concat([inp]).forEach(function (x) {
          if (x.name === inp.name || x.name === 'password' || x.name === 'password2') {
            x.type = show ? 'text' : 'password';
            var eb = x.parentNode.querySelector('.pw-eye');
            if (eb) { eb.setAttribute('aria-pressed', show ? 'true' : 'false'); eb.textContent = show ? '🙈' : '👁️'; }
          }
        });
      });
      wrap.appendChild(b);
    });
  }
  enhancePw();

  // ---------- كاش الصور والملفات الثابتة على الجهاز ----------
  if ('serviceWorker' in navigator && location.protocol !== 'file:') {
    window.addEventListener('load', function () { navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(function () {}); });
  }

  // ---------- جداول الموبايل: نكتب عنوان العمود على كل خانة (CSS بيحوّلها لكروت) ----------
  function labelTables(root) {
    $$('.table-wrap table', root).forEach(function (t) {
      var heads = $$('thead th', t).map(function (h) { return h.textContent.trim(); });
      if (!heads.length) return;
      $$('tbody tr', t).forEach(function (tr) {
        Array.prototype.forEach.call(tr.children, function (td, i) {
          if (td.colSpan > 1) { td.removeAttribute('data-label'); return; }   // صف «مفيش بيانات» من غير عنوان
          if (heads[i] && td.getAttribute('data-label') !== heads[i]) td.setAttribute('data-label', heads[i]);
        });
      });
    });
  }
  labelTables();

  // ---------- القائمة: تمييز الصفحة الحالية وتمرير القائمة لها على الشاشات الصغيرة ----------
  document.addEventListener('click', function (e) {   // قفل قايمة «المزيد» لما تضغط برّا
    $$('.tabbar .more[open]').forEach(function (d) { if (!d.contains(e.target)) d.removeAttribute('open'); });
  });
  onPage(function markActive() {
    $$('.tabbar a, .admin-side a, .nav a').forEach(function (a) { a.removeAttribute('aria-current'); });
    $$('.tabbar .more[open]').forEach(function (d) { d.removeAttribute('open'); });
    $$('.tabbar a, .admin-side a').forEach(function (a) { if (a.pathname === location.pathname) a.setAttribute('aria-current', 'page'); });
    var nav = $('.nav'); if (!nav) return;
    var cur = $$('a', nav).filter(function (a) { return a.pathname === location.pathname; })[0];
    if (cur) {
      cur.setAttribute('aria-current', 'page');
      if (nav.scrollWidth > nav.clientWidth) nav.scrollLeft = cur.offsetLeft - (nav.clientWidth - cur.offsetWidth) / 2;
    }
  });

  // ---------- إشعارات صغيرة (toast) ----------
  function toast(msg, kind) {
    var box = $('#toasts'); if (!box || !msg) return;
    var t = document.createElement('div');
    t.className = 'toast ' + (kind || 'ok'); t.textContent = msg;
    box.appendChild(t);
    setTimeout(function () { t.classList.add('out'); setTimeout(function () { t.remove(); }, 300); }, 3500);
  }

  // ---------- تحديث الهيدر (السلة والرصيد) من صفحة جديدة ----------
  function syncHeader(doc) {
    ['.cart-pill', '#balance', '.balance-val', '.bell-pill', '.chat-pill', '.apill'].forEach(function (sel) {
      var as = $$(sel), bs = $$(sel, doc);
      as.forEach(function (a, i) { var b = bs[i]; if (a && b && a.textContent !== b.textContent) { a.textContent = b.textContent; a.hidden = b.hidden; } });
    });
  }
  function setCart(n) {
    $$('.cart-pill').forEach(function (p) {
      p.textContent = n; p.hidden = !n;
      p.classList.remove('bump'); void p.offsetWidth; p.classList.add('bump');
    });
  }

  // ---------- طلب fetch موحّد ----------
  function req(url, opts) {
    opts = opts || {}; opts.credentials = 'same-origin';
    opts.headers = Object.assign({ 'X-Requested-With': 'fetch' }, opts.headers || {});
    return fetch(url, opts);
  }
  function parse(html) { return new DOMParser().parseFromString(html, 'text/html'); }

  // ---------- اقتراحات بحث فورية من أول حرف (مع مهلة قصيرة وإلغاء الطلبات القديمة) ----------
  onPage(function searchAutocomplete() {
    var input = $('#site-search'), box = $('#search-suggest');
    if (!input || !box) return;
    var timer = null, controller = null, lastQuery = '';
    function hide() { box.classList.add('hidden'); box.innerHTML = ''; }
    function render(data) {
      box.innerHTML = '';
      var rows = (data.stores || []).map(function (x) { return { name: x.name, sub: 'متجر', url: x.url, icon: '🏪' }; })
        .concat((data.products || []).map(function (x) { return { name: x.name, sub: x.store, url: x.url, icon: '🔎' }; }));
      if (!rows.length) { hide(); return; }
      rows.forEach(function (item) {
        var a = document.createElement('a');
        a.className = 'suggest-item'; a.href = item.url; a.setAttribute('role', 'option');
        var icon = document.createElement('span'); icon.className = 'suggest-icon'; icon.textContent = item.icon;
        var name = document.createElement('strong'); name.textContent = item.name;
        var sub = document.createElement('small'); sub.textContent = item.sub || '';
        var text = document.createElement('span'); text.className = 'suggest-text'; text.appendChild(name); text.appendChild(sub);
        a.appendChild(icon); a.appendChild(text); box.appendChild(a);
      });
      box.classList.remove('hidden');
    }
    input.addEventListener('input', function () {
      var q = input.value.trim();
      window.clearTimeout(timer);
      if (q.length < 1) { lastQuery = ''; if (controller) controller.abort(); hide(); return; }
      timer = window.setTimeout(function () {
        if (q === lastQuery) return;
        lastQuery = q;
        if (controller) controller.abort();
        controller = window.AbortController ? new AbortController() : null;
        var opts = { headers: { Accept: 'application/json' } };
        if (controller) opts.signal = controller.signal;
        req('/search/suggest?q=' + encodeURIComponent(q), opts)
          .then(function (r) { if (!r.ok) { hide(); return null; } return r.json(); })
          .then(function (j) { if (j && input.value.trim() === q) render(j); })
          .catch(function () {});
      }, 140);
    });
    input.addEventListener('keydown', function (e) { if (e.key === 'Escape') hide(); });
    document.addEventListener('click', function (e) { if (!box.contains(e.target) && e.target !== input) hide(); });
    input.addEventListener('focus', function () { if (box.children.length) box.classList.remove('hidden'); });
  });

  // ---------- أي فورم POST يتنفذ فوراً من غير ريفرش ----------
  function swapMain(doc) {
    var nm = $('#main', doc), cm = $('#main');
    if (!nm || !cm) return false;
    // الرسائل تتحول لإشعارات عشان تظهر حتى لو المستخدم تحت في الصفحة
    $$('.flash', nm).forEach(function (f) { toast(f.textContent.trim(), f.classList.contains('flash-error') ? 'err' : 'ok'); });
    var fl = $('.flashes', nm); if (fl) fl.remove();
    var savedModes = {}; $$('input[name^="mode_"]:checked', cm).forEach(function (r) { savedModes[r.name] = r.value; });
    cm.innerHTML = nm.innerHTML;
    Object.keys(savedModes).forEach(function (n) {   // اختيار استلام/توصيل ما يضيعش لما تحدّث كمية
      var r = $('input[name="' + n + '"][value="' + savedModes[n] + '"]', cm); if (r && !r.disabled) r.checked = true;
    });
    labelTables(cm); enhancePw(cm); markImgs(cm); cartTotals();
    baseTitle = (doc.title || document.title).replace(/^\(\d+\)\s*/, '');
    document.title = baseTitle;
    var bp = $('.bell-pill'); if (bp && !bp.hidden) document.title = '(' + bp.textContent + ') ' + baseTitle;
    syncHeader(doc);
    return true;
  }

  document.addEventListener('submit', function (e) {
    var form = e.target, sub = e.submitter;
    var msg = (sub && sub.getAttribute('data-confirm')) || form.getAttribute('data-confirm');
    if (msg && !window.confirm(msg)) { e.preventDefault(); return; }
    if (e.defaultPrevented || form.hasAttribute('data-nolive') || (form.getAttribute('method') || '').toLowerCase() !== 'post') return;
    if (!window.fetch || !window.FormData || !window.DOMParser) return;
    var action = form.getAttribute('action') || location.pathname;

    if (form.classList.contains('like-form')) { e.preventDefault(); return like(form); }
    if (/\/cart\/add$/.test(action)) { e.preventDefault(); return cartAdd(form); }

    e.preventDefault();
    var data = sub ? new FormData(form, sub) : new FormData(form);
    var enc = form.getAttribute('enctype') === 'multipart/form-data';
    form.classList.add('busy');
    req(action, { method: 'POST', body: enc ? data : new URLSearchParams(data) }).then(function (r) {
      var here = location.pathname + location.search;
      var there = new URL(r.url).pathname + new URL(r.url).search;
      if (r.redirected && there !== here) { location.assign(r.url); return null; }  // انتقال لصفحة تانية (مثلاً الفاتورة)
      return r.text().then(function (t) { if (!swapMain(parse(t))) location.reload(); });
    }).catch(function () {
      toast('تعذر الاتصال. جرّب تاني.', 'err');
    }).then(function () { form.classList.remove('busy'); });
  });

  // ---------- لايك فوري (تفاؤلي) ----------
  function paintLike(pid, liked, count) {
    $$('.like-form[data-pid="' + pid + '"]').forEach(function (f) {
      var b = $('.like', f);
      b.classList.toggle('liked', liked); b.setAttribute('aria-pressed', liked ? 'true' : 'false');
      $('.heart', b).textContent = liked ? '♥' : '♡';
      if (count !== null) $('.cnt', b).textContent = count;
      b.classList.remove('pop'); void b.offsetWidth; if (liked) b.classList.add('pop');
    });
  }
  function like(form) {
    var pid = form.getAttribute('data-pid'), b = $('.like', form);
    if (form.dataset.pending) return;
    var was = b.classList.contains('liked'), cnt = parseInt($('.cnt', b).textContent, 10) || 0;
    paintLike(pid, !was, Math.max(0, cnt + (was ? -1 : 1)));  // يتغير في نفس اللحظة
    form.dataset.pending = '1';
    req(form.getAttribute('action'), { method: 'POST', body: new URLSearchParams(new FormData(form)), headers: { Accept: 'application/json' } })
      .then(function (r) { if (!r.ok) throw 0; return r.json(); })
      .then(function (j) { paintLike(pid, j.liked, j.likes); })      // القيمة الحقيقية من السيرفر
      .catch(function () { paintLike(pid, was, cnt); toast('معملش الإعجاب. جرّب تاني.', 'err'); })
      .then(function () { delete form.dataset.pending; });
  }

  // ---------- إضافة للسلة فورية ----------
  function cartAdd(form) {
    var qty = parseInt((form.querySelector('[name=qty]') || {}).value, 10) || 1;
    var pill = $('.cart-pill'); if (pill) setCart((parseInt(pill.textContent, 10) || 0) + qty);
    req(form.getAttribute('action'), { method: 'POST', body: new URLSearchParams(new FormData(form)), headers: { Accept: 'application/json' } })
      .then(function (r) { if (!r.ok) throw 0; return r.json(); })
      .then(function (j) { setCart(j.cart_count); toast(j.message, j.ok ? 'ok' : 'err'); })
      .catch(function () { if (pill) setCart(Math.max(0, (parseInt(pill.textContent, 10) || 0) - qty)); toast('معتضافش للسلة. جرّب تاني.', 'err'); });
  }

  // ---------- تحديث تلقائي للأقسام (أوردرات جديدة، حالة الطلب، طلبات الشحن...) ----------
  var POLL_MS = 45000, polling = false, fails = 0;  // احتياطي بس؛ الإشعارات هي اللي بتحدّث القوائم فوراً
  function jitter(ms) { return ms * (0.85 + Math.random() * 0.3); }  // عشان كل الأجهزة ماتسألش في نفس اللحظة
  var conn = navigator.connection || {};
  function slow() { return conn.saveData || /(^|-)2g$/.test(conn.effectiveType || ''); }  // نت بطيء/توفير بيانات
  function canPoll() { return !document.hidden && navigator.onLine !== false; }
  function refreshRegions() {
    var regions = $$('[data-region]');
    if (!regions.length || !canPoll() || polling) return;
    polling = true;
    req(location.href, { headers: { 'X-Poll': '1' } }).then(function (r) {
      if (r.redirected && /\/login/.test(r.url)) { location.assign(r.url); return null; }  // الجلسة انتهت
      if (!r.ok) return null;
      return r.text();
    }).then(function (t) {
      if (!t) return;
      var doc = parse(t), active = document.activeElement, changed = false;
      regions.forEach(function (el) {
        var n = $('[data-region="' + el.getAttribute('data-region') + '"]', doc);
        if (n && n.innerHTML !== el.innerHTML && !(active && el.contains(active) && /INPUT|TEXTAREA|SELECT/.test(active.tagName))) {
          el.innerHTML = n.innerHTML;   // لا يلمس حقل المستخدم وهو بيكتب فيه
          labelTables(el); markImgs(el); changed = true;
        }
      });
      syncHeader(doc);
      if (changed) ding();   // أي تغيير في القوائم (أوردر جديد، حالة، رصيد...) بيطلّع صوت
    }).then(function () { fails = 0; }, function () { fails++; }).then(function () { polling = false; });
  }
  (function loop() {  // فاصل متغيّر: يبطّئ مع الأخطاء والنت الضعيف
    setTimeout(function () { refreshRegions(); loop(); }, jitter(POLL_MS * (slow() ? 3 : 1) * Math.min(1 + fails, 6)));
  })();
  document.addEventListener('visibilitychange', function () { if (!document.hidden) refreshRegions(); });

  // ---------- الإشعارات: عدّاد الجرس + إشعار فوري + إشعار المتصفح ----------
  var bell = $('#bell');
  var baseTitle = document.title.replace(/^\(\d+\)\s*/, '');
  function setBell(n) {
    $$('.bell-pill').forEach(function (p) { p.textContent = n; p.hidden = !n; });
    document.title = (n ? '(' + n + ') ' : '') + baseTitle;
  }
  var pushOn = false, pollNotifNow = function () {};
  function browserNotify(n) {
    if (pushOn) return false;   // إشعار الجهاز (Push) بيغطي الحالة دي
    if (!document.hidden || !('Notification' in window) || Notification.permission !== 'granted') return false;
    try {
      var x = new Notification(n.title, { body: n.body || '', tag: 'atlob-' + n.id });
      x.onclick = function () { window.focus(); if (n.url) location.assign(n.url); x.close(); };
      return true;
    } catch (e) { return false; }
  }
  if (bell) {
    var last = parseInt(bell.getAttribute('data-last'), 10) || 0, busy = false, nfails = 0;
    var pollNotif = pollNotifNow = function () {
      if (busy || navigator.onLine === false) return; busy = true;
      req('/notifications/poll?after=' + last, { headers: { 'X-Poll': '1', Accept: 'application/json' } }).then(function (r) {
        if (r.status === 401) { location.assign('/blocked'); return null; }   // الحساب اتوقف/اتحظر: شاشة الإيقاف فوراً
        if (r.redirected && /\/login/.test(r.url)) { location.assign(r.url); return null; }
        return r.ok ? r.json() : null;
      }).then(function (j) {
        if (!j) return;
        setBell(j.unread); setChatPill(j.chats); checkRelease(j.rel);
        if (j.items.length) {
          var fresh = 0;
          j.items.forEach(function (n) {
            last = Math.max(last, n.id);
            if (n.url && n.url === location.pathname && $('#chat-room')) return;   // دردشة الصيدلية المفتوحة بتتحدّث وتصدر الصوت لوحدها
            fresh++; if (!browserNotify(n)) toast('🔔 ' + n.title, 'ok');
          });
          if (fresh) ding();   // صوت لأي إشعار جديد في البرنامج كله
          refreshRegions();  // القوائم تتحدّث فوراً مع وصول الإشعار
        }
      }).then(function () { nfails = 0; }, function () { nfails++; }).then(function () { busy = false; });
    };
    (function nloop() {   // أسرع وانت فاتح الصفحة (5ث)، وأبطأ في الخلفية، لكن الصوت بيفضل يشتغل
      var base = document.hidden ? 15000 : (slow() ? 12000 : 5000);
      setTimeout(function () { pollNotif(); nloop(); }, jitter(base * Math.min(1 + nfails, 6)));
    })();
    ['visibilitychange', 'focus', 'online', 'pageshow'].forEach(function (ev) {
      (ev === 'focus' || ev === 'pageshow' || ev === 'online' ? window : document).addEventListener(ev, function () { if (!document.hidden) pollNotif(); });
    });
    var push = $('#enable-push');
    if (push && 'Notification' in window && Notification.permission === 'default') push.classList.remove('hidden');
  }
  document.addEventListener('click', function (e) {
    if (e.target.id === 'enable-push' && 'Notification' in window) {
      Notification.requestPermission().then(function (p) { if (p === 'granted') { e.target.classList.add('hidden'); toast('تم تفعيل إشعارات المتصفح ✓'); } });
    }
  });

  // ---------- شحن الرصيد: إظهار الأرقام (event delegation عشان يفضل شغال بعد التحديث) ----------
  document.addEventListener('change', function (e) {
    var t = e.target;
    if (t.name === 'method' && t.closest('#topupform')) {
      var num = t.getAttribute('data-number');
      $('#paynumber').classList.remove('hidden');
      $('#paylabel').textContent = t.getAttribute('data-name');
      var v = $('#payvalue');
      v.textContent = num || 'غير متاح حالياً — اختار طريقة تانية';
      v.classList.toggle('num', !!num);
      $('#copynum').classList.toggle('hidden', !num);
    }
    if (t.id === 'proof' || t.id === 'pimage' || t.id === 'storeimage') {
      var f = t.files && t.files[0], prev = $(t.id === 'proof' ? '#proofprev' : (t.id === 'pimage' ? '#pimgprev' : '#storeimgprev'));
      if (!prev) return;
      if (!f) { prev.classList.add('hidden'); return; }
      if (f.size > 6 * 1024 * 1024) { toast('حجم الصورة أكبر من 6 ميجا.', 'err'); t.value = ''; return; }
      var fr = new FileReader();  // data: URL (مسموح في سياسة الحماية، عكس blob:)
      fr.onload = function () { prev.src = fr.result; prev.classList.remove('hidden'); };
      fr.readAsDataURL(f);
    }
    var reg = t.closest && t.closest('#regform');
    if (reg && (t.name === 'role' || t.name === 'store_type')) syncReg(reg);
  });
  document.addEventListener('click', function (e) {
    if (e.target.id === 'copynum' && navigator.clipboard) {
      navigator.clipboard.writeText($('#payvalue').textContent).then(function () { toast('تم النسخ ✓'); });
    }
  });
  document.addEventListener('focusin', function (e) { if (e.target.classList && e.target.classList.contains('selectall')) e.target.select(); });

  function syncReg(reg) {
    var role = $('input[name=role]:checked', reg), isStore = role && role.value === 'store';
    $('#storetype').classList.toggle('hidden', !isStore);
    var st = $('select[name=store_type]', reg), isRest = isStore && st && !!st.value;
    var sw = $('#servicewrap'); if (sw) { var other = isStore && st && st.value === 'other'; sw.classList.toggle('hidden', !other); var si = $('input', sw); if (si) si.required = !!other; }
    var terms = $('#storeterms'); if (terms) terms.classList.toggle('hidden', !isRest);  // الإقرار وطلب الأدمن (لكل أنواع المتاجر)
    var rb = $('#regbtn'); if (rb) rb.textContent = isRest ? 'إرسال طلب التسجيل للإدارة' : 'إنشاء الحساب';
    $('#namelabel').textContent = isStore ? 'اسم المتجر' : 'الاسم';
  }
  var reg = $('#regform'); if (reg) syncReg(reg);


  // ---------- إصدار جديد: لوحة «حدّث الآن» لو فيه تحديث أحدث من الصفحة المفتوحة ----------
  var relBanner = null;
  function checkRelease(rel) {
    var mine = parseInt(document.body.getAttribute('data-rel'), 10) || 0;
    if (!rel || !rel.id || rel.id <= mine || relBanner) return;
    relBanner = document.createElement('div'); relBanner.className = 'push-banner rel-banner'; relBanner.setAttribute('role', 'alert');
    var p = document.createElement('p'), b = document.createElement('button'), later = document.createElement('button'), box = document.createElement('div');
    p.innerHTML = '🆕 <strong>تحديث جديد متاح</strong>' + (rel.version ? ' (' + rel.version.replace(/[<>&]/g, '') + ')' : '') + (rel.notes ? ': ' : '');
    if (rel.notes) p.appendChild(document.createTextNode(rel.notes));
    b.type = 'button'; b.className = 'btn btn-sm'; b.textContent = 'حدّث الآن';
    later.type = 'button'; later.className = 'btn btn-sm btn-ghost'; later.textContent = 'بعدين';
    box.className = 'pb-actions'; box.appendChild(b); box.appendChild(later);
    relBanner.appendChild(p); relBanner.appendChild(box); document.body.appendChild(relBanner);
    ding();
    b.addEventListener('click', function () {
      b.disabled = true; b.textContent = 'جاري التحديث…';
      var go = function () { location.reload(); };
      if ('serviceWorker' in navigator) navigator.serviceWorker.getRegistration().then(function (r) { return r && r.update(); }).then(go, go); else go();
    });
    later.addEventListener('click', function () { relBanner.remove(); });
  }

  // ---------- صوت الإشعارات (WebAudio: من غير ملفات صوت) ----------
  var audioCtx = null, muted = false;
  try { muted = localStorage.getItem('atlob-mute') === '1'; } catch (e) {}
  function unlockAudio() {
    try {
      var AC = window.AudioContext || window.webkitAudioContext; if (!AC) return;
      if (!audioCtx) audioCtx = new AC();
      if (audioCtx.state === 'suspended') audioCtx.resume();
    } catch (e) {}
  }
  var unlockBtn = null;
  function showUnlock() {   // المتصفح بيمنع الصوت لحد أول لمسة: نطلب منه يفعّله بضغطة
    if (muted || unlockBtn || !$('#snd') || $('.push-banner')) return;
    unlockBtn = document.createElement('button');
    unlockBtn.type = 'button'; unlockBtn.className = 'snd-unlock'; unlockBtn.textContent = '🔊';
    unlockBtn.title = 'اضغط لتفعيل صوت الإشعارات'; unlockBtn.setAttribute('aria-label', unlockBtn.title);
    setTimeout(hideUnlock, 8000);   // أيقونة صغيرة بتختفي لوحدها؛ أي لمسة في الصفحة بتفعّل الصوت أصلاً
    unlockBtn.addEventListener('click', function () { unlockAudio(); setTimeout(function () { lastDing = 0; ding(); }, 80); hideUnlock(); });
    document.body.appendChild(unlockBtn);
  }
  function hideUnlock() { if (unlockBtn) { unlockBtn.remove(); unlockBtn = null; } }
  ['pointerdown', 'keydown', 'touchstart', 'click'].forEach(function (ev) {
    document.addEventListener(ev, function () { unlockAudio(); if (audioCtx && audioCtx.state === 'running') hideUnlock(); }, { passive: true });
  });
  document.addEventListener('visibilitychange', function () { if (!document.hidden && audioCtx && audioCtx.state !== 'running') { try { audioCtx.resume(); } catch (e) {} } });
  setTimeout(function () { if (!muted && $('#snd') && !(audioCtx && audioCtx.state === 'running')) showUnlock(); }, 1200);
  var lastDing = 0;
  function ding() {
    var now = Date.now(); if (now - lastDing < 800) return; lastDing = now;   // ما يتكررش لو جه أكتر من تغيير مع بعض
    if (muted) return;
    try { if (navigator.vibrate) navigator.vibrate([60, 40, 60]); } catch (e) {}
    if (!audioCtx) { showUnlock(); return; }
    if (audioCtx.state === 'suspended' || audioCtx.state === 'interrupted') { try { audioCtx.resume(); } catch (e) {} }
    if (audioCtx.state !== 'running') { showUnlock(); return; }
    try {
      var t = audioCtx.currentTime;
      [[880, 0], [1318.5, 0.11]].forEach(function (n) {   // نغمتين قصيرتين لطاف
        var o = audioCtx.createOscillator(), g = audioCtx.createGain();
        o.type = 'sine'; o.frequency.value = n[0];
        g.gain.setValueAtTime(0.0001, t + n[1]);
        g.gain.exponentialRampToValueAtTime(0.18, t + n[1] + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, t + n[1] + 0.28);
        o.connect(g); g.connect(audioCtx.destination);
        o.start(t + n[1]); o.stop(t + n[1] + 0.3);
      });
    } catch (e) {}
  }
  function paintSnd() {   // زرار الصوت موجود في الهيدر (كمبيوتر) وفي قايمة «المزيد» (موبايل)
    $$('.snd').forEach(function (b) {
      var icon = muted ? '🔕' : '🔔';
      b.textContent = b.classList.contains('acct-btn') ? icon + (muted ? ' الصوت مقفول' : ' الصوت شغال') : icon;
      b.setAttribute('aria-pressed', muted ? 'true' : 'false'); b.title = muted ? 'الصوت مقفول' : 'الصوت شغال';
    });
  }
  paintSnd();
  document.addEventListener('click', function (e) {
    if (!(e.target.closest && e.target.closest('.snd'))) return;
    muted = !muted; try { localStorage.setItem('atlob-mute', muted ? '1' : '0'); } catch (err) {}
    paintSnd(); if (!muted) { unlockAudio(); setTimeout(ding, 60); }
  });
  function setChatPill(n) { if (typeof n !== 'number') return; $$('.chat-pill').forEach(function (p) { p.textContent = n; p.hidden = !n; }); }

  // ---------- تصغير الصور قبل الرفع (رفع أسرع على النت الضعيف) ----------
  function shrink(file, maxSide) {
    return new Promise(function (resolve) {
      if (!file || !/^image\/(jpeg|png|webp)$/.test(file.type) || file.size < 180 * 1024 || !window.createImageBitmap || !window.HTMLCanvasElement) return resolve(file);
      createImageBitmap(file).then(function (bmp) {
        var k = Math.min(1, maxSide / Math.max(bmp.width, bmp.height)), c = document.createElement('canvas');
        c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
        c.getContext('2d').drawImage(bmp, 0, 0, c.width, c.height);
        c.toBlob(function (b) { resolve(b && b.size < file.size ? new File([b], 'photo.jpg', { type: 'image/jpeg' }) : file); }, 'image/jpeg', 0.8);
      }).catch(function () { resolve(file); });
    });
  }

  // ---------- غرفة الدردشة ----------
  onPage(function chatRoom() {
    var room = $('#chat-room'); if (!room) return;
    var cid = room.getAttribute('data-cid'), rev = parseInt(room.getAttribute('data-rev'), 10) || 0;
    var box = $('#chat-msgs'), busy = false, fails = 0, timer = null;
    function toBottom() { box.scrollTop = box.scrollHeight; window.scrollTo(0, document.body.scrollHeight); }
    function nearBottom() { return box.scrollHeight - box.scrollTop - box.clientHeight < 140; }
    toBottom(); markImgs(box);
    box.addEventListener('load', function () { if (stick) toBottom(); }, true);   // الصور اللي بتتحمّل ما تشدّش الشاشة
    var stick = true;
    box.addEventListener('scroll', function () { stick = nearBottom(); }, { passive: true });

    function poll() {
      if (busy || !canPoll() || !room.isConnected) return Promise.resolve();
      busy = true;
      return req('/chat/' + cid + '/poll?rev=' + rev, { headers: { Accept: 'application/json' } }).then(function (r) {
        if (r.status === 401) { location.assign('/blocked'); return null; }
        if (r.redirected && /\/login/.test(r.url)) { location.assign(r.url); return null; }
        if (r.status === 404) { location.assign('/chats'); return null; }
        return r.ok ? r.json() : null;
      }).then(function (j) {
        if (!j) { fails++; return; }
        fails = 0;
        if (j.same) return;
        var keep = stick;
        box.innerHTML = j.html; markImgs(box); rev = j.rev;
        if (keep) toBottom();
        if (j.incoming) ding();    // صوت لرسالة جديدة من الطرف التاني
        setChatPill(0);
      }).catch(function () { fails++; }).then(function () { busy = false; });
    }
    function schedule() {
      if (!room.isConnected) return;   // أسرع وانت فاتح الدردشة، وبيبطّأ مع الأخطاء والنت الضعيف
      var base = document.hidden ? 15000 : (slow() ? 6000 : 2500);
      timer = setTimeout(function () { poll().then(schedule); }, jitter(base * Math.min(1 + fails, 6)));
    }
    schedule();
    document.addEventListener('visibilitychange', function () { if (!document.hidden) poll(); });

    // إرسال بدون ريفرش: النص والصور والفواتير
    function submitChat(form, fileName) {
      if (form.dataset.sending) return;
      var btn = $('button[type=submit]', form), fd = new FormData(form);
      var file = fd.get(fileName), maxSide = form.id === 'inv-panel' ? 1100 : 900;
      form.dataset.sending = '1'; if (btn) btn.disabled = true; form.classList.add('busy');
      (file && file.size ? shrink(file, maxSide).then(function (f) { fd.set(fileName, f, f.name || 'photo.jpg'); }) : Promise.resolve())
        .then(function () { return req(form.getAttribute('action'), { method: 'POST', body: fd, headers: { Accept: 'application/json' } }); })
        .then(function (r) { return r.json().catch(function () { return { ok: false, message: 'حصلت مشكلة. جرّب تاني.' }; }); })
        .then(function (j) {
          if (j.message) toast(j.message, j.ok ? 'ok' : 'err');
          if (j.ok) { form.reset(); clearChip(); if (form.id === 'inv-panel') $('#inv-panel').classList.add('hidden'); stick = true; return poll().then(toBottom); }
        })
        .catch(function () { toast('تعذر الاتصال. جرّب تاني.', 'err'); })
        .then(function () { delete form.dataset.sending; if (btn) btn.disabled = false; form.classList.remove('busy'); autoGrow(); });
    }
    var sendForm = $('#chat-send'), body = $('#chat-body'), file = $('#chat-file'), chip = $('#attach-chip');
    function clearChip() { if (chip) { chip.classList.add('hidden'); $('span', chip).textContent = ''; } }
    function autoGrow() { if (body) { body.style.height = 'auto'; body.style.height = Math.min(body.scrollHeight, 140) + 'px'; } }
    if (body) body.addEventListener('input', autoGrow);
    if (body) body.addEventListener('keydown', function (e) {   // Enter يبعت على الكمبيوتر، وShift+Enter سطر جديد
      if (e.key === 'Enter' && !e.shiftKey && !('ontouchstart' in window)) { e.preventDefault(); if (sendForm.requestSubmit) sendForm.requestSubmit(); }
    });
    if (file) file.addEventListener('change', function () {
      if (file.files[0]) { $('span', chip).textContent = '📷 ' + file.files[0].name; chip.classList.remove('hidden'); } else clearChip();
    });
    if (chip) $('button', chip).addEventListener('click', function () { if (file) file.value = ''; clearChip(); });
    sendForm.addEventListener('submit', function (e) {
      e.preventDefault();
      if (!(body.value.trim() || (file && file.files[0]))) return;
      submitChat(sendForm, 'image');
    });
    var inv = $('#inv-panel');
    if (inv) {
      $('#inv-open').addEventListener('click', function () { inv.classList.toggle('hidden'); if (!inv.classList.contains('hidden')) { $('input[name=amount]', inv).focus(); inv.scrollIntoView({ block: 'nearest' }); } });
      $('#inv-close').addEventListener('click', function () { inv.classList.add('hidden'); });
      inv.addEventListener('submit', function (e) { e.preventDefault(); submitChat(inv, 'image'); });
    }
    // تأكيد/رفض/إلغاء فاتورة + رسائل أقدم (event delegation عشان الرسائل بتتبدّل)
    box.addEventListener('submit', function (e) {
      var f = e.target; if (!f.classList.contains('inv-form')) return;
      e.preventDefault();
      var msg = f.getAttribute('data-confirm'); if (msg && !window.confirm(msg)) return;
      if (f.dataset.sending) return; f.dataset.sending = '1'; f.classList.add('busy');
      req(f.getAttribute('action'), { method: 'POST', body: new URLSearchParams(new FormData(f)), headers: { Accept: 'application/json' } })
        .then(function (r) { return r.json().catch(function () { return { ok: false, message: 'حصلت مشكلة. جرّب تاني.' }; }); })
        .then(function (j) { toast(j.message, j.ok ? 'ok' : 'err'); return poll(); })
        .catch(function () { toast('تعذر الاتصال. جرّب تاني.', 'err'); })
        .then(function () { delete f.dataset.sending; f.classList.remove('busy'); });
    });
    box.addEventListener('click', function (e) {
      var b = e.target.closest ? e.target.closest('.older') : null; if (!b) return;
      b.disabled = true;
      req('/chat/' + cid + '/older?before=' + b.getAttribute('data-before'), { headers: { Accept: 'application/json' } })
        .then(function (r) { return r.json(); }).then(function (j) {
          var h = box.scrollHeight; b.remove();
          box.insertAdjacentHTML('afterbegin', j.html); markImgs(box); box.scrollTop += box.scrollHeight - h;
        }).catch(function () { b.disabled = false; toast('تعذر تحميل الرسائل الأقدم.', 'err'); });
    });
  });


  // ---------- السلة: استلام / توصيل بيحدّث الإجمالي لحظياً ----------
  function money(p) { return Math.floor(p / 100).toLocaleString('en-US') + '.' + ('0' + (p % 100)).slice(-2) + ' ج.م'; }
  function cartTotals() {
    var form = $('#checkout'); if (!form) return;
    var grand = 0, anyDelivery = false;
    $$('.cart-group').forEach(function (sec) {
      var r = $('input[type=radio]:checked', sec), del = r && r.value === 'delivery';
      var fee = del ? (parseInt(sec.getAttribute('data-dfee'), 10) || 0) : 0, tot = (parseInt(sec.getAttribute('data-sub'), 10) || 0) + fee;
      $('.dv', sec).textContent = money(fee); $('.gt', sec).textContent = money(tot);
      var pa = $('.pickaddr', sec); if (pa) pa.classList.toggle('hidden', del);
      grand += tot; if (del) anyDelivery = true;
    });
    $('#grand').textContent = money(grand);
    var aw = $('#addrwrap'); if (aw) { aw.classList.toggle('hidden', !anyDelivery); var ai = $('input', aw); if (ai) ai.required = anyDelivery; }
    var low = grand > (parseInt(form.getAttribute('data-balance'), 10) || 0);
    $('#lowbal').classList.toggle('hidden', !low); $('#paybtn').classList.toggle('hidden', low);
  }
  document.addEventListener('change', function (e) { if (e.target.name && e.target.name.indexOf('mode_') === 0) cartTotals(); });
  cartTotals();


  // ---------- طلب السحب: سحب كل الرصيد + الرصيد المتبقي لحظياً ----------
  onPage(function withdrawForm() {
    var amt = $('#wd-amount'), balEl = $('#wd-balance'); if (!amt || !balEl) return;
    var bal = parseInt(balEl.getAttribute('data-balance'), 10) || 0, after = $('#wd-after'), all = $('#wd-all');
    function num(v) { return parseFloat(String(v).replace(/[٠-٩]/g, function (d) { return AR_DIGITS.indexOf(d); }).replace(/,/g, '').replace('٫', '.')); }
    function upd() {
      var v = num(amt.value);
      if (!isFinite(v) || v <= 0) { after.innerHTML = 'الأدمن هيشوف رصيدك الفعلي <strong>' + money(bal) + '</strong> مع طلب السحب.'; return; }
      var left = bal - Math.round(v * 100);
      after.innerHTML = left < 0 ? '<span class="bal-low">المبلغ أكبر من رصيدك (' + money(bal) + ').</span>' : 'هيفضل في محفظتك: <strong>' + money(left) + '</strong>';
    }
    amt.addEventListener('input', upd);
    if (all) all.addEventListener('click', function () { amt.value = (bal / 100).toFixed(2).replace(/\.00$/, ''); upd(); amt.focus(); });
  });


  // ---------- إشعارات الجهاز (Web Push): بتوصل حتى لو الموقع أو المتصفح مقفول ----------
  (function pushSetup() {
    var bell = $('#bell'); if (!bell) return;   // مش مسجّل دخول
    var uid = bell.getAttribute('data-uid') || '0';
    var supported = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window && window.isSecureContext;
    var ua = navigator.userAgent || '';
    var ios = /iPad|iPhone|iPod/.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
    var standalone = (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches) || navigator.standalone;
    var banner = null;
    function csrf() { var m = $('meta[name=csrf-token]'); return m ? m.content : ''; }
    function post(url, body, extra) {
      return req(url, Object.assign({ method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf(), Accept: 'application/json' }, body: JSON.stringify(body || {}) }, extra || {}));
    }
    function b64(str) {
      var pad = '='.repeat((4 - str.length % 4) % 4), raw = atob((str + pad).replace(/-/g, '+').replace(/_/g, '/')), a = new Uint8Array(raw.length);
      for (var i = 0; i < raw.length; i++) a[i] = raw.charCodeAt(i);
      return a;
    }
    function hide() { if (banner) { banner.remove(); banner = null; } }
    function show(html, actions) {
      if (banner || sessionStorageGet('atlob-pushno') === '1') return;
      banner = document.createElement('div'); banner.className = 'push-banner'; banner.setAttribute('role', 'dialog');
      banner.innerHTML = '<p>' + html + '</p><div class="pb-actions"></div>';
      actions.forEach(function (a) {
        var b = document.createElement('button'); b.type = 'button'; b.className = 'btn btn-sm' + (a.ghost ? ' btn-ghost' : ''); b.textContent = a.text;
        b.addEventListener('click', a.fn); $('.pb-actions', banner).appendChild(b);
      });
      document.body.appendChild(banner);
    }
    function sessionStorageGet(k) { try { return sessionStorage.getItem(k); } catch (e) { return null; } }
    function sessionStorageSet(k, v) { try { sessionStorage.setItem(k, v); } catch (e) {} }

    function getSub() {
      return navigator.serviceWorker.ready.then(function (reg) {
        return reg.pushManager.getSubscription().then(function (sub) {
          if (sub) return sub;
          return req('/push/key', { headers: { Accept: 'application/json' } }).then(function (r) { return r.json(); }).then(function (j) {
            return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64(j.key) });
          });
        });
      });
    }
    function sync(sub, test) {
      return post('/push/subscribe', sub.toJSON()).then(function (r) { return r.json(); }).then(function (j) {
        if (j.ok) { pushOn = true; sessionStorageSet('atlob-push-' + uid, '1'); if (test) post('/push/test'); }
        return j;
      });
    }
    function enable() {
      var go = function (perm) {
        if (perm !== 'granted') { toast('الإشعارات متمنوعة. فعّلها من إعدادات المتصفح للموقع ده.', 'err'); hide(); return; }
        getSub().then(function (sub) { return sync(sub, true); }).then(function (j) {
          if (j && j.ok) { toast('تم تفعيل إشعارات الجهاز ✓', 'ok'); hide(); unlockAudio(); setTimeout(ding, 120); }
          else toast('تعذر تفعيل الإشعارات. جرّب تاني.', 'err');
        }).catch(function () { toast('المتصفح ده مش بيدعم الإشعارات أو اتمنعت.', 'err'); });
      };
      try {
        var pr = Notification.requestPermission(go);   // سفاري القديم بيستخدم callback
        if (pr && pr.then) pr.then(go);
      } catch (e) { toast('تعذر طلب إذن الإشعارات.', 'err'); }
    }

    if (!supported) {
      // آيفون: الإشعارات بتشتغل بس لو الموقع متضاف للشاشة الرئيسية
      if (ios && !standalone && window.isSecureContext) {
        show('📲 <strong>عشان الإشعارات تشتغل على الآيفون:</strong> افتح الموقع من Safari ← اضغط زرار المشاركة ← «إضافة إلى الشاشة الرئيسية» ← افتحه من الأيقونة وفعّل الإشعارات.',
             [{ text: 'تمام', fn: function () { sessionStorageSet('atlob-pushno', '1'); hide(); } }]);
      }
      return;
    }
    // رسالة من الـ Service Worker لما يوصل Push والصفحة مفتوحة: صوت + تحديث فوري
    navigator.serviceWorker.addEventListener('message', function (e) {
      if (e.data && e.data.type === 'push') { ding(); pollNotifNow(); }
    });
    // تسجيل الخروج: نلغي اشتراك الجهاز عشان إشعارات الحساب ده ما تظهرش لمستخدم تاني على نفس الجهاز
    document.addEventListener('submit', function (e) {
      var f = e.target;
      if (!f || !f.getAttribute || !/\/logout$/.test(f.getAttribute('action') || '')) return;
      navigator.serviceWorker.ready.then(function (reg) { return reg.pushManager.getSubscription(); }).then(function (sub) {
        if (sub) post('/push/unsubscribe', { endpoint: sub.endpoint }, { keepalive: true });
      }).catch(function () {});
    }, true);

    var perm = Notification.permission;
    if (perm === 'granted') {
      if (sessionStorageGet('atlob-push-' + uid) === '1') { pushOn = true; return; }
      getSub().then(function (sub) { return sync(sub, false); }).catch(function () {});
    } else if (perm === 'default') {
      setTimeout(function () {
        show('🔔 <strong>فعّل إشعارات الجهاز:</strong> هتوصلك رسايل المطاعم والطلبات الجديدة باسم المرسل ونص رسالته وبصوت، حتى لو الموقع مقفول.',
             [{ text: 'فعّل الإشعارات', fn: enable }, { text: 'مش دلوقتي', ghost: true, fn: function () { sessionStorageSet('atlob-pushno', '1'); hide(); } }]);
      }, 1500);
    }
  })();


  // ---------- تكبير الصور بالضغط (منتجات + صفحات المنيو بسهم تالي/سابق وسحب) ----------
  (function lightbox() {
    var box = null, lastFocus = null, list = [], idx = 0, im = null, cap = null, x0 = null;
    function close() {
      if (!box) return;
      box.remove(); box = null; document.body.classList.remove('lb-open');
      if (lastFocus && lastFocus.focus) { try { lastFocus.focus(); } catch (e) {} }
    }
    function show(i) {
      idx = (i + list.length) % list.length;
      var el = list[idx];
      im.classList.remove('ld'); im.alt = el.getAttribute('data-alt') || ''; im.src = el.getAttribute('data-zoom');
      cap.textContent = (el.getAttribute('data-alt') || '') + (list.length > 1 ? '  (' + (idx + 1) + '/' + list.length + ')' : '');
      box.setAttribute('aria-label', im.alt || 'صورة');
    }
    function open(el) {
      close(); lastFocus = document.activeElement;
      var g = el.getAttribute('data-group');
      list = g ? $$('[data-zoom][data-group="' + g + '"]') : [el];
      box = document.createElement('div'); box.className = 'lightbox'; box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true');
      var fig = document.createElement('figure'), x = document.createElement('button');
      im = document.createElement('img'); im.decoding = 'async'; cap = document.createElement('figcaption');
      x.type = 'button'; x.className = 'lb-close'; x.textContent = '✕'; x.setAttribute('aria-label', 'إغلاق');
      fig.appendChild(im); fig.appendChild(cap); box.appendChild(fig); box.appendChild(x);
      if (list.length > 1) {
        [['lb-prev', '›', 'السابق', -1], ['lb-next', '‹', 'التالي', 1]].forEach(function (d) {
          var b = document.createElement('button'); b.type = 'button'; b.className = 'lb-nav ' + d[0]; b.textContent = d[1]; b.setAttribute('aria-label', d[2]);
          b.addEventListener('click', function (e) { e.stopPropagation(); show(idx + d[3]); }); box.appendChild(b);
        });
      }
      box.addEventListener('click', function (e) { if (e.target !== im && !(e.target.classList && e.target.classList.contains('lb-nav'))) close(); });
      box.addEventListener('touchstart', function (e) { x0 = e.touches[0].clientX; }, { passive: true });
      box.addEventListener('touchend', function (e) {   // سحب يمين/شمال بيقلّب الصفحات
        if (x0 === null || list.length < 2) return;
        var dx = e.changedTouches[0].clientX - x0; x0 = null;
        if (Math.abs(dx) > 60) show(idx + (dx < 0 ? 1 : -1));
      }, { passive: true });
      document.body.appendChild(box); document.body.classList.add('lb-open'); x.focus();
      show(list.indexOf(el));
    }
    document.addEventListener('click', function (e) {
      var t = e.target.closest ? e.target.closest('[data-zoom]') : null;
      if (t) { e.preventDefault(); open(t); }
    });
    document.addEventListener('keydown', function (e) {
      if (box) {
        if (e.key === 'Escape') close();
        else if (e.key === 'ArrowLeft') show(idx + 1);    // اتجاه عربي: الشمال = التالي
        else if (e.key === 'ArrowRight') show(idx - 1);
      } else if ((e.key === 'Enter' || e.key === ' ') && e.target && e.target.hasAttribute && e.target.hasAttribute('data-zoom')) {
        e.preventDefault(); open(e.target);
      }
    });
  })();


  // ---------- رسالة الأدمن: خانة الرقم بتظهر لما يختار «حساب محدد» ----------
  onPage(function broadcastForm() {
    var sel = $('select[name=audience]'), wrap = $('#onewrap'); if (!sel || !wrap) return;
    function upd() { var one = sel.value === 'one'; wrap.classList.toggle('hidden', !one); var i = $('input', wrap); if (i) i.required = one; }
    sel.addEventListener('change', upd); upd();
  });


  // ---------- شاشة الإيقاف: عدّاد تنازلي لانتهاء الإيقاف ----------
  (function blockedCountdown() {
    var el = $('.b-count'); if (!el) return;
    var end = Date.now() + (parseInt(el.getAttribute('data-secs'), 10) || 0) * 1000, box = $('.blocked');
    function fmt(ms) {
      var t = Math.max(0, Math.floor(ms / 1000)), h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), s = t % 60;
      return (h ? h + ' ساعة و ' : '') + (h || m ? m + ' دقيقة و ' : '') + s + ' ثانية';
    }
    function tick() {
      var left = end - Date.now();
      if (left <= 0) { el.textContent = 'انتهى الإيقاف ✓ تقدر تسجّل دخول دلوقتي'; if (box) box.classList.add('done'); clearInterval(iv); return; }
      el.textContent = 'باقي ' + fmt(left);
    }
    var iv = setInterval(tick, 1000); tick();
  })();


  // ---------- تنقّل سلس: تحميل مسبق عند اللمس + تبديل المحتوى من غير إعادة تحميل الصفحة ----------
  (function softNav() {
    if (!window.fetch || !window.DOMParser || !window.history || !history.pushState) return;
    var cache = {}, seq = 0, bar = null, FRESH = 8000;
    var FULL = /^\/(logout|login|register|forgot|reset|blocked|static|media|manifest|sw\.js|agreement|healthz)/;   // دي تحميل كامل
    var NOPREFETCH = /^\/(chat\/|notifications|order\/)/;   // فتحها بيعلّم الرسائل «اتقرت»: مانحمّلهاش مقدماً
    function eligible(a) {
      if (!a || !a.getAttribute('href') || a.target || a.hasAttribute('download') || a.hasAttribute('data-nolive') || a.hasAttribute('data-zoom')) return false;
      if (a.origin !== location.origin || FULL.test(a.pathname)) return false;
      if (a.hash && a.pathname === location.pathname && a.search === location.search) return false;
      return true;
    }
    function fetchPage(url) {
      return req(url, { headers: { Accept: 'text/html' } }).then(function (r) {
        if (!r.ok || (r.headers.get('content-type') || '').indexOf('text/html') < 0) throw new Error('nav');
        return r.text().then(function (t) { return { t: t, url: r.url }; });
      });
    }
    function prefetch(a) {
      if (slow() || !eligible(a) || NOPREFETCH.test(a.pathname)) return;
      var url = a.href, c = cache[url];
      if (url === location.href || (c && Date.now() - c.at < FRESH)) return;
      cache[url] = { at: Date.now(), p: fetchPage(url) };
      cache[url].p.catch(function () { delete cache[url]; });
    }
    function progress(on) {
      if (on && !bar) { bar = document.createElement('div'); bar.className = 'nav-progress'; document.body.appendChild(bar); }
      else if (!on && bar) { bar.remove(); bar = null; }
    }
    function sameShell(doc) {   // لو شكل الهيكل أو المستخدم أو نسخة الملفات اتغيرت: تحميل كامل
      function sig(d) {
        var b = $('#bell', d), sc = $('script[src]', d), css = $('link[rel=stylesheet]', d);
        return [!!$('.admin-shell', d), !!$('.tabbar', d), b ? b.getAttribute('data-uid') : '', sc ? sc.getAttribute('src') : '', css ? css.getAttribute('href') : ''].join('|');
      }
      return !!$('#main', doc) && sig(doc) === sig(document);
    }
    function go(url, push) {
      var my = ++seq, c = cache[url];
      var p = c && Date.now() - c.at < FRESH ? c.p : fetchPage(url);
      delete cache[url];
      var slowTimer = setTimeout(function () { progress(true); }, 120);   // الشريط بيظهر بس لو التحميل طوّل
      p.then(function (res) {
        if (my !== seq) return;
        var doc = parse(res.t);
        if (!sameShell(doc)) { location.assign(url); return; }
        var apply = function () {
          if (push) history.pushState({ soft: 1 }, '', res.url);
          swapMain(doc);
          if (push) window.scrollTo(0, 0);
          pageInits.forEach(function (fn) { try { fn(); } catch (e) { } });
        };
        if (document.startViewTransition && !slow()) document.startViewTransition(apply); else apply();
      }).catch(function () { if (my === seq) location.assign(url); })
        .then(function () { clearTimeout(slowTimer); if (my === seq) progress(false); });
    }
    ['pointerover', 'touchstart'].forEach(function (ev) {
      document.addEventListener(ev, function (e) { var a = e.target.closest && e.target.closest('a'); if (a) prefetch(a); }, { passive: true });
    });
    document.addEventListener('click', function (e) {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      var a = e.target.closest && e.target.closest('a'); if (!a || !eligible(a)) return;
      e.preventDefault(); go(a.href, true);
    });
    document.addEventListener('submit', function (e) {   // البحث والفلاتر (GET) بنفس السلاسة
      var f = e.target; if (e.defaultPrevented || f.hasAttribute('data-nolive') || (f.getAttribute('method') || 'get').toLowerCase() !== 'get') return;
      var u = new URL(f.getAttribute('action') || location.pathname, location.href);
      if (u.origin !== location.origin || FULL.test(u.pathname)) return;
      u.search = new URLSearchParams(new FormData(f)).toString();
      e.preventDefault(); go(u.href, true);
    });
    var lastPath = location.pathname + location.search;
    var origPush = history.pushState.bind(history);
    window.addEventListener('popstate', function () {
      var now = location.pathname + location.search;
      if (now === lastPath) return;   // تغيير الـ # بس
      go(location.href, false);
    });
    history.pushState = function (st, t, url) { origPush(st, t, url); lastPath = location.pathname + location.search; };
    window.addEventListener('popstate', function () { lastPath = location.pathname + location.search; });
  })();

})();
