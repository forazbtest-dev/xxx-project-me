"""صفحات المتجر (مطعم / صيدلية / سوبر ماركت): الطلبات، المحفظة، المنتجات، العروض."""
from datetime import datetime, timedelta, timezone

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import cache
from .. import security as sec
from .. import wallet
from ..config import CHAT_STORE_TYPES, MAX_DELIVERY_FEE, OWNER_NATIONAL_ID, MAX_PRICE, MAX_WITHDRAW, MIN_WITHDRAW
from ..db import get_db, tx
from ..notify import notify, notify_admins
from ..uploads import UploadError, delete_image, save_image
from ..utils import (CATEGORY_MAP, PAYMENT_MAP, clean_text, fmt_money, norm_digits, now_str, parse_money)

bp = Blueprint("store", __name__, url_prefix="/store")
store_only = sec.login_required("store")


@bp.route("/")
@store_only
def dashboard():
    db = get_db()
    sid = g.user["id"]
    stats = {
        "pending": db.execute("SELECT COUNT(*) FROM orders WHERE store_id=? AND status='pending'", (sid,)).fetchone()[0],
        "active": db.execute("SELECT COUNT(*) FROM orders WHERE store_id=? AND status='accepted'", (sid,)).fetchone()[0],
        "products": db.execute("SELECT COUNT(*) FROM products WHERE store_id=? AND is_active=1", (sid,)).fetchone()[0],
        "rating": db.execute("SELECT COALESCE(AVG(stars),0), COUNT(*) FROM ratings WHERE store_id=?", (sid,)).fetchone(),
    }
    stats["unread_chats"] = db.execute("SELECT COUNT(*) FROM chats WHERE store_id=? AND last_msg_id > store_read", (sid,)).fetchone()[0]
    return render_template("store/dashboard.html", stats=stats)


MAX_MENU_IMAGES = 12


@bp.route("/menu-images", methods=["GET", "POST"])
@store_only
def menu_images():
    """منيو بالصور: المتجر (أي نوع) بيرفع صفحات منيوه وبتتعرض للعملاء في صفحته."""
    db = get_db()
    uid = g.user["id"]
    if request.method == "POST":
        files = [f for f in request.files.getlist("images") if f and f.filename][:MAX_MENU_IMAGES]
        have = db.execute("SELECT COUNT(*) FROM menu_images WHERE store_id=?", (uid,)).fetchone()[0]
        caption = clean_text(request.form.get("caption"), 60)
        if not files:
            flash("اختار صورة منيو واحدة على الأقل.", "error")
        elif have + len(files) > MAX_MENU_IMAGES:
            flash(f"أقصى عدد صور للمنيو {MAX_MENU_IMAGES} (عندك {have}). امسح صور قديمة الأول.", "error")
        elif sec.action_limiter.blocked(("menu-up", uid)):
            flash("استنى شوية وحاول تاني.", "error")
        else:
            sec.action_limiter.hit(("menu-up", uid))
            saved, errors = [], 0
            for f in files:
                try:
                    name, _ = save_image(f, "menus", 1600, 78)
                    saved.append(name)
                except UploadError:
                    errors += 1
            if saved:
                try:
                    with tx(db):
                        db.executemany("INSERT INTO menu_images (store_id, image, caption) VALUES (?,?,?)", [(uid, n, caption) for n in saved])
                except Exception:
                    for n in saved:
                        delete_image("menus", n)
                    raise
            cache.bump("stores")
            if saved:
                flash(f"تم رفع {len(saved)} صورة للمنيو ✓" + (f" (وفيه {errors} صورة مرفوضة)" if errors else ""), "ok")
            else:
                flash("الصور دي مش صالحة (المسموح JPG / PNG / WEBP لحد 6 ميجا).", "error")
        return redirect(url_for("store.menu_images"))
    rows = db.execute("SELECT * FROM menu_images WHERE store_id=? ORDER BY id", (uid,)).fetchall()
    return render_template("store/menu_images.html", rows=rows, max_images=MAX_MENU_IMAGES)


