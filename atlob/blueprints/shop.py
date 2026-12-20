"""صفحات العميل: الرئيسية، المتاجر، السلة، الطلب، المحفظة، الشحن، اللايك والتقييم."""
import os
import math
from collections import Counter

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, session, url_for

from .. import cache
from .. import security as sec
from .. import wallet
from ..config import (CHAT_STORE_TYPES, CUSTOMER_FEE_PCT, MAX_QTY, MAX_TOPUP, MIN_TOPUP, STORE_FEE_PCT)
from ..db import get_db, tx
from ..notify import notify, notify_admins
from ..uploads import UploadError, delete_image, save_image
from ..utils import (CATEGORIES, CATEGORY_MAP, PAYMENT_MAP, PHONE_RE, STORE_TYPE_MAP, clean_text, fmt_money,
                     norm_digits, now_str, parse_money, pct_fee)

bp = Blueprint("shop", __name__)
customer_only = sec.login_required("customer")

PRODUCT_BASE = """
  SELECT p.id, p.store_id, p.name, p.description, p.price, p.category, p.image, u.name AS store_name,
    (SELECT COUNT(*) FROM likes l WHERE l.product_id = p.id) AS likes
  FROM products p JOIN users u ON u.id = p.store_id
  WHERE p.is_active = 1 AND u.is_active = 1 AND u.store_type NOT IN ('pharmacy','market')
"""
STORE_SELECT = """
  SELECT u.id, u.name, u.store_type, u.address, u.profile_image, u.featured, u.delivers, u.delivery_fee, u.service_name,
    COALESCE((SELECT AVG(stars) FROM ratings r WHERE r.store_id = u.id), 0) AS avg_rating,
    (SELECT COUNT(*) FROM ratings r WHERE r.store_id = u.id) AS rating_count
  FROM users u WHERE u.role = 'store' AND u.is_active = 1
"""


def _esc(q):
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def with_liked(db, uid, *lists):
    """بنضيف حالة "أنا عاملها لايك" لكل مستخدم على القوائم المخزّنة (استعلام واحد صغير)."""
    ids = {p["id"] for lst in lists for p in lst}
    liked = set()
    if ids:
        marks = ",".join("?" * len(ids))
        liked = {r[0] for r in db.execute(f"SELECT product_id FROM likes WHERE user_id=? AND product_id IN ({marks})", (uid, *ids))}
    return tuple([{**p, "liked": p["id"] in liked} for p in lst] for lst in lists)


def active_offers(db, store_id=None):
    def load():
        now = now_str()
        sql = """
          SELECT o.*, u.name AS store_name,
            (SELECT GROUP_CONCAT(p.name, ' + ') FROM offer_items oi JOIN products p ON p.id = oi.product_id
              WHERE oi.offer_id = o.id) AS items,
            (SELECT SUM(p.price) FROM offer_items oi JOIN products p ON p.id = oi.product_id
              WHERE oi.offer_id = o.id) AS original_price,
            (SELECT p.image FROM offer_items oi JOIN products p ON p.id = oi.product_id
              WHERE oi.offer_id = o.id AND p.image IS NOT NULL LIMIT 1) AS first_image
          FROM offers o JOIN users u ON u.id = o.store_id
          WHERE o.is_active = 1 AND o.starts_at <= ? AND o.ends_at > ? AND u.is_active = 1 AND u.store_type NOT IN ('pharmacy','market')
        """
        args = [now, now]
        if store_id:
            sql += " AND o.store_id = ?"
            args.append(store_id)
        return cache.rows(db.execute(sql + " ORDER BY o.ends_at", args).fetchall())
    # العرض بيتأكد منه تاني من قاعدة البيانات وقت الإضافة للسلة، فالكاش القصير هنا آمن
    return cache.cached(("offers", cache.version("catalog"), store_id), 30, load)


