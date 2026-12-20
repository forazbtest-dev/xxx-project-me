"""دردشة العميل مع الصيدلية / السوبر ماركت: رسائل، صور من المتجر، وفاتورة بتتدفع من المحفظة."""
from pathlib import Path

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request,
                   send_from_directory, url_for)

from .. import security as sec
from .. import wallet
from ..config import (CHAT_CUSTOMER_IMAGES, CHAT_PAGE_SIZE, CHAT_STORE_TYPES, CUSTOMER_FEE_PCT, INVOICE_MAX,
                      INVOICE_MIN, MAX_PENDING_INVOICES, STORE_FEE_PCT)
from ..db import get_db, tx
from ..notify import notify
from ..uploads import UploadError, delete_image, save_image
from ..utils import clean_text, fmt_money, now_str, parse_money, pct_fee

bp = Blueprint("chat", __name__)
chat_user = sec.login_required("customer", "store")


def _chat_or_404(db, cid):
    row = db.execute(
        """SELECT c.*, cu.name AS customer_name, cu.address AS customer_address, cu.balance AS customer_balance,
                  s.name AS store_name, s.store_type, s.profile_image AS store_image
           FROM chats c JOIN users cu ON cu.id=c.customer_id JOIN users s ON s.id=c.store_id WHERE c.id=?""", (cid,)).fetchone()
    if not row or g.user["id"] not in (row["customer_id"], row["store_id"]):
        abort(404)
    return row


def _is_store():
    return g.user["role"] == "store"


def _messages(db, cid, limit=CHAT_PAGE_SIZE, before=None):
    sql, args = "SELECT * FROM chat_messages WHERE chat_id=?", [cid]
    if before:
        sql += " AND id<?"
        args.append(before)
    rows = db.execute(sql + " ORDER BY id DESC LIMIT ?", (*args, limit + 1)).fetchall()
    more = len(rows) > limit
    return list(reversed(rows[:limit])), more


def _invoice_view(m, chat):
    """أرقام الفاتورة للعرض: الضريبة والإجمالي، وهل رصيد العميل يكفي."""
    fee = pct_fee(m["amount"], CUSTOMER_FEE_PCT)
    return {"fee": fee, "total": m["amount"] + fee, "enough": chat["customer_balance"] >= m["amount"] + fee}


def _render_messages(chat, msgs, more):
    return render_template("chat/_messages.html", chat=chat, msgs=msgs, more=more, inv=lambda m: _invoice_view(m, chat))


def _bump(db, cid, mid, sender_is_store):
    """تحديث عدّاد التغيير (rev) وآخر رسالة، وعلامة القراءة للمُرسل."""
    col = "store_read" if sender_is_store else "customer_read"
    db.execute(f"UPDATE chats SET rev=rev+1, last_msg_id=MAX(last_msg_id, ?), {col}=MAX({col}, ?) WHERE id=?", (mid, mid, cid))


# ---------------- القائمة والبدء ----------------
@bp.route("/chats")
@chat_user
def chats():
    db = get_db()
    me, store = g.user["id"], _is_store()
    mine, other, readcol = ("store_id", "customer_id", "store_read") if store else ("customer_id", "store_id", "customer_read")
    rows = db.execute(f"""
        SELECT c.id, c.last_msg_id, c.{readcol} AS my_read, u.name AS other_name, u.profile_image, u.store_type,
               m.kind, m.body, m.created_at, m.sender_id, m.amount
        FROM chats c JOIN users u ON u.id=c.{other}
        LEFT JOIN chat_messages m ON m.id=c.last_msg_id
        WHERE c.{mine}=? ORDER BY c.last_msg_id DESC LIMIT 100""", (me,)).fetchall()
    return render_template("chat/list.html", rows=rows)