@bp.route("/menu-images/<int:mid>/delete", methods=["POST"])
@store_only
def delete_menu_image(mid):
    db = get_db()
    with tx(db):
        row = db.execute("SELECT image FROM menu_images WHERE id=? AND store_id=?", (mid, g.user["id"])).fetchone()
        if not row:
            abort(404)
        db.execute("DELETE FROM menu_images WHERE id=?", (mid,))
    delete_image("menus", row["image"])
    cache.bump("stores")
    flash("تم حذف صورة المنيو.", "ok")
    return redirect(url_for("store.menu_images"))


@bp.route("/terms", methods=["GET", "POST"])
@store_only
def accept_terms():
    """موافقة المتجر على الإقرار والالتزام (إلزامية لكل المتاجر)."""
    if g.user["terms_at"]:
        return redirect(url_for("store.dashboard"))
    if request.method == "POST":
        if request.form.get("agree") != "1":
            flash("لازم توافق على الإقرار عشان تكمّل.", "error")
        else:
            db = get_db()
            with tx(db):
                db.execute("UPDATE users SET terms_at=? WHERE id=? AND role='store'", (now_str(), g.user["id"]))
                sec.audit("terms_accept", g.user["name"])
            flash("تم تسجيل موافقتك على الإقرار ✓", "ok")
            return redirect(url_for("store.dashboard"))
    return render_template("store/terms.html", national_id=OWNER_NATIONAL_ID)


@bp.route("/delivery", methods=["POST"])
@store_only
def update_delivery():
    """المطعم بيحدد هل بيوصّل وقيمة التوصيل اللي بتتضاف على إجمالي العميل."""
    delivers = 1 if request.form.get("delivers") == "1" else 0
    raw = (request.form.get("fee") or "").strip()
    fee = 0 if raw == "" else parse_money(raw, 0, MAX_DELIVERY_FEE)
    if fee is None:
        flash(f"اكتب قيمة توصيل صحيحة (من 0 لـ {MAX_DELIVERY_FEE // 100} جنيه).", "error")
        return redirect(url_for("store.dashboard"))
    db = get_db()
    with tx(db):
        db.execute("UPDATE users SET delivers=?, delivery_fee=? WHERE id=? AND role='store'", (delivers, fee, g.user["id"]))
    cache.bump("stores", "catalog")
    flash("تم حفظ إعدادات التوصيل ✓" if delivers else "تم حفظ الإعدادات: المطعم استلام فقط.", "ok")
    return redirect(url_for("store.dashboard"))


@bp.route("/profile", methods=["POST"])
@store_only
def update_profile():
    db = get_db()
    try:
        image_name, _ = save_image(request.files.get("image"), "stores", 700)
    except UploadError as e:
        flash(str(e), "error")
        return redirect(url_for("store.dashboard"))
    old = db.execute("SELECT profile_image FROM users WHERE id=? AND role='store'", (g.user["id"],)).fetchone()
    with tx(db):
        db.execute("UPDATE users SET profile_image=? WHERE id=? AND role='store'", (image_name, g.user["id"]))
    if old and old["profile_image"]:
        delete_image("stores", old["profile_image"])
    cache.bump("stores")
    flash("تم تحديث صورة المتجر.", "ok")
    return redirect(url_for("store.dashboard"))


# ---------------- الأوردرات ----------------
@bp.route("/orders")
@store_only
def orders():
    db = get_db()
    status = request.args.get("status", "")
    sql, args = """SELECT o.*, u.name AS customer_name, u.phone AS customer_phone FROM orders o
                   JOIN users u ON u.id=o.customer_id WHERE o.store_id=?""", [g.user["id"]]
    if status in ("pending", "accepted", "delivered", "rejected", "cancelled"):
        sql += " AND o.status=?"
        args.append(status)
    rows = db.execute(sql + " ORDER BY o.id DESC LIMIT 100", args).fetchall()
    return render_template("store/orders.html", orders=rows, status=status)