def recommendations(db, uid, limit=8):
    """ترشيح بسيط: اللي اتحب/اتطلب قبل كده + شعبية المنتج + تقييم المتجر. بيتخزّن دقيقة لكل مستخدم."""
    def candidates():
        rows = cache.rows(db.execute(PRODUCT_BASE + " ORDER BY p.id DESC LIMIT 300").fetchall())
        rating = {r["store_id"]: r["a"] for r in db.execute("SELECT store_id, AVG(stars) a FROM ratings GROUP BY store_id")}
        return rows, rating

    def compute():
        liked = db.execute(
            "SELECT p.category, p.store_id FROM likes l JOIN products p ON p.id = l.product_id WHERE l.user_id = ?", (uid,)
        ).fetchall()
        ordered = db.execute(
            """SELECT p.category, p.store_id FROM order_items oi JOIN orders o ON o.id = oi.order_id
               JOIN products p ON p.id = oi.product_id WHERE o.customer_id = ? AND o.status != 'cancelled'""", (uid,)
        ).fetchall()
        cat_aff = Counter([r["category"] for r in liked] * 2 + [r["category"] for r in ordered])
        store_aff = Counter([r["store_id"] for r in liked] * 2 + [r["store_id"] for r in ordered])
        for r in db.execute("SELECT store_id, stars FROM ratings WHERE user_id = ?", (uid,)):
            store_aff[r["store_id"]] += (r["stars"] - 3) * 2  # تقييم عالي يرفع، منخفض يخفض
        rows, rating = cache.cached(("reccand", cache.version("catalog")), 60, candidates)
        scored = []
        for p in rows:
            score = (math.log1p(p["likes"]) * 2 + cat_aff.get(p["category"], 0) * 1.5
                     + store_aff.get(p["store_id"], 0) * 1.5 + rating.get(p["store_id"], 3) * 0.8)
            scored.append((score, p))
        scored.sort(key=lambda x: -x[0])
        return [p for _, p in scored[:limit]], bool(liked or ordered)
    return cache.cached(("rec", uid, cache.version("catalog")), 60, compute)


@bp.route("/search/suggest")
@customer_only
def search_suggest():
    q = clean_text(request.args.get("q"), 50)
    if not q:
        return jsonify(products=[], stores=[])
    key = ("suggest", g.user["id"])
    if sec.search_limiter.blocked(key):
        return jsonify(products=[], stores=[], limited=True), 429
    sec.search_limiter.hit(key)
    # Prefix search يدعم الفهرس بدل البحث العشوائي بـ %كلمة%.
    prefix = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    db = get_db()
    products = db.execute("""SELECT p.id, p.name, p.price, p.image, p.store_id, u.name AS store_name
        FROM products p JOIN users u ON u.id=p.store_id
        WHERE p.is_active=1 AND u.is_active=1 AND u.store_type NOT IN ('pharmacy','market') AND p.name LIKE ? ESCAPE '\\'
        ORDER BY p.name COLLATE NOCASE LIMIT 6""", (prefix,)).fetchall()
    stores = db.execute("""SELECT id, name, store_type FROM users
        WHERE role='store' AND is_active=1 AND name LIKE ? ESCAPE '\\'
        ORDER BY name COLLATE NOCASE LIMIT 4""", (prefix,)).fetchall()
    return jsonify(
        products=[{"id": r["id"], "name": r["name"], "store": r["store_name"], "url": url_for("shop.store_page", store_id=r["store_id"]), "type": "product"} for r in products],
        stores=[{"id": r["id"], "name": r["name"], "type": r["store_type"], "url": url_for("shop.store_page", store_id=r["id"]), "kind": "store"} for r in stores],
    )