@bp.route("/chat/start/<int:store_id>", methods=["POST"])
@sec.login_required("customer")
def start(store_id):
    db = get_db()
    st = db.execute("SELECT id, name, store_type FROM users WHERE id=? AND role='store' AND is_active=1", (store_id,)).fetchone()
    if not st:   # الدردشة والفواتير متاحة مع كل أنواع المتاجر
        abort(404)
    with tx(db):
        db.execute("INSERT OR IGNORE INTO chats (customer_id, store_id) VALUES (?,?)", (g.user["id"], store_id))
        cid = db.execute("SELECT id FROM chats WHERE customer_id=? AND store_id=?", (g.user["id"], store_id)).fetchone()[0]
    return redirect(url_for("chat.room", cid=cid))


# ---------------- غرفة الدردشة ----------------
@bp.route("/chat/<int:cid>")
@chat_user
def room(cid):
    db = get_db()
    chat = _chat_or_404(db, cid)
    msgs, more = _messages(db, cid)
    store = _is_store()
    readcol = "store_read" if store else "customer_read"
    if chat[readcol] < chat["last_msg_id"]:
        with tx(db):
            db.execute(f"UPDATE chats SET {readcol}=last_msg_id WHERE id=?", (cid,))
    db.execute("UPDATE notifications SET is_read=1 WHERE user_id=? AND is_read=0 AND url=?", (g.user["id"], f"/chat/{cid}"))
    pending = db.execute("SELECT COUNT(*) FROM chat_messages WHERE chat_id=? AND kind='invoice' AND status='pending'", (cid,)).fetchone()[0]
    return render_template("chat/room.html", chat=chat, html=_render_messages(chat, msgs, more), store=store,
                           can_image=store or CHAT_CUSTOMER_IMAGES, pending=pending, inv_min=INVOICE_MIN // 100,
                           inv_max=INVOICE_MAX // 100)


@bp.route("/chat/<int:cid>/poll")
@chat_user
def poll(cid):
    """خفيف: لو مفيش تغيير بيرد {same:true} (استعلام واحد بالمفتاح). لو فيه، بيرجّع HTML الرسائل."""
    if sec.chat_poll_limiter.blocked(("chat-poll", g.user["id"])):
        return jsonify(same=True, limited=True), 429
    sec.chat_poll_limiter.hit(("chat-poll", g.user["id"]))
    db = get_db()
    row = db.execute("SELECT rev, last_msg_id FROM chats WHERE id=? AND (customer_id=? OR store_id=?)",
                     (cid, g.user["id"], g.user["id"])).fetchone()
    if not row:
        abort(404)
    if request.args.get("rev", type=int) == row["rev"]:
        return jsonify(same=True)
    chat = _chat_or_404(db, cid)
    msgs, more = _messages(db, cid)
    readcol = "store_read" if _is_store() else "customer_read"
    if chat[readcol] < chat["last_msg_id"]:
        with tx(db):
            db.execute(f"UPDATE chats SET {readcol}=last_msg_id WHERE id=?", (cid,))
    last = msgs[-1] if msgs else None
    return jsonify(same=False, rev=row["rev"], html=_render_messages(chat, msgs, more),
                   incoming=bool(last and last["sender_id"] != g.user["id"]),
                   pending=sum(1 for m in msgs if m["kind"] == "invoice" and m["status"] == "pending"))


@bp.route("/chat/<int:cid>/older")
@chat_user
def older(cid):
    db = get_db()
    chat = _chat_or_404(db, cid)
    before = request.args.get("before", type=int) or 0
    msgs, more = _messages(db, cid, before=before)
    return jsonify(html=_render_messages(chat, msgs, more), more=more)


# ---------------- الإرسال ----------------
def _guard():
    if sec.chat_send_limiter.blocked(("chat-send", g.user["id"])):
        abort(429)
    sec.chat_send_limiter.hit(("chat-send", g.user["id"]))


def _reply(db, cid, ok=True, msg=None):
    """الرد: JSON للتحديث الفوري بدون ريفرش، أو رجوع عادي لو JS مش شغال."""
    if sec.is_fetch() or request.headers.get("Accept", "").startswith("application/json"):
        rev = db.execute("SELECT rev FROM chats WHERE id=?", (cid,)).fetchone()[0]
        return jsonify(ok=ok, message=msg or "", rev=rev), (200 if ok else 400)
    if msg:
        flash(msg, "ok" if ok else "error")
    return redirect(url_for("chat.room", cid=cid))


def _label():
    """اسم المرسل لإشعار الجهاز: 🍴 اسم المطعم / 💊 الصيدلية / 🛒 السوبر ماركت / 👤 العميل."""
    if _is_store():
        return {"restaurant": "🍴", "pharmacy": "💊", "market": "🛒"}.get(g.user["store_type"], "🏪") + " " + g.user["name"]
    return "👤 " + g.user["name"]


def _notify_other(db, chat, title, body, push_body=None):
    other = chat["customer_id"] if _is_store() else chat["store_id"]
    notify(db, other, title, body, f"/chat/{chat['id']}", "chat", push=(_label(), push_body if push_body is not None else body),
           tag=f"chat-{chat['id']}")


@bp.route("/chat/<int:cid>/send", methods=["POST"])
@chat_user
def send(cid):
    db = get_db()
    chat = _chat_or_404(db, cid)
    _guard()
    body = clean_text(request.form.get("body"), 800)
    f = request.files.get("image")
    has_img = bool(f and f.filename)
    if has_img and not (_is_store() or CHAT_CUSTOMER_IMAGES):
        return _reply(db, cid, False, "رفع الصور متاح للمتجر بس.")
    if not body and not has_img:
        return _reply(db, cid, False, "اكتب رسالة الأول.")
    name = None
    if has_img:
        try:
            name, _ = save_image(f, "chat", 720, 70)
        except UploadError as e:
            return _reply(db, cid, False, str(e))
    try:
        with tx(db):
            cur = db.execute("INSERT INTO chat_messages (chat_id, sender_id, kind, body, image) VALUES (?,?,?,?,?)",
                             (cid, g.user["id"], "image" if name else "text", body, name))
            _bump(db, cid, cur.lastrowid, _is_store())
            _notify_other(db, chat, f"رسالة جديدة من {g.user['name']}", ("📷 صورة " + body) if name else body[:100],
                          ("📷 " + (body or "صورة")) if name else body)
    except Exception:
        if name:
            delete_image("chat", name)
        raise
    return _reply(db, cid)


@bp.route("/chat/<int:cid>/invoice", methods=["POST"])
@sec.login_required("store")
def invoice(cid):
    """المتجر بيرفع قيمة الفاتورة + صورتها، وبيوصل للعميل عشان يراجعها ويأكدها."""
    db = get_db()
    chat = _chat_or_404(db, cid)
    _guard()
    if chat["store_id"] != g.user["id"]:
        abort(404)
    amount = parse_money(request.form.get("amount"), INVOICE_MIN, INVOICE_MAX)
    note = clean_text(request.form.get("body"), 300)
    if amount is None:
        return _reply(db, cid, False, f"اكتب قيمة الفاتورة بالجنيه (من {INVOICE_MIN // 100} لـ {INVOICE_MAX // 100:,}).")
    if db.execute("SELECT COUNT(*) FROM chat_messages WHERE chat_id=? AND kind='invoice' AND status='pending'", (cid,)).fetchone()[0] >= MAX_PENDING_INVOICES:
        return _reply(db, cid, False, f"عندك {MAX_PENDING_INVOICES} فواتير مستنية تأكيد العميل. استنى أو ألغي واحدة.")
    try:
        name, _ = save_image(request.files.get("image"), "chat", 900, 72)
    except UploadError as e:
        return _reply(db, cid, False, "لازم ترفع صورة الفاتورة. " + str(e))
    try:
        with tx(db):
            cur = db.execute("INSERT INTO chat_messages (chat_id, sender_id, kind, body, image, amount, status) VALUES (?,?,?,?,?,?,'pending')",
                             (cid, g.user["id"], "invoice", note, name, amount))
            _bump(db, cid, cur.lastrowid, True)
            _notify_other(db, chat, f"فاتورة جديدة من {g.user['name']}", f"قيمتها {fmt_money(amount)} · راجعها وأكّد الدفع",
                          f"🧾 فاتورة بقيمة {fmt_money(amount)} · راجعها وأكّد الدفع من الدردشة")
    except Exception:
        delete_image("chat", name)
        raise
    return _reply(db, cid, True, "اتبعتت الفاتورة للعميل ✓")


@bp.route("/chat/<int:cid>/invoice/<int:mid>/<action>", methods=["POST"])
@chat_user
def invoice_action(cid, mid, action):
    if action not in ("pay", "cancel"):
        abort(404)
    db = get_db()
    chat = _chat_or_404(db, cid)
    _guard()
    if action == "pay" and _is_store():
        abort(403)
    msg, ok = "", True
    try:
        with tx(db):
            m = db.execute("SELECT * FROM chat_messages WHERE id=? AND chat_id=? AND kind='invoice'", (mid, cid)).fetchone()
            if not m:
                abort(404)
            if m["status"] != "pending":
                return _reply(db, cid, False, "الفاتورة دي اتعالجت قبل كده.")
            if action == "cancel":
                db.execute("UPDATE chat_messages SET status='cancelled' WHERE id=? AND status='pending'", (mid,))
                _bump(db, cid, chat["last_msg_id"], _is_store())
                _notify_other(db, chat, "فاتورة اتلغت", f"{g.user['name']} ألغى فاتورة بقيمة {fmt_money(m['amount'])}")
                msg = "تم إلغاء الفاتورة."
            else:
                fee = pct_fee(m["amount"], CUSTOMER_FEE_PCT)
                total = m["amount"] + fee
                store_fee = pct_fee(m["amount"], STORE_FEE_PCT)
                # أول ما العميل يأكد: الخصم من محفظته (لو الرصيد مش كفاية بيترفض ومفيش حاجة بتتغير)
                upd = db.execute("UPDATE chat_messages SET status='paid' WHERE id=? AND status='pending'", (mid,))
                if upd.rowcount != 1:
                    return _reply(db, cid, False, "الفاتورة دي اتعالجت قبل كده.")
                cur = db.execute(
                    """INSERT INTO orders (customer_id, store_id, status, subtotal, customer_fee, total, store_fee, address, note)
                       VALUES (?,?,'accepted',?,?,?,?,?,?)""",
                    (chat["customer_id"], chat["store_id"], m["amount"], fee, total, store_fee,
                     chat["customer_address"] or "—", f"فاتورة من الدردشة #{mid}"))
                oid = cur.lastrowid
                db.execute("INSERT INTO order_items (order_id, name, unit_price, qty) VALUES (?,?,?,1)", (oid, f"فاتورة {chat['store_name']}", m["amount"]))
                wallet.apply(db, chat["customer_id"], -total, "order", oid, f"فاتورة من {chat['store_name']} (طلب #{oid})")
                db.execute("UPDATE chat_messages SET order_id=? WHERE id=?", (oid, mid))
                _bump(db, cid, chat["last_msg_id"], False)
                notify(db, chat["store_id"], f"✅ العميل دفع الفاتورة (طلب #{oid})", f"{chat['customer_name']} · {fmt_money(m['amount'])}", f"/chat/{cid}", "order")
                msg = f"تم الدفع ✓ اتخصم {fmt_money(total)} من محفظتك."
    except wallet.InsufficientFunds:
        return _reply(db, cid, False, "رصيدك مش كفاية. اشحن محفظتك الأول وارجع أكّد الفاتورة.")
    return _reply(db, cid, ok, msg)


# ---------------- صور الدردشة (للطرفين والإدارة بس) ----------------
@bp.route("/media/chat/<name>")
@sec.login_required()
def chat_image(name):
    db = get_db()
    row = db.execute("""SELECT c.customer_id, c.store_id FROM chat_messages m JOIN chats c ON c.id=m.chat_id
                        WHERE m.image=? LIMIT 1""", (name,)).fetchone()
    if not row or (g.user["role"] != "admin" and g.user["id"] not in (row["customer_id"], row["store_id"])):
        abort(404)
    resp = send_from_directory(Path(current_app.config["UPLOAD_DIR"]) / "chat", name, mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "private, max-age=86400, immutable"   # الاسم عشوائي فمفيش خطر من التخزين المؤقت
    return resp