@bp.route("/orders/<int:oid>/<action>", methods=["POST"])
@store_only
def order_action(oid, action):
    transitions = {"accept": ("accepted", ("pending",)), "reject": ("rejected", ("pending", "accepted")),
                   "deliver": ("delivered", ("accepted",))}
    if action not in transitions:
        abort(404)
    new, allowed = transitions[action]
    db = get_db()
    with tx(db):
        o = db.execute("SELECT * FROM orders WHERE id=? AND store_id=?", (oid, g.user["id"])).fetchone()
        if not o:
            abort(404)
        marks = ",".join("?" * len(allowed))
        cur = db.execute(f"UPDATE orders SET status=?, updated_at=? WHERE id=? AND status IN ({marks})",
                         (new, now_str(), oid, *allowed))
        if cur.rowcount != 1:
            flash("حالة الطلب اتغيرت. حدّث الصفحة.", "error")
        else:
            if new == "rejected":  # استرداد كامل للعميل بما فيه الضريبة
                wallet.apply(db, o["customer_id"], o["total"], "refund", oid, f"استرداد طلب #{oid} (رفضه المتجر)")
            elif new == "delivered":  # إيراد المتجر بعد خصم ضريبته
                wallet.apply(db, g.user["id"], o["subtotal"] - o["store_fee"] + o["delivery_fee"], "sale", oid,
                             f"إيراد طلب #{oid} (بعد خصم ضريبة {fmt_money(o['store_fee'])}"
                             + (f" + توصيل {fmt_money(o['delivery_fee'])}" if o["delivery_fee"] else "") + ")")
            titles = {"accepted": "تم قبول طلبك", "rejected": "تم رفض طلبك واسترداد المبلغ", "delivered": "تم تسليم طلبك"}
            notify(db, o["customer_id"], f"{titles[new]} #{oid}", g.user["name"], f"/order/{oid}", "order")
            flash("تم تحديث الطلب.", "ok")
    return redirect(request.referrer and sec.safe_next(request.form.get("next"), url_for("store.orders")) or url_for("store.orders"))


# ---------------- المحفظة والسحب ----------------
@bp.route("/wallet")
@store_only
def wallet_page():
    db = get_db()
    uid = g.user["id"]
    txs = db.execute("SELECT * FROM wallet_tx WHERE user_id=? ORDER BY id DESC LIMIT 40", (uid,)).fetchall()
    wds = db.execute("SELECT * FROM withdrawals WHERE user_id=? ORDER BY id DESC LIMIT 20", (uid,)).fetchall()
    held = db.execute("SELECT COALESCE(SUM(amount),0) FROM withdrawals WHERE user_id=? AND status='pending'", (uid,)).fetchone()[0]
    return render_template("store/wallet.html", txs=txs, wds=wds, min_wd=fmt_money(MIN_WITHDRAW), held=held,
                           can_withdraw=g.user["balance"] >= MIN_WITHDRAW)


@bp.route("/wallet/withdraw", methods=["POST"])
@store_only
def withdraw():
    db = get_db()
    uid = g.user["id"]
    method = request.form.get("method")
    account = clean_text(norm_digits(request.form.get("account")), 60)
    amount = parse_money(request.form.get("amount"), MIN_WITHDRAW, MAX_WITHDRAW)
    if method not in PAYMENT_MAP or len(account) < 5:
        flash("اختار طريقة الاستلام واكتب الرقم/الحساب صح.", "error")
    elif amount is None:
        flash(f"اكتب مبلغ صحيح بين {fmt_money(MIN_WITHDRAW)} و {fmt_money(MAX_WITHDRAW)}.", "error")
    else:
        try:
            with tx(db):
                before = db.execute("SELECT balance FROM users WHERE id=?", (uid,)).fetchone()[0]   # الرصيد الفعلي لحظة الطلب
                cur = db.execute("INSERT INTO withdrawals (user_id, method, account, amount, balance_before) VALUES (?,?,?,?,?)",
                                 (uid, method, account, amount, before))
                wallet.apply(db, uid, -amount, "withdraw", cur.lastrowid, f"طلب سحب #{cur.lastrowid}")  # حجز المبلغ فوراً
                notify_admins(db, "طلب سحب جديد", f"{g.user['name']} · {fmt_money(amount)} · رصيده الفعلي {fmt_money(before)}", "/admin/withdrawals")
            flash("تم إرسال طلب السحب. المبلغ اتحجز لحد ما الإدارة تراجعه.", "ok")
        except wallet.InsufficientFunds:
            flash("رصيدك مش كفاية للمبلغ ده.", "error")
    return redirect(url_for("store.wallet_page"))