@bp.route("/home")
@customer_only
def home():
    db = get_db()
    q = clean_text(request.args.get("q"), 60)
    cat = request.args.get("cat", "")
    stype = request.args.get("type", "")
    svc = clean_text(request.args.get("svc"), 30)
    uid = g.user["id"]
    cat = cat if cat in CATEGORY_MAP else ""
    stype = stype if stype in STORE_TYPE_MAP else ""
    svc = svc if stype == "other" else ""
    page = max(1, min(request.args.get("page", 1, type=int) or 1, 100000))
    requested_store_page = max(1, min(request.args.get("spage", 1, type=int) or 1, 100000))
    menus_per_page, stores_per_page = 6, 12

    def load_stores():
        sql, count_sql, args, filters = STORE_SELECT, "SELECT COUNT(*) FROM users u WHERE u.role='store' AND u.is_active=1", {}, []
        if stype:
            filters.append("u.store_type = :stype")
            args["stype"] = stype
        if svc:
            filters.append("u.service_name = :svc")
            args["svc"] = svc
        if q:
            filters.append("(u.name LIKE :q ESCAPE '\\' OR u.service_name LIKE :q ESCAPE '\\')")
            args["q"] = _esc(q)
        if filters:
            clause = " AND " + " AND ".join(filters)
            sql += clause
            count_sql += clause
        total = db.execute(count_sql, args).fetchone()[0]
        pages = max(1, (total + stores_per_page - 1) // stores_per_page)
        pg = min(requested_store_page, pages)
        rows = db.execute(sql + " ORDER BY u.featured DESC, avg_rating DESC, u.name LIMIT :lim OFFSET :off",
                          {**args, "lim": stores_per_page, "off": (pg - 1) * stores_per_page}).fetchall()
        return cache.rows(rows), total, pages, pg

    def load_menus():
        """المنتجات متجمّعة تحت كل متجر (المتجر + منيوه تحته) بدل شبكة منتجات متلخبطة.
        بنقسّم الصفحات على المتاجر، وكل متجر بيعرض أحسن 8 منتجات مطابقة + عدّاد الباقي."""
        conds, args = [], {}
        if cat:
            conds.append("p.category = :cat")
            args["cat"] = cat
        if stype:
            conds.append("u.store_type = :stype")
            args["stype"] = stype
        if svc:
            conds.append("u.service_name = :svc")
            args["svc"] = svc
        if q:
            conds.append("(p.name LIKE :q ESCAPE '\\' OR u.name LIKE :q ESCAPE '\\' OR u.service_name LIKE :q ESCAPE '\\')")
            args["q"] = _esc(q)
        where = (" AND " + " AND ".join(conds)) if conds else ""
        base = (" FROM products p JOIN users u ON u.id=p.store_id WHERE p.is_active=1 AND u.is_active=1 "
                "AND u.store_type NOT IN ('pharmacy','market')" + where)
        total = db.execute("SELECT COUNT(DISTINCT p.store_id)" + base, args).fetchone()[0]
        pages = max(1, (total + menus_per_page - 1) // menus_per_page)
        pg = min(page, pages)
        ids = [r[0] for r in db.execute("SELECT p.store_id" + base + " GROUP BY p.store_id ORDER BY MAX(u.featured) DESC, u.name LIMIT :lim OFFSET :off",
                                        {**args, "lim": menus_per_page, "off": (pg - 1) * menus_per_page})]
        if not ids:
            return [], total, pages, pg
        ph = ",".join(str(int(i)) for i in ids)   # أرقام صحيحة فقط (جاية من القاعدة)
        rows = db.execute(f"""SELECT * FROM (SELECT x.*, ROW_NUMBER() OVER (PARTITION BY x.store_id ORDER BY x.likes DESC, x.id DESC) AS rn
                                              FROM ({PRODUCT_BASE}{where} AND p.store_id IN ({ph})) x) WHERE rn <= 8""", args).fetchall()
        counts = {r[0]: r[1] for r in db.execute("SELECT p.store_id, COUNT(*)" + base + f" AND p.store_id IN ({ph}) GROUP BY p.store_id", args)}
        metas = {r["id"]: dict(r) for r in db.execute(STORE_SELECT + f" AND u.id IN ({ph})")}
        by = {}
        for r in cache.rows(rows):
            by.setdefault(r["store_id"], []).append(r)
        groups = [{"store": metas[i], "products": by.get(i, []), "total": counts.get(i, 0)} for i in ids if i in metas]
        return groups, total, pages, pg

    # التصفح العادي بيتخزّن؛ البحث بكلمة بيتنفذ مباشرة (مفاتيح كتير ومش مفيدة للكاش)
    if q:
        stores, total_stores, store_pages, store_page = load_stores()
        menus, total_menus, product_pages, product_page = load_menus()
    else:
        stores, total_stores, store_pages, store_page = cache.cached(
            ("home-stores", cache.version("stores"), stype, svc, requested_store_page), 60, load_stores)
        menus, total_menus, product_pages, product_page = cache.cached(
            ("home-menus", cache.version("catalog"), cat, stype, svc, page), 45, load_menus)

    searching = bool(q or cat or stype)
    services = cache.cached(("services", cache.version("stores")), 120, lambda: [r[0] for r in db.execute(
        "SELECT DISTINCT service_name FROM users WHERE role='store' AND is_active=1 AND store_type='other' AND service_name != '' ORDER BY service_name LIMIT 24")])
    featured = [] if searching else cache.cached(("featured", cache.version("stores")), 60, lambda: cache.rows(
        db.execute(STORE_SELECT + " AND u.featured = 1 ORDER BY avg_rating DESC, u.name LIMIT 8").fetchall()))
    recs, personal = ([], False) if searching else recommendations(db, uid)
    offers = [] if searching else active_offers(db)[:6]
    flat = [p for grp in menus for p in grp["products"]]
    liked_flat, recs = with_liked(db, uid, flat, recs)
    liked_by_id = {p["id"]: p for p in liked_flat}
    menus = [{**grp, "products": [liked_by_id[p["id"]] for p in grp["products"]]} for grp in menus]
    return render_template("customer/home.html", stores=stores, menus=menus, recs=recs, services=services, svc=svc,
                           personal=personal, offers=offers, q=q, cat=cat, stype=stype, searching=searching,
                           product_page=product_page, product_pages=product_pages, total_menus=total_menus,
                           store_page=store_page, store_pages=store_pages, total_stores=total_stores,
                           featured=featured, show_products=stype not in CHAT_STORE_TYPES)


def _store_row(db, store_id):
    return cache.cached(("store", store_id, cache.version("stores")), 60,
                        lambda: (lambda r: dict(r) if r else None)(db.execute(STORE_SELECT + " AND u.id = ?", (store_id,)).fetchone()))


@bp.route("/s/<int:store_id>")
@customer_only
def store_page(store_id):
    db = get_db()
    store = _store_row(db, store_id)
    if not store:
        abort(404)
    if store["store_type"] in CHAT_STORE_TYPES:  # صيدلية/سوبر ماركت: دردشة بدل منتجات
        return _chat_store_page(db, store)
    req_page = max(1, min(request.args.get("page", 1, type=int) or 1, 100000))
    per_page = 15

    def load():
        total = db.execute("SELECT COUNT(*) FROM products WHERE store_id=? AND is_active=1", (store_id,)).fetchone()[0]
        pages = max(1, (total + per_page - 1) // per_page)
        pg = min(req_page, pages)
        rows = db.execute(PRODUCT_BASE + " AND p.store_id = :sid ORDER BY likes DESC, p.id DESC LIMIT :lim OFFSET :off",
                          {"sid": store_id, "lim": per_page, "off": (pg - 1) * per_page}).fetchall()
        return cache.rows(rows), total, pages, pg
    products, total_products, pages, page = cache.cached(("store-products", store_id, cache.version("catalog"), req_page), 45, load)
    (products,) = with_liked(db, g.user["id"], products)
    can_rate = db.execute("SELECT 1 FROM orders WHERE customer_id=? AND store_id=? AND status='delivered' LIMIT 1",
                          (g.user["id"], store_id)).fetchone() is not None
    mine = db.execute("SELECT * FROM ratings WHERE user_id=? AND store_id=?", (g.user["id"], store_id)).fetchone()
    reviews = cache.cached(("reviews", store_id, cache.version("stores")), 60, lambda: cache.rows(db.execute(
        """SELECT r.stars, r.comment, r.created_at, u.name FROM ratings r JOIN users u ON u.id=r.user_id
           WHERE r.store_id=? AND r.comment != '' ORDER BY r.created_at DESC LIMIT 10""", (store_id,)).fetchall()))
    chat_row = db.execute("SELECT id FROM chats WHERE customer_id=? AND store_id=?", (g.user["id"], store_id)).fetchone()
    return render_template("customer/store.html", chat=chat_row, menu_images=_menu_images(db, store_id), store=store, products=products, offers=active_offers(db, store_id),
                           can_rate=can_rate, mine=mine, reviews=reviews, page=page, pages=pages,
                           total_products=total_products)


SORTS = {"new": ("الأحدث", "p.id DESC"), "likes": ("الأكثر إعجاباً", "likes DESC, p.id DESC"),
         "cheap": ("الأرخص", "p.price ASC, p.id DESC"), "pricey": ("الأغلى", "p.price DESC, p.id DESC")}


@bp.route("/products")
@customer_only
def products_page():
    """كل المنتجات في صفحة لوحدها (شبكة مسطّحة) مع بحث وفلاتر وترتيب. المنيو المتجمّع تحت المتاجر في الرئيسية."""
    db = get_db()
    q = clean_text(request.args.get("q"), 60)
    cat = request.args.get("cat", "")
    stype = request.args.get("type", "")
    svc = clean_text(request.args.get("svc"), 30)
    sort = request.args.get("sort", "new")
    cat = cat if cat in CATEGORY_MAP else ""
    stype = stype if stype in STORE_TYPE_MAP and stype not in CHAT_STORE_TYPES else ""
    svc = svc if stype == "other" else ""
    sort = sort if sort in SORTS else "new"
    page = max(1, min(request.args.get("page", 1, type=int) or 1, 100000))
    per_page = 24

    def load():
        conds, args = [], {}
        if cat:
            conds.append("p.category = :cat"); args["cat"] = cat
        if stype:
            conds.append("u.store_type = :stype"); args["stype"] = stype
        if svc:
            conds.append("u.service_name = :svc"); args["svc"] = svc
        if q:
            conds.append("(p.name LIKE :q ESCAPE '\\' OR u.name LIKE :q ESCAPE '\\')"); args["q"] = _esc(q)
        where = (" AND " + " AND ".join(conds)) if conds else ""
        total = db.execute("SELECT COUNT(*) FROM products p JOIN users u ON u.id=p.store_id WHERE p.is_active=1 AND u.is_active=1 "
                           "AND u.store_type NOT IN ('pharmacy','market')" + where, args).fetchone()[0]
        pages = max(1, (total + per_page - 1) // per_page)
        pg = min(page, pages)
        rows = db.execute(PRODUCT_BASE + where + f" ORDER BY {SORTS[sort][1]} LIMIT :lim OFFSET :off",
                          {**args, "lim": per_page, "off": (pg - 1) * per_page}).fetchall()
        return cache.rows(rows), total, pages, pg

    if q:
        products, total, pages, page = load()
    else:
        products, total, pages, page = cache.cached(("products-page", cache.version("catalog"), cat, stype, svc, sort, page), 45, load)
    (products,) = with_liked(db, g.user["id"], products)
    services = cache.cached(("services", cache.version("stores")), 120, lambda: [r[0] for r in db.execute(
        "SELECT DISTINCT service_name FROM users WHERE role='store' AND is_active=1 AND store_type='other' AND service_name != '' ORDER BY service_name LIMIT 24")])
    return render_template("customer/products.html", products=products, total=total, pages=pages, page=page, q=q, cat=cat, stype=stype,
                           svc=svc, sort=sort, sorts=SORTS, services=services)


def _menu_images(db, store_id):
    return cache.cached(("menu-images", store_id, cache.version("stores")), 120, lambda: cache.rows(
        db.execute("SELECT id, image, caption FROM menu_images WHERE store_id=? ORDER BY id", (store_id,)).fetchall()))


def _chat_store_page(db, store):
    chat = db.execute("SELECT id FROM chats WHERE customer_id=? AND store_id=?", (g.user["id"], store["id"])).fetchone()
    can_rate = db.execute("SELECT 1 FROM orders WHERE customer_id=? AND store_id=? AND status='delivered' LIMIT 1",
                          (g.user["id"], store["id"])).fetchone() is not None
    mine = db.execute("SELECT * FROM ratings WHERE user_id=? AND store_id=?", (g.user["id"], store["id"])).fetchone()
    reviews = cache.cached(("reviews", store["id"], cache.version("stores")), 60, lambda: cache.rows(db.execute(
        """SELECT r.stars, r.comment, r.created_at, u.name FROM ratings r JOIN users u ON u.id=r.user_id
           WHERE r.store_id=? AND r.comment != '' ORDER BY r.created_at DESC LIMIT 10""", (store["id"],)).fetchall()))
    return render_template("customer/chat_store.html", menu_images=_menu_images(db, store["id"]), store=store, chat=chat, can_rate=can_rate, mine=mine, reviews=reviews)


@bp.route("/s/<int:store_id>/menu")
@customer_only
def store_menu(store_id):
    """المنيو كامل في صفحة واحدة خفيفة: المنتجات متقسّمة بالقسم، من غير ما العميل يقلّب صفحات."""
    db = get_db()
    store = _store_row(db, store_id)
    if not store:
        abort(404)
    if store["store_type"] in CHAT_STORE_TYPES:
        return redirect(url_for("shop.store_page", store_id=store_id))

    def load():
        rows = db.execute(PRODUCT_BASE + " AND p.store_id = ? ORDER BY likes DESC, p.name COLLATE NOCASE LIMIT 300",
                          (store_id,)).fetchall()
        by_cat = {}
        for r in cache.rows(rows):
            by_cat.setdefault(r["category"], []).append(r)
        sections = [{"key": k, "label": label, "items": by_cat[k]} for k, label in CATEGORIES if k in by_cat]
        return sections, len(rows)
    sections, total = cache.cached(("menu", store_id, cache.version("catalog")), 60, load)
    return render_template("customer/menu.html", store=store, sections=sections, total=total)


@bp.route("/offers")
@customer_only
def offers():
    return render_template("customer/offers.html", offers=active_offers(get_db()))


# ---------------- لايك وتقييم ----------------
@bp.route("/like/<int:pid>", methods=["POST"])
@customer_only
def like(pid):
    db = get_db()
    if not db.execute("SELECT 1 FROM products WHERE id=? AND is_active=1", (pid,)).fetchone():
        abort(404)
    if sec.action_limiter.blocked(("like", g.user["id"])):
        abort(429)
    sec.action_limiter.hit(("like", g.user["id"]))
    with tx(db):
        cur = db.execute("DELETE FROM likes WHERE user_id=? AND product_id=?", (g.user["id"], pid))
        liked = cur.rowcount == 0
        if liked:
            db.execute("INSERT INTO likes (user_id, product_id) VALUES (?,?)", (g.user["id"], pid))
        count = db.execute("SELECT COUNT(*) FROM likes WHERE product_id=?", (pid,)).fetchone()[0]
    cache.bump("catalog")  # عدّاد الإعجابات بيظهر في القوائم المخزّنة
    if sec.is_fetch():  # رد فوري للـ JavaScript بدون ريفرش
        return jsonify(ok=True, liked=liked, likes=count)
    return redirect(sec.safe_next(request.form.get("next"), url_for("shop.home")))


@bp.route("/rate/<int:store_id>", methods=["POST"])
@customer_only
def rate(store_id):
    db = get_db()
    delivered = db.execute("SELECT 1 FROM orders WHERE customer_id=? AND store_id=? AND status='delivered' LIMIT 1",
                           (g.user["id"], store_id)).fetchone()
    if not delivered:
        flash("تقدر تقيّم المتجر بعد ما يوصلك طلب منه.", "error")
        return redirect(url_for("shop.store_page", store_id=store_id))
    try:
        stars = int(request.form.get("stars", ""))
    except ValueError:
        stars = 0
    if not 1 <= stars <= 5:
        flash("اختار تقييم من 1 لـ 5.", "error")
        return redirect(url_for("shop.store_page", store_id=store_id))
    comment = clean_text(request.form.get("comment"), 300)
    with tx(db):
        db.execute("""INSERT INTO ratings (user_id, store_id, stars, comment) VALUES (?,?,?,?)
                      ON CONFLICT(user_id, store_id) DO UPDATE SET stars=excluded.stars, comment=excluded.comment,
                      created_at=strftime('%Y-%m-%d %H:%M:%S','now')""", (g.user["id"], store_id, stars, comment))
        notify(db, store_id, f"تقييم جديد {'★' * stars}", f"{g.user['name']}: {comment}" if comment else g.user["name"], "/store/", "rating")
    cache.bump("stores", "catalog")
    flash("شكراً على تقييمك!", "ok")
    return redirect(url_for("shop.store_page", store_id=store_id))


# ---------------- السلة ----------------
def _cart():
    c = session.get("cart")
    return c if isinstance(c, dict) else {}


def _cart_lines(db):
    """يقرأ السلة بأسعار من قاعدة البيانات (مش من العميل) ويتجاهل أي حاجة لم تعد متاحة."""
    now = now_str()
    lines, dead = [], []
    for key, qty in _cart().items():
        try:
            kind, raw = key.split(":")
            iid, qty = int(raw), int(qty)
        except (ValueError, AttributeError):
            dead.append(key)
            continue
        if kind == "p":
            r = db.execute("""SELECT p.id, p.name, p.price, p.image, p.store_id, u.name AS store_name, u.delivers, u.delivery_fee, u.address AS store_address FROM products p
                              JOIN users u ON u.id=p.store_id WHERE p.id=? AND p.is_active=1 AND u.is_active=1 AND u.store_type NOT IN ('pharmacy','market')""", (iid,)).fetchone()
        elif kind == "o":
            r = db.execute("""SELECT o.id, o.name, o.price, o.image, o.store_id, u.name AS store_name, u.delivers, u.delivery_fee, u.address AS store_address FROM offers o
                              JOIN users u ON u.id=o.store_id WHERE o.id=? AND o.is_active=1 AND o.starts_at<=? AND o.ends_at>?
                              AND u.is_active=1""", (iid, now, now)).fetchone()
        else:
            r = None
        if not r or not 1 <= qty <= MAX_QTY:
            dead.append(key)
            continue
        lines.append({"key": key, "kind": kind, "id": r["id"], "name": r["name"], "price": r["price"],
                      "image": r["image"], "store_id": r["store_id"], "store_name": r["store_name"],
                      "delivers": bool(r["delivers"]), "delivery_fee": r["delivery_fee"], "store_address": r["store_address"],
                      "qty": qty, "line_total": r["price"] * qty})
    if dead:
        c = _cart()
        for k in dead:
            c.pop(k, None)
        session["cart"] = c
    groups = {}
    for ln in lines:
        grp = groups.setdefault(ln["store_id"], {"store_id": ln["store_id"], "store_name": ln["store_name"], "lines": [], "subtotal": 0,
                                                 "delivers": ln["delivers"], "delivery_fee": ln["delivery_fee"] if ln["delivers"] else 0,
                                                 "store_address": ln["store_address"]})
        grp["lines"].append(ln)
        grp["subtotal"] += ln["line_total"]
    for grp in groups.values():
        grp["fee"] = pct_fee(grp["subtotal"], CUSTOMER_FEE_PCT)
        grp["total"] = grp["subtotal"] + grp["fee"]             # من غير التوصيل (استلام)
        grp["total_delivery"] = grp["total"] + grp["delivery_fee"]   # مع رسوم توصيل المطعم
    return list(groups.values())


def _mode_for(grp, form):
    """طريقة الاستلام المختارة لكل متجر؛ لو المتجر مابيوصّلش بتبقى استلام دايماً."""
    m = form.get(f"mode_{grp['store_id']}")
    if not grp["delivers"]:
        return "pickup"
    return m if m in ("pickup", "delivery") else "delivery"


@bp.route("/cart")
@customer_only
def cart():
    groups = _cart_lines(get_db())
    grand = sum(g_["total_delivery"] if g_["delivers"] else g_["total"] for g_ in groups)
    return render_template("customer/cart.html", groups=groups, grand=grand,
                           subtotal=sum(g_["subtotal"] for g_ in groups), fee=sum(g_["fee"] for g_ in groups))


@bp.route("/cart/add", methods=["POST"])
@customer_only
def cart_add():
    kind = request.form.get("kind")
    try:
        iid, qty = int(request.form.get("id", "")), int(request.form.get("qty", "1"))
    except ValueError:
        abort(400)
    if kind not in ("p", "o") or not 1 <= qty <= MAX_QTY:
        abort(400)
    db = get_db()
    key = f"{kind}:{iid}"
    c = _cart()
    c[key] = min(MAX_QTY, c.get(key, 0) + qty)
    session["cart"] = c
    available = any(ln["key"] == key for grp in _cart_lines(db) for ln in grp["lines"])
    if sec.is_fetch():
        count = sum(v for v in _cart().values() if isinstance(v, int))
        return jsonify(ok=available, message="اتضاف للسلة ✓" if available else "المنتج ده مش متاح دلوقتي.", cart_count=count)
    flash("اتضاف للسلة." if available else "المنتج ده مش متاح دلوقتي.", "ok" if available else "error")
    return redirect(sec.safe_next(request.form.get("next"), url_for("shop.cart")))


@bp.route("/cart/update", methods=["POST"])
@customer_only
def cart_update():
    key = request.form.get("key", "")
    try:
        qty = int(request.form.get("qty", "0"))
    except ValueError:
        abort(400)
    c = _cart()
    if key in c:
        if qty <= 0:
            c.pop(key)
        else:
            c[key] = min(qty, MAX_QTY)
        session["cart"] = c
    return redirect(url_for("shop.cart"))


@bp.route("/checkout", methods=["POST"])
@customer_only
def checkout():
    db = get_db()
    if sec.action_limiter.blocked(("checkout", g.user["id"])):
        abort(429)
    sec.action_limiter.hit(("checkout", g.user["id"]))
    address = clean_text(request.form.get("address"), 200) or g.user["address"]
    note = clean_text(request.form.get("note"), 300)
    created = []
    try:
        with tx(db):
            groups = _cart_lines(db)  # بنقرا الأسعار ورسوم التوصيل جوه المعاملة
            if not groups:
                flash("السلة فاضية.", "error")
                return redirect(url_for("shop.cart"))
            modes = {grp["store_id"]: _mode_for(grp, request.form) for grp in groups}
            if "delivery" in modes.values() and len(address) < 5:
                flash("اكتب عنوان التوصيل.", "error")
                return redirect(url_for("shop.cart"))
            for grp in groups:
                mode = modes[grp["store_id"]]
                dfee = grp["delivery_fee"] if mode == "delivery" else 0
                total = grp["total"] + dfee
                store_fee = pct_fee(grp["subtotal"], STORE_FEE_PCT)
                addr = address if mode == "delivery" else f"استلام من المطعم: {grp['store_address'] or grp['store_name']}"
                cur = db.execute(
                    """INSERT INTO orders (customer_id, store_id, subtotal, customer_fee, total, store_fee, address, note, fulfillment, delivery_fee)
                       VALUES (?,?,?,?,?,?,?,?,?,?)""",
                    (g.user["id"], grp["store_id"], grp["subtotal"], grp["fee"], total, store_fee, addr, note, mode, dfee))
                oid = cur.lastrowid
                for ln in grp["lines"]:
                    db.execute("INSERT INTO order_items (order_id, product_id, offer_id, name, unit_price, qty) VALUES (?,?,?,?,?,?)",
                               (oid, ln["id"] if ln["kind"] == "p" else None, ln["id"] if ln["kind"] == "o" else None,
                                ln["name"], ln["price"], ln["qty"]))
                wallet.apply(db, g.user["id"], -total, "order", oid, f"طلب #{oid} من {grp['store_name']}")
                created.append(oid)
                notify(db, grp["store_id"], f"طلب جديد #{oid} · {'🚚 توصيل' if mode == 'delivery' else '🏃 استلام'}",
                       f"{g.user['name']} · {fmt_money(grp['subtotal'])}", "/store/orders?status=pending", "order")
    except wallet.InsufficientFunds:
        flash("رصيدك مش كفاية. اشحن رصيدك الأول من المحفظة.", "error")
        return redirect(url_for("shop.wallet_page"))
    session["cart"] = {}
    flash(f"تم إرسال {len(created)} طلب. هتلاقي الفاتورة في المحفظة.", "ok")
    return redirect(url_for("common.order_view", oid=created[0]) if len(created) == 1 else url_for("shop.wallet_page"))


@bp.route("/order/<int:oid>/cancel", methods=["POST"])
@customer_only
def cancel_order(oid):
    db = get_db()
    with tx(db):
        o = db.execute("SELECT * FROM orders WHERE id=? AND customer_id=?", (oid, g.user["id"])).fetchone()
        if not o:
            abort(404)
        cur = db.execute("UPDATE orders SET status='cancelled', updated_at=? WHERE id=? AND status='pending'", (now_str(), oid))
        if cur.rowcount == 1:
            wallet.apply(db, g.user["id"], o["total"], "refund", oid, f"استرداد طلب #{oid}")
            notify(db, o["store_id"], f"العميل ألغى الطلب #{oid}", g.user["name"], "/store/orders?status=cancelled", "order")
            flash("تم إلغاء الطلب واسترداد المبلغ لمحفظتك.", "ok")
        else:
            flash("مينفعش تلغي الطلب بعد ما المتجر يبدأ فيه.", "error")
    return redirect(url_for("common.order_view", oid=oid))


# ---------------- المحفظة والشحن ----------------
def _payment_numbers(db):
    def load():
        rows = {r["key"]: r["value"] for r in db.execute("SELECT key, value FROM settings WHERE key LIKE 'pay_%'")}
        # الأدمن يحدد الأرقام من الإعدادات؛ ولو مش محددة يتستخدم ATLOB_PAY_<METHOD> من البيئة (مثلاً ATLOB_PAY_VODAFONE)
        return {k: (rows.get(f"pay_{k}") or os.environ.get(f"ATLOB_PAY_{k.upper()}", "")).strip() for k in PAYMENT_MAP}
    return cache.cached(("pay", cache.version("settings")), 60, load)


@bp.route("/wallet")
@customer_only
def wallet_page():
    db = get_db()
    uid = g.user["id"]
    orders = db.execute("""SELECT o.*, u.name AS store_name FROM orders o JOIN users u ON u.id=o.store_id
                           WHERE o.customer_id=? ORDER BY o.id DESC LIMIT 50""", (uid,)).fetchall()
    topups = db.execute("SELECT * FROM topups WHERE user_id=? ORDER BY id DESC LIMIT 20", (uid,)).fetchall()
    txs = db.execute("SELECT * FROM wallet_tx WHERE user_id=? ORDER BY id DESC LIMIT 30", (uid,)).fetchall()
    return render_template("customer/wallet.html", orders=orders, topups=topups, txs=txs,
                           numbers=_payment_numbers(db), min_topup=fmt_money(MIN_TOPUP), max_topup=fmt_money(MAX_TOPUP))


@bp.route("/wallet/topup", methods=["POST"])
@customer_only
def topup():
    db = get_db()
    uid = g.user["id"]
    if sec.action_limiter.blocked(("topup", uid)):
        flash("طلبات شحن كتير في وقت قصير. استنى شوية.", "error")
        return redirect(url_for("shop.wallet_page"))
    sec.action_limiter.hit(("topup", uid))
    method = request.form.get("method")
    amount = parse_money(request.form.get("amount"), MIN_TOPUP, MAX_TOPUP)
    from_number = clean_text(norm_digits(request.form.get("from_number")), 60).replace(" ", "")
    if method not in PAYMENT_MAP:
        flash("اختار طريقة الدفع.", "error")
    elif not (PHONE_RE.match(from_number) if method != "instapay" else 5 <= len(from_number) <= 60):
        flash("اكتب الرقم اللي حوّلت منه (موبايل من 11 رقم" + (" أو حساب إنستا باي)." if method == "instapay" else ")."), "error")
    elif not _payment_numbers(db).get(method):
        flash("طريقة الدفع دي مش متاحة حالياً (مفيش رقم تحويل). اختار طريقة تانية.", "error")
    elif amount is None:
        flash(f"اكتب مبلغ صحيح بين {fmt_money(MIN_TOPUP)} و {fmt_money(MAX_TOPUP)}.", "error")
    elif db.execute("SELECT COUNT(*) FROM topups WHERE user_id=? AND status='pending'", (uid,)).fetchone()[0] >= 5:
        flash("عندك 5 طلبات شحن لسه قيد المراجعة. استنى لما الإدارة تراجعهم.", "error")
    else:
        try:
            name, digest = save_image(request.files.get("proof"), "proofs", max_side=1600)
        except UploadError as e:
            flash(str(e), "error")
            return redirect(url_for("shop.wallet_page"))
        try:
            with tx(db):
                db.execute("INSERT INTO topups (user_id, method, amount, proof_file, proof_hash, from_number) VALUES (?,?,?,?,?,?)",
                           (uid, method, amount, name, digest, from_number))
                notify_admins(db, "طلب شحن جديد", f"{g.user['name']} · {fmt_money(amount)} · من {from_number}", "/admin/topups")
            flash("تم إرسال طلب الشحن. هيتراجع وينضاف لرصيدك بعد التأكيد.", "ok")
        except Exception as e:
            delete_image("proofs", name)
            if "UNIQUE" in str(e):
                flash("صورة التحويل دي اتستخدمت قبل كده.", "error")
            else:
                raise
    return redirect(url_for("shop.wallet_page"))
