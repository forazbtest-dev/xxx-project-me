"""مشترك: الفاتورة، الشكاوى، عرض الصور بصلاحيات."""
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request, send_from_directory, url_for

from .. import images
from .. import security as sec
from ..db import get_db, tx
from ..notify import notify, notify_admins
from ..utils import clean_text

bp = Blueprint("common", __name__)


_IMG_CACHE = "public, max-age=31536000, immutable"


def _valid_name(name: str) -> bool:
    # أسماء الملفات عشوائية 32 حرف hex فقط
    return len(name) == 36 and name.endswith(".jpg") and all(c in "0123456789abcdef" for c in name[:32])


def _serve_image(kind: str, name: str):
    if not _valid_name(name):
        abort(404)
    root = Path(current_app.config["UPLOAD_DIR"])
    w = request.args.get("w", type=int)
    resp = None
    if w:  # نسخة بحجم/جودة مناسبة للجهاز بدل الأصل (بتوفّر 70-90% من البيانات)
        p = request.args.get("p", "i")
        p = p if p in images.PROFILES else "i"
        webp = "image/webp" in request.headers.get("Accept", "")
        try:
            path = images.build_variant(root, kind, name, images.snap(w), p, webp)
            resp = send_from_directory(path.parent, path.name, mimetype="image/webp" if webp else "image/jpeg")
            resp.vary.add("Accept")
        except Exception:  # الملف الأصلي مش موجود أو تالف: نرجّع الأصل بدل ما الصورة تختفي
            resp = None
    if resp is None:
        resp = send_from_directory(root / kind, name, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = _IMG_CACHE
    return resp


@bp.route("/media/products/<name>")
def product_image(name):
    return _serve_image("products", name)


@bp.route("/media/menus/<name>")
def menu_image(name):
    return _serve_image("menus", name)


@bp.route("/media/stores/<name>")
def store_image(name):
    return _serve_image("stores", name)


@bp.route("/media/proofs/<name>")
@sec.login_required("customer", "admin")
def proof_image(name):
    db = get_db()
    row = db.execute("SELECT user_id FROM topups WHERE proof_file=?", (name,)).fetchone()
    if not row or (g.user["role"] != "admin" and row["user_id"] != g.user["id"]):
        abort(404)
    resp = send_from_directory(Path(current_app.config["UPLOAD_DIR"]) / "proofs", name, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@bp.route("/order/<int:oid>")
@sec.login_required()
def order_view(oid):
    db = get_db()
    o = db.execute("""SELECT o.*, s.name AS store_name, s.phone AS store_phone, s.profile_image AS store_image,
                             c.name AS customer_name, c.phone AS customer_phone
                      FROM orders o JOIN users s ON s.id=o.store_id JOIN users c ON c.id=o.customer_id WHERE o.id=?""", (oid,)).fetchone()
    if not o:
        abort(404)
    role = g.user["role"]
    if not (role == "admin" or (role == "customer" and o["customer_id"] == g.user["id"])
            or (role == "store" and o["store_id"] == g.user["id"])):
        abort(404)  # 404 بدل 403 عشان ما نكشفش وجود الطلب
    items = db.execute("SELECT * FROM order_items WHERE order_id=?", (oid,)).fetchall()
    messages = []
    if role in ("customer", "store"):
        messages = db.execute("""SELECT * FROM (
                SELECT m.id, m.body, m.created_at, m.sender_id, u.name AS sender_name, u.role AS sender_role
                FROM order_messages m JOIN users u ON u.id=m.sender_id
                WHERE m.order_id=? ORDER BY m.id DESC LIMIT 80
            ) ORDER BY id ASC""", (oid,)).fetchall()
    return render_template("common/order.html", o=o, items=items, messages=messages)


@bp.route("/order/<int:oid>/messages", methods=["POST"])
@sec.login_required("customer", "store")
def order_message(oid):
    db = get_db()
    o = db.execute("SELECT id, customer_id, store_id FROM orders WHERE id=?", (oid,)).fetchone()
    if not o or not ((g.user["role"] == "customer" and o["customer_id"] == g.user["id"])
                     or (g.user["role"] == "store" and o["store_id"] == g.user["id"])):
        abort(404)
    if sec.action_limiter.blocked(("order-chat", g.user["id"])):
        abort(429)
    body = clean_text(request.form.get("body"), 800)
    if not body:
        flash("اكتب رسالتك الأول.", "error")
        return redirect(url_for("common.order_view", oid=oid))
    sec.action_limiter.hit(("order-chat", g.user["id"]))
    recipient = o["store_id"] if g.user["role"] == "customer" else o["customer_id"]
    with tx(db):
        db.execute("INSERT INTO order_messages (order_id, sender_id, body) VALUES (?,?,?)", (oid, g.user["id"], body))
        icon = {"restaurant": "🍴", "pharmacy": "💊", "market": "🛒"}.get(g.user["store_type"], "🏪") if g.user["role"] == "store" else "👤"
        notify(db, recipient, f"رسالة جديدة على الطلب #{oid}", f"{g.user['name']}: {body[:100]}", f"/order/{oid}", "chat",
               push=(f"{icon} {g.user['name']} · طلب #{oid}", body), tag=f"order-{oid}")
    return redirect(url_for("common.order_view", oid=oid))


def _my_orders(db, uid, role):
    """طلبات المستخدم (كعميل أو كمتجر): الشكوى مسموحة بس لصاحب طلب."""
    col, other = ("customer_id", "store_id") if role == "customer" else ("store_id", "customer_id")
    return db.execute(f"""SELECT o.id, o.created_at, o.status, u.name AS other_name FROM orders o
                          JOIN users u ON u.id=o.{other} WHERE o.{col}=? ORDER BY o.id DESC LIMIT 40""", (uid,)).fetchall()


@bp.route("/complaints", methods=["GET", "POST"])
@sec.login_required("customer", "store")
def complaints():
    db = get_db()
    uid = g.user["id"]
    my_orders = _my_orders(db, uid, g.user["role"])
    if request.method == "POST":
        subject = clean_text(request.form.get("subject"), 80)
        body = clean_text(request.form.get("body"), 1500)
        oid = request.form.get("order_id", type=int)
        if not my_orders:
            flash("مش هتقدر تقدّم شكوى إلا لما يكون عندك طلب.", "error")
        elif oid not in {o["id"] for o in my_orders}:
            flash("اختار الطلب اللي الشكوى بخصوصه (لازم يكون طلبك انت).", "error")
        elif len(subject) < 3 or len(body) < 10:
            flash("اكتب عنوان وتفاصيل الشكوى (10 حروف على الأقل).", "error")
        elif db.execute("SELECT COUNT(*) FROM complaints WHERE user_id=? AND status='open'", (uid,)).fetchone()[0] >= 5:
            flash("عندك 5 شكاوى مفتوحة. استنى الرد عليهم الأول.", "error")
        else:
            with tx(db):
                db.execute("INSERT INTO complaints (user_id, subject, body, order_id) VALUES (?,?,?,?)", (uid, subject, body, oid))
                notify_admins(db, "شكوى جديدة", f"{g.user['name']} (طلب #{oid}): {subject}", "/admin/complaints", "complaint")
            flash("تم إرسال الشكوى للإدارة.", "ok")
        return redirect(url_for("common.complaints"))
    rows = db.execute("SELECT * FROM complaints WHERE user_id=? ORDER BY id DESC LIMIT 30", (uid,)).fetchall()
    return render_template("common/complaints.html", complaints=rows, my_orders=my_orders)


# ---------------- الإشعارات ----------------
@bp.route("/notifications")
@sec.login_required()
def notifications():
    rows = get_db().execute("SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 60", (g.user["id"],)).fetchall()
    return render_template("common/notifications.html", rows=rows)


@bp.route("/notifications/poll")
@sec.login_required()
def notif_poll():
    """خفيف جداً: بيرد بعدد غير المقروء وأي إشعارات أحدث من `after`."""
    after = request.args.get("after", type=int, default=0)
    if sec.poll_limiter.blocked(("poll", g.user["id"])):
        return jsonify(unread=0, items=[], limited=True), 429
    sec.poll_limiter.hit(("poll", g.user["id"]))
    db = get_db()
    unread = db.execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND is_read=0", (g.user["id"],)).fetchone()[0]
    items = db.execute("SELECT id, title, body, url FROM notifications WHERE user_id=? AND id>? ORDER BY id LIMIT 5",
                       (g.user["id"], after)).fetchall()
    chats = 0
    if g.user["role"] in ("customer", "store"):
        col, rd = ("customer_id", "customer_read") if g.user["role"] == "customer" else ("store_id", "store_read")
        chats = db.execute(f"SELECT COUNT(*) FROM chats WHERE {col}=? AND last_msg_id > {rd}", (g.user["id"],)).fetchone()[0]
    from ..notify import latest_release
    return jsonify(unread=unread, chats=chats, items=[dict(r) for r in items], rel=latest_release(db))


@bp.route("/notifications/<int:nid>/open", methods=["POST"])
@sec.login_required()
def notif_open(nid):
    db = get_db()
    with tx(db):
        n = db.execute("SELECT * FROM notifications WHERE id=? AND user_id=?", (nid, g.user["id"])).fetchone()
        if not n:
            abort(404)
        db.execute("UPDATE notifications SET is_read=1 WHERE id=?", (nid,))
    return redirect(sec.safe_next(n["url"], url_for("common.notifications")))


@bp.route("/notifications/read-all", methods=["POST"])
@sec.login_required()
def notif_read_all():
    db = get_db()
    with tx(db):
        db.execute("UPDATE notifications SET is_read=1 WHERE user_id=? AND is_read=0", (g.user["id"],))
    return redirect(url_for("common.notifications"))