# ---------------- المنتجات ----------------
@bp.route("/products", methods=["GET", "POST"])
@store_only
def products():
    if g.user["store_type"] in CHAT_STORE_TYPES:
        flash("متجرك شغال بالدردشة والفواتير، مفيش عرض منتجات.", "error")
        return redirect(url_for("chat.chats"))
    db = get_db()
    sid = g.user["id"]
    if request.method == "POST":
        name = clean_text(request.form.get("name"), 80)
        desc = clean_text(request.form.get("description"), 300)
        cat = request.form.get("category")
        price = parse_money(request.form.get("price"), 1, MAX_PRICE)
        if len(name) < 2 or cat not in CATEGORY_MAP or price is None:
            flash("راجع الاسم والقسم والسعر.", "error")
        elif db.execute("SELECT COUNT(*) FROM products WHERE store_id=? AND is_active=1", (sid,)).fetchone()[0] >= 300:
            flash("وصلت للحد الأقصى من المنتجات (300).", "error")
        else:
            try:
                img, _ = save_image(request.files.get("image"), "products", 800)
            except UploadError as e:
                flash(str(e), "error")
                return redirect(url_for("store.products"))
            with tx(db):
                db.execute("INSERT INTO products (store_id, name, description, price, category, image) VALUES (?,?,?,?,?,?)",
                           (sid, name, desc, price, cat, img))
            cache.bump("catalog")
            flash("تم إضافة المنتج.", "ok")
        return redirect(url_for("store.products"))
    page = max(1, request.args.get("page", 1, type=int) or 1)
    per_page = 15
    total = db.execute("SELECT COUNT(*) FROM products WHERE store_id=? AND is_active=1", (sid,)).fetchone()[0]
    pages = max(1, (total + per_page - 1) // per_page)
    page = min(page, pages)
    rows = db.execute("SELECT * FROM products WHERE store_id=? AND is_active=1 ORDER BY id DESC LIMIT ? OFFSET ?",
                      (sid, per_page, (page - 1) * per_page)).fetchall()
    return render_template("store/products.html", products=rows, page=page, pages=pages, total=total)


@bp.route("/products/<int:pid>/price", methods=["POST"])
@store_only
def edit_product_price(pid):
    """تعديل سعر منتج. الطلبات القديمة بتفضل بسعرها وقت الطلب، والسلات بتتحسب بالسعر الجديد."""
    price = parse_money(request.form.get("price"), 1, MAX_PRICE)
    if price is None:
        flash(f"اكتب سعر صحيح (من 1 لـ {MAX_PRICE // 100:,} جنيه).", "error")
        return redirect(url_for("store.products", page=request.form.get("page", 1, type=int)))
    db = get_db()
    warn = []
    with tx(db):
        cur = db.execute("UPDATE products SET price=? WHERE id=? AND store_id=? AND is_active=1", (price, pid, g.user["id"]))
        if cur.rowcount != 1:
            abort(404)
        # عروض شغالة فيها المنتج ده: لو سعر العرض بقى مش أقل من مجموع المنتجات ننبّه صاحب المتجر
        for o in db.execute("""SELECT o.id, o.name, o.price,
                                      (SELECT SUM(p.price) FROM offer_items oi2 JOIN products p ON p.id=oi2.product_id WHERE oi2.offer_id=o.id) AS tot
                               FROM offers o JOIN offer_items oi ON oi.offer_id=o.id
                               WHERE oi.product_id=? AND o.is_active=1 AND o.ends_at > ?""", (pid, now_str())).fetchall():
            if o["price"] >= (o["tot"] or 0):
                warn.append(o["name"])
    cache.bump("catalog")
    flash(f"تم تعديل السعر إلى {fmt_money(price)} ✓", "ok")
    if warn:
        flash("⚠️ راجع سعر العرض: " + "، ".join(warn) + " (بقى مش أقل من مجموع منتجاته).", "error")
    return redirect(url_for("store.products", page=request.form.get("page", 1, type=int)))


@bp.route("/products/<int:pid>/delete", methods=["POST"])
@store_only
def delete_product(pid):
    db = get_db()
    with tx(db):
        p = db.execute("SELECT * FROM products WHERE id=? AND store_id=? AND is_active=1", (pid, g.user["id"])).fetchone()
        if not p:
            abort(404)
        db.execute("UPDATE products SET is_active=0 WHERE id=?", (pid,))
        # أي عرض فيه المنتج ده يتقفل
        db.execute("UPDATE offers SET is_active=0 WHERE id IN (SELECT offer_id FROM offer_items WHERE product_id=?)", (pid,))
    cache.bump("catalog")
    flash("تم حذف المنتج (والعروض اللي كان فيها اتقفلت).", "ok")
    return redirect(url_for("store.products"))


# ---------------- العروض ----------------
@bp.route("/offers", methods=["GET", "POST"])
@store_only
def offers():
    if g.user["store_type"] in CHAT_STORE_TYPES:
        flash("متجرك شغال بالدردشة والفواتير، مفيش عرض منتجات.", "error")
        return redirect(url_for("chat.chats"))
    db = get_db()
    sid = g.user["id"]
    my_products = db.execute("SELECT * FROM products WHERE store_id=? AND is_active=1 ORDER BY name", (sid,)).fetchall()
    if request.method == "POST":
        name = clean_text(request.form.get("name"), 80)
        price = parse_money(request.form.get("price"), 1, MAX_PRICE * 5)
        try:
            days = int(request.form.get("days", ""))
        except ValueError:
            days = 0
        ids = set()
        for v in request.form.getlist("products"):
            if v.isdigit():
                ids.add(int(v))
        chosen = [p for p in my_products if p["id"] in ids]  # منتجات المتجر ده بس
        total = sum(p["price"] for p in chosen)
        if len(name) < 2:
            flash("اكتب اسم العرض.", "error")
        elif not 2 <= days <= 7:
            flash("مدة العرض من يومين لحد أسبوع.", "error")
        elif len(chosen) < 2:
            flash("اختار منتجين على الأقل للعرض (ولو مش موجودين ضيفهم الأول من صفحة المنتجات).", "error")
        elif price is None or price >= total:
            flash(f"سعر العرض لازم يكون أقل من مجموع أسعار المنتجات ({fmt_money(total)}).", "error")
        else:
            img = None
            if request.files.get("image") and request.files["image"].filename:
                try:
                    img, _ = save_image(request.files["image"], "products", 800)
                except UploadError as e:
                    flash(str(e), "error")
                    return redirect(url_for("store.offers"))
            now = datetime.now(timezone.utc)
            with tx(db):
                cur = db.execute("INSERT INTO offers (store_id, name, price, image, starts_at, ends_at) VALUES (?,?,?,?,?,?)",
                                 (sid, name, price, img, now_str(now), now_str(now + timedelta(days=days))))
                for p in chosen:
                    db.execute("INSERT INTO offer_items (offer_id, product_id) VALUES (?,?)", (cur.lastrowid, p["id"]))
                # نبلّغ اللي طلب من المتجر قبل كده (حد أقصى 200 عميل)
                for r in db.execute("SELECT DISTINCT customer_id FROM orders WHERE store_id=? AND status='delivered' LIMIT 200", (sid,)).fetchall():
                    notify(db, r["customer_id"], f"🔥 عرض جديد من {g.user['name']}", f"{name} · {fmt_money(price)}", "/offers", "offer")
            cache.bump("catalog")
            flash("تم نشر العرض.", "ok")
        return redirect(url_for("store.offers"))
    rows = db.execute("""SELECT o.*, (SELECT GROUP_CONCAT(p.name, ' + ') FROM offer_items oi JOIN products p ON p.id=oi.product_id
                         WHERE oi.offer_id=o.id) AS items FROM offers o WHERE o.store_id=? ORDER BY o.id DESC LIMIT 30""", (sid,)).fetchall()
    return render_template("store/offers.html", offers=rows, my_products=my_products, now=now_str())


def _offer_total(db, oid):
    return db.execute("""SELECT COALESCE(SUM(p.price),0), COUNT(*), COALESCE(SUM(p.is_active),0) FROM offer_items oi
                         JOIN products p ON p.id=oi.product_id WHERE oi.offer_id=?""", (oid,)).fetchone()


@bp.route("/offers/<int:oid>/price", methods=["POST"])
@store_only
def edit_offer_price(oid):
    """تعديل سعر عرض موجود (لازم يفضل أقل من مجموع أسعار منتجاته)."""
    db = get_db()
    price = parse_money(request.form.get("price"), 1, MAX_PRICE * 5)
    with tx(db):
        o = db.execute("SELECT id FROM offers WHERE id=? AND store_id=?", (oid, g.user["id"])).fetchone()
        if not o:
            abort(404)
        total, n, active = _offer_total(db, oid)
        if price is None or price >= total:
            flash(f"سعر العرض لازم يكون أقل من مجموع أسعار المنتجات ({fmt_money(total)}).", "error")
            return redirect(url_for("store.offers"))
        db.execute("UPDATE offers SET price=? WHERE id=?", (price, oid))
    cache.bump("catalog")
    flash(f"تم تعديل سعر العرض إلى {fmt_money(price)} ✓", "ok")
    return redirect(url_for("store.offers"))


@bp.route("/offers/<int:oid>/renew", methods=["POST"])
@store_only
def renew_offer(oid):
    """تجديد عرض (منتهي أو شغال) لمدة 2-7 أيام من دلوقتي، مع إمكانية تغيير سعره."""
    db = get_db()
    try:
        days = int(request.form.get("days", ""))
    except ValueError:
        days = 0
    raw = (request.form.get("price") or "").strip()
    with tx(db):
        o = db.execute("SELECT * FROM offers WHERE id=? AND store_id=?", (oid, g.user["id"])).fetchone()
        if not o:
            abort(404)
        total, n, active = _offer_total(db, oid)
        price = o["price"] if raw == "" else parse_money(raw, 1, MAX_PRICE * 5)
        if not 2 <= days <= 7:
            flash("مدة العرض من يومين لحد أسبوع.", "error")
        elif n < 2 or active < n:
            flash("فيه منتج في العرض اتحذف. اعمل عرض جديد بالمنتجات الحالية.", "error")
        elif price is None or price >= total:
            flash(f"سعر العرض لازم يكون أقل من مجموع أسعار المنتجات ({fmt_money(total)}).", "error")
        else:
            was_live = o["is_active"] and o["ends_at"] > now_str()
            now = datetime.now(timezone.utc)
            db.execute("UPDATE offers SET is_active=1, price=?, starts_at=?, ends_at=? WHERE id=?",
                       (price, now_str(now), now_str(now + timedelta(days=days)), oid))
            if not was_live:   # لو كان منتهي نبلّغ عملاء المتجر إنه رجع
                for r in db.execute("SELECT DISTINCT customer_id FROM orders WHERE store_id=? AND status='delivered' LIMIT 200", (g.user["id"],)).fetchall():
                    notify(db, r["customer_id"], f"🔥 رجع عرض {o['name']}", f"{g.user['name']} · {fmt_money(price)} لمدة {days} أيام", "/offers", "offer")
            cache.bump("catalog")
            flash(f"تم تجديد العرض {days} أيام ✓", "ok")
    return redirect(url_for("store.offers"))


@bp.route("/offers/<int:oid>/end", methods=["POST"])
@store_only
def end_offer(oid):
    db = get_db()
    with tx(db):
        cur = db.execute("UPDATE offers SET is_active=0 WHERE id=? AND store_id=?", (oid, g.user["id"]))
    if cur.rowcount != 1:
        abort(404)
    cache.bump("catalog")
    flash("تم إنهاء العرض.", "ok")
    return redirect(url_for("store.offers"))
