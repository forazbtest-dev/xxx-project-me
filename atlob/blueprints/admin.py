"""لوحة الأدمن: إحصائيات، شكاوى، طلبات الشحن (مع الصور)، طلبات السحب، المستخدمين، إعدادات الدفع."""
import hashlib
import time
import secrets
from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, abort, flash, g, redirect, render_template, request, url_for

from .. import cache
from .. import security as sec
from .. import push as push_mod
from .. import wallet
from ..config import MAX_TOPUP, ONLINE_SECONDS, SUSPEND_HOURS
from ..db import get_db, tx
from ..notify import notify
from ..utils import PAYMENT_MAP, norm_phone, cairo_day_bounds, clean_text, fmt_money, norm_digits, now_str, parse_money, to_cairo

bp = Blueprint("admin", __name__, url_prefix="/admin")
admin_only = sec.login_required("admin")


def _scalar(db, sql, args=()):
    return db.execute(sql, args).fetchone()[0] or 0


@bp.route("/")
@admin_only
def dashboard():
    db = get_db()
    s, e = cairo_day_bounds(0)
    sold = "status IN ('pending','accepted','delivered')"  # الطلبات الفعلية (بدون الملغي/المرفوض)
    today = db.execute(f"""SELECT COUNT(*) n, COALESCE(SUM(subtotal),0) sales, COALESCE(AVG(subtotal),0) avg_order,
                           COALESCE(SUM(customer_fee),0) cfee FROM orders WHERE {sold} AND created_at>=? AND created_at<?""", (s, e)).fetchone()
    today_store_fee = _scalar(db, "SELECT SUM(store_fee) FROM orders WHERE status='delivered' AND created_at>=? AND created_at<?", (s, e))

    # آخر 7 أيام (بتوقيت القاهرة)
    days = []
    for i in range(6, -1, -1):
        ds, de = cairo_day_bounds(i)
        r = db.execute(f"SELECT COUNT(*) n, COALESCE(SUM(subtotal),0) sales FROM orders WHERE {sold} AND created_at>=? AND created_at<?", (ds, de)).fetchone()
        days.append({"label": to_cairo(ds).strftime("%m-%d"), "n": r["n"], "sales": r["sales"],
                     "avg": (r["sales"] // r["n"]) if r["n"] else 0})
    week_sales = sum(d["sales"] for d in days)

    stats = {
        "today": today, "today_fees": today["cfee"] + today_store_fee,
        "week_avg_daily": week_sales // 7,
        "total_fees": _scalar(db, "SELECT SUM(customer_fee) FROM orders WHERE status='delivered'")
                      + _scalar(db, "SELECT SUM(store_fee) FROM orders WHERE status='delivered'"),
        "avg_store_withdraw": _scalar(db, "SELECT AVG(amount) FROM withdrawals WHERE status='approved'"),
        "avg_customer_topup": _scalar(db, "SELECT AVG(COALESCE(approved_amount, amount)) FROM topups WHERE status='approved'"),
        "pending_stores": _scalar(db, "SELECT COUNT(*) FROM users WHERE role='store' AND approval='pending'"),
        "open_complaints": _scalar(db, "SELECT COUNT(*) FROM complaints WHERE status='open'"),
        "pending_topups": _scalar(db, "SELECT COUNT(*) FROM topups WHERE status='pending'"),
        "pending_withdrawals": _scalar(db, "SELECT COUNT(*) FROM withdrawals WHERE status='pending'"),
        "customers": _scalar(db, "SELECT COUNT(*) FROM users WHERE role='customer'"),
        "stores": _scalar(db, "SELECT COUNT(*) FROM users WHERE role='store' AND approval='approved'"),
        "held": _scalar(db, "SELECT SUM(balance) FROM users WHERE role!='admin'"),
    }
    stats["online"] = _online_stats(db)
    top = db.execute(f"""SELECT u.name, COUNT(*) n, SUM(o.subtotal) sales FROM orders o JOIN users u ON u.id=o.store_id
                         WHERE o.{sold} GROUP BY o.store_id ORDER BY sales DESC LIMIT 5""").fetchall()
    return render_template("admin/dashboard.html", st=stats, days=days, top=top)


# ---------------- الشكاوى ----------------
@bp.route("/complaints", methods=["GET", "POST"])
@admin_only
def complaints():
    db = get_db()
    if request.method == "POST":
        try:
            cid = int(request.form.get("id", ""))
        except ValueError:
            abort(400)
        reply = clean_text(request.form.get("reply"), 1500)
        close = request.form.get("close") == "1"
        with tx(db):
            row = db.execute("SELECT user_id FROM complaints WHERE id=?", (cid,)).fetchone()
            db.execute("""UPDATE complaints SET admin_reply=?, status=?, replied_at=? WHERE id=?""",
                       (reply, "closed" if close else "open", now_str(), cid))
            if row and reply:
                notify(db, row["user_id"], "رد الإدارة على شكواك", reply[:120], "/complaints", "complaint")
        flash("تم حفظ الرد.", "ok")
        return redirect(url_for("admin.complaints", status=request.args.get("status", "open")))
    status = request.args.get("status", "open")
    where, args = ("WHERE c.status=?", (status,)) if status in ("open", "closed") else ("", ())
    rows = db.execute(f"""SELECT c.*, u.name, u.phone, u.role FROM complaints c JOIN users u ON u.id=c.user_id
                          {where} ORDER BY c.id DESC LIMIT 100""", args).fetchall()
    return render_template("admin/complaints.html", rows=rows, status=status)


# ---------------- طلبات الشحن ----------------
@bp.route("/topups")
@admin_only
def topups():
    db = get_db()
    status = request.args.get("status", "pending")
    where, args = ("WHERE t.status=?", (status,)) if status in ("pending", "approved", "rejected") else ("", ())
    rows = db.execute(f"""SELECT t.*, u.name, u.phone FROM topups t JOIN users u ON u.id=t.user_id
                          {where} ORDER BY t.id DESC LIMIT 100""", args).fetchall()
    return render_template("admin/topups.html", rows=rows, status=status)


@bp.route("/topups/<int:tid>/<action>", methods=["POST"])
@admin_only
def topup_action(tid, action):
    if action not in ("approve", "reject"):
        abort(404)
    db = get_db()
    note = clean_text(request.form.get("note"), 200)
    with tx(db):
        t = db.execute("SELECT * FROM topups WHERE id=?", (tid,)).fetchone()
        if not t:
            abort(404)
        if action == "approve":
            amount = parse_money(request.form.get("amount"), 1, MAX_TOPUP) or None
            if amount is None:
                flash("المبلغ غير صحيح.", "error")
                return redirect(url_for("admin.topups"))
            cur = db.execute("UPDATE topups SET status='approved', approved_amount=?, admin_note=?, decided_at=? WHERE id=? AND status='pending'",
                             (amount, note, now_str(), tid))
            if cur.rowcount == 1:
                wallet.apply(db, t["user_id"], amount, "topup", tid, f"شحن رصيد #{tid} ({PAYMENT_MAP.get(t['method'], '')})")
                sec.audit("topup_approve", f"#{tid} user={t['user_id']} amount={amount} requested={t['amount']}")
                notify(db, t["user_id"], "تم قبول شحن رصيدك ✓", f"أُضيف {fmt_money(amount)} لمحفظتك", "/wallet", "wallet")
                flash(f"تم قبول الشحن وإضافة {fmt_money(amount)} للعميل.", "ok")
            else:
                flash("الطلب ده اتراجع قبل كده.", "error")
        else:
            cur = db.execute("UPDATE topups SET status='rejected', admin_note=?, decided_at=? WHERE id=? AND status='pending'",
                             (note, now_str(), tid))
            flash("تم رفض الطلب." if cur.rowcount == 1 else "الطلب ده اتراجع قبل كده.", "ok" if cur.rowcount == 1 else "error")
            if cur.rowcount == 1:
                sec.audit("topup_reject", f"#{tid} user={t['user_id']}")
                notify(db, t["user_id"], "تم رفض طلب الشحن", note or "راجع صورة التحويل وجرّب تاني", "/wallet", "wallet")
    return redirect(url_for("admin.topups"))


# ---------------- طلبات السحب ----------------
@bp.route("/withdrawals")
@admin_only
def withdrawals():
    db = get_db()
    status = request.args.get("status", "pending")
    where, args = ("WHERE w.status=?", (status,)) if status in ("pending", "approved", "rejected") else ("", ())
    rows = db.execute(f"""SELECT w.*, u.name, u.phone, u.store_type, u.service_name, u.balance AS current_balance FROM withdrawals w JOIN users u ON u.id=w.user_id
                          {where} ORDER BY w.id DESC LIMIT 100""", args).fetchall()
    return render_template("admin/withdrawals.html", rows=rows, status=status)


@bp.route("/withdrawals/<int:wid>/<action>", methods=["POST"])
@admin_only
def withdrawal_action(wid, action):
    if action not in ("approve", "reject"):
        abort(404)
    db = get_db()
    note = clean_text(request.form.get("note"), 200)
    with tx(db):
        w = db.execute("SELECT * FROM withdrawals WHERE id=?", (wid,)).fetchone()
        if not w:
            abort(404)
        new = "approved" if action == "approve" else "rejected"
        cur = db.execute("UPDATE withdrawals SET status=?, admin_note=?, decided_at=? WHERE id=? AND status='pending'",
                         (new, note, now_str(), wid))
        if cur.rowcount != 1:
            flash("الطلب ده اتراجع قبل كده.", "error")
        elif action == "approve":
            sec.audit("withdraw_approve", f"#{wid} user={w['user_id']} amount={w['amount']}")
            notify(db, w["user_id"], "تم قبول طلب السحب ✓", f"{fmt_money(w['amount'])} · {note}".strip(" ·"), "/store/wallet", "wallet")
            flash("تم قبول السحب. حوّل المبلغ للمتجر على الرقم المكتوب.", "ok")
        elif action == "reject":  # المبلغ كان محجوز، يرجع للمتجر
            sec.audit("withdraw_reject", f"#{wid} user={w['user_id']}")
            notify(db, w["user_id"], "تم رفض طلب السحب", f"اتسترد {fmt_money(w['amount'])} لمحفظتك. {note}".strip(), "/store/wallet", "wallet")
            wallet.apply(db, w["user_id"], w["amount"], "withdraw_refund", wid, f"استرداد سحب #{wid} مرفوض")
            flash("تم رفض السحب وإرجاع المبلغ لمحفظة المتجر.", "ok")
    return redirect(url_for("admin.withdrawals"))


# ---------------- المستخدمين ----------------
@bp.route("/users")
@admin_only
def users():
    db = get_db()
    role = request.args.get("role", "store")
    role = role if role in ("customer", "store") else "store"
    status = request.args.get("status", "all")
    status = status if status in ("active", "suspended", "banned") else "all"
    cond = {"all": "1", "active": "is_active = 1",
            "suspended": "is_active = 0 AND suspended_until IS NOT NULL AND banned = 0",
            "banned": "is_active = 0 AND (banned = 1 OR suspended_until IS NULL)"}[status]
    rows = db.execute(f"""SELECT *, CASE WHEN suspended_until IS NOT NULL AND banned = 0
                                         THEN CAST((julianday(suspended_until) - julianday('now')) * 86400 AS INTEGER) END AS rem_secs
                          FROM users WHERE role=? AND approval='approved' AND {cond} ORDER BY id DESC LIMIT 200""", (role,)).fetchall()
    c = db.execute("""SELECT COUNT(*), COALESCE(SUM(is_active = 1), 0),
                             COALESCE(SUM(is_active = 0 AND suspended_until IS NOT NULL AND banned = 0), 0),
                             COALESCE(SUM(is_active = 0 AND (banned = 1 OR suspended_until IS NULL)), 0)
                      FROM users WHERE role=? AND approval='approved'""", (role,)).fetchone()
    counts = {"all": c[0], "active": c[1], "suspended": c[2], "banned": c[3]}
    return render_template("admin/users.html", rows=rows, role=role, status=status, counts=counts)



def _online_stats(db):
    """عدد المتصلين دلوقتي (آخر نشاط خلال ONLINE_SECONDS) مقسّم بالنوع."""
    since = int(time.time()) - ONLINE_SECONDS
    out = {"total": 0, "customers": 0, "stores": 0, "admins": 0}
    for r in db.execute("SELECT role, COUNT(*) n FROM users WHERE last_seen >= ? GROUP BY role", (since,)):
        out["total"] += r["n"]
        out[{"customer": "customers", "store": "stores", "admin": "admins"}.get(r["role"], "customers")] += r["n"]
    return out


@bp.route("/online")
@admin_only
def online():
    """مين فاتح الموقع دلوقتي (المسجّلين دخول): الاسم والنوع وآخر نشاط."""
    db = get_db()
    now = int(time.time())
    rows = db.execute("""SELECT id, name, phone, role, store_type, service_name, last_seen FROM users
                         WHERE last_seen >= ? ORDER BY last_seen DESC LIMIT 300""", (now - ONLINE_SECONDS,)).fetchall()
    return render_template("admin/online.html", rows=rows, now_ts=now, stats=_online_stats(db), window=ONLINE_SECONDS)


# ---------------- رسالة من الأدمن لكل المستخدمين ----------------
_LIVE = "is_active = 1 AND approval = 'approved'"
AUDIENCES = {   # مفتاح: (الاسم, شرط SQL على جدول users)
    "all": ("كل المستخدمين (عملاء + متاجر)", "role IN ('customer','store')"),
    "customers": ("العملاء فقط", "role = 'customer'"),
    "stores": ("كل المتاجر", "role = 'store'"),
    "restaurant": ("المطاعم فقط", "role = 'store' AND store_type = 'restaurant'"),
    "cafe": ("الكافيهات فقط", "role = 'store' AND store_type = 'cafe'"),
    "pharmacy": ("الصيدليات فقط", "role = 'store' AND store_type = 'pharmacy'"),
    "market": ("السوبر ماركت فقط", "role = 'store' AND store_type = 'market'"),
    "other": ("الأنشطة الأخرى فقط", "role = 'store' AND store_type = 'other'"),
    "admins": ("الأدمن (باقي المسؤولين)", "role = 'admin'"),
    "one": ("حساب محدد (برقم الموبايل)", "0"),   # الشرط الفعلي بيتحدد من الرقم
}
BROADCAST_LINKS = {"": "من غير رابط", "/": "فتح الموقع (الرئيسية)", "/notifications": "فتح صفحة الإشعارات"}


@bp.route("/broadcast", methods=["GET", "POST"])
@admin_only
def broadcast():
    """بيبعت رسالة لكل المستخدمين (أو فئة محددة): إشعار جوه الموقع + إشعار جهاز (Push) لمن فعّله."""
    db = get_db()
    counts = {k: _scalar(db, f"SELECT COUNT(*) FROM users WHERE {_LIVE} AND {cond}") for k, (_, cond) in AUDIENCES.items() if k != "one"}
    counts["one"] = 1
    if request.method == "POST":
        title = clean_text(request.form.get("title"), 80)
        body = clean_text(request.form.get("body"), 300)
        aud = request.form.get("audience", "")
        link = request.form.get("link", "")
        if aud not in AUDIENCES or link not in BROADCAST_LINKS:
            flash("اختار الفئة والرابط من القايمة.", "error")
        elif len(title) < 3 or len(body) < 5:
            flash("اكتب عنوان (3 حروف على الأقل) ونص الرسالة (5 حروف على الأقل).", "error")
        elif aud == "one" and not (target := db.execute(f"SELECT id, name, role FROM users WHERE phone=? AND {_LIVE}", (norm_phone(request.form.get("phone")),)).fetchone()):
            flash("مفيش حساب نشط بالرقم ده.", "error")
        elif counts[aud] == 0:
            flash("مفيش مستخدمين في الفئة دي.", "error")
        elif sec.action_limiter.blocked(("broadcast", g.user["id"])):
            flash("استنى شوية قبل ما تبعت رسالة تانية.", "error")
        else:
            sec.action_limiter.hit(("broadcast", g.user["id"]))
            cond = f"id = {int(target['id'])}" if aud == "one" else AUDIENCES[aud][1]
            n = 1 if aud == "one" else counts[aud]
            label = f"one:{norm_phone(request.form.get('phone'))}" if aud == "one" else aud
            with tx(db):
                cur = db.execute("INSERT INTO broadcasts (admin_id, title, body, audience, url, recipients) VALUES (?,?,?,?,?,?)",
                                 (g.user["id"], title, body, label, link, n))
                bid = cur.lastrowid
                db.execute(f"""INSERT INTO notifications (user_id, kind, title, body, url, ref)
                               SELECT id, 'broadcast', ?, ?, ?, ? FROM users WHERE {_LIVE} AND {cond}""", (title, body, link, bid))
                db.execute(f"""DELETE FROM notifications WHERE id IN (
                                 SELECT id FROM (SELECT id, ROW_NUMBER() OVER (PARTITION BY user_id ORDER BY id DESC) rn
                                                 FROM notifications WHERE user_id IN (SELECT id FROM users WHERE {_LIVE} AND {cond}))
                                 WHERE rn > 100)""")
                payload = push_mod.build_payload("📢 " + title, body, link or "/", "broadcast", f"broadcast-{bid}", stat=("broadcasts", bid))
                targets = db.execute(f"SELECT DISTINCT user_id FROM push_subs WHERE logged_out=0 AND user_id IN (SELECT id FROM users WHERE {_LIVE} AND {cond})").fetchall()
                db.execute("UPDATE broadcasts SET push_users=? WHERE id=?", (len(targets), bid))
                for r in targets:
                    push_mod.queue(r["user_id"], None, payload)   # إشعار الجهاز بيتبعت بعد الحفظ في خيوط خلفية
                sec.audit("broadcast", f"id={bid} aud={label} n={n}")
            pu = _scalar(db, "SELECT push_users FROM broadcasts WHERE id=?", (bid,)) if False else len(targets)
            msg = f"تم إرسال الرسالة لـ {target['name']}" if aud == "one" else f"وصلت الرسالة لـ {n} مستخدم داخل الموقع"
            msg += f" · إشعار على الجهاز لـ {pu} منهم (الباقي {n - pu} هيشوفها أول ما يفتحوا الموقع). تفاصيل الوصول بتتحدّث تحت."
            flash(msg + " ✓", "ok")
            return redirect(url_for("admin.broadcast"))
    history = db.execute("""SELECT b.*, u.name AS admin_name,
                              (SELECT COUNT(*) FROM notifications n WHERE n.kind='broadcast' AND n.ref=b.id AND n.is_read=1) AS opened
                            FROM broadcasts b JOIN users u ON u.id=b.admin_id ORDER BY b.id DESC LIMIT 20""").fetchall()
    return render_template("admin/broadcast.html", audiences=AUDIENCES, links=BROADCAST_LINKS, counts=counts, history=history,
                           form=request.form if request.method == "POST" else {})


# ---------------- إصدار تحديث جديد للموقع ----------------
@bp.route("/release", methods=["GET", "POST"])
@admin_only
def release():
    """بيعلن عن إصدار جديد: كل المستخدمين بيوصلهم إشعار (جوه الموقع + جهاز) بلينك الموقع، ولو فاتحين الموقع بتظهر لهم لوحة «حدّث الآن»."""
    db = get_db()
    if request.method == "POST":
        version = clean_text(request.form.get("version"), 20)
        notes = clean_text(request.form.get("notes"), 300)
        send = request.form.get("notify") == "1"
        if len(version) < 1:
            flash("اكتب رقم أو اسم الإصدار (مثال: 2.1).", "error")
        elif sec.action_limiter.blocked(("release", g.user["id"])):
            flash("استنى شوية قبل إصدار تاني.", "error")
        else:
            sec.action_limiter.hit(("release", g.user["id"]))
            n = 0
            with tx(db):
                cur = db.execute("INSERT INTO releases (version, notes, admin_id) VALUES (?,?,?)", (version, notes, g.user["id"]))
                rid = cur.lastrowid
                if send:
                    title, body = f"🆕 تحديث جديد لاطلب القنطرة ({version})", notes or "اضغط للدخول والاستفادة من التحسينات الجديدة."
                    db.execute(f"""INSERT INTO notifications (user_id, kind, title, body, url, ref)
                                   SELECT id, 'release', ?, ?, '/', ? FROM users WHERE {_LIVE}""", (title, body, rid))
                    n = _scalar(db, f"SELECT COUNT(*) FROM users WHERE {_LIVE}")
                    payload = push_mod.build_payload(title, body, "/", "release", f"release-{rid}", stat=("releases", rid))
                    targets = db.execute(f"SELECT DISTINCT user_id FROM push_subs WHERE logged_out=0 AND user_id IN (SELECT id FROM users WHERE {_LIVE})").fetchall()
                    db.execute("UPDATE releases SET push_users=? WHERE id=?", (len(targets), rid))
                    for r in targets:
                        push_mod.queue(r["user_id"], None, payload)
                db.execute("UPDATE releases SET recipients=? WHERE id=?", (n, rid))
                sec.audit("release", f"v={version} n={n}")
            cache.bump("release")
            flash(f"تم إعلان الإصدار {version}" + (f" وإرسال إشعار لـ {n} مستخدم ✓" if send else " (من غير إشعار)"), "ok")
            return redirect(url_for("admin.release"))
    history = db.execute("""SELECT r.*, u.name AS admin_name,
                              (SELECT COUNT(*) FROM notifications n WHERE n.kind='release' AND n.ref=r.id AND n.is_read=1) AS opened
                            FROM releases r JOIN users u ON u.id=r.admin_id ORDER BY r.id DESC LIMIT 15""").fetchall()
    return render_template("admin/release.html", history=history)


# ---------------- التحويلات (شحن + سحب) في صفحة واحدة ----------------
@bp.route("/transfers")
@admin_only
def transfers():
    """كل التحويلات: الشحن (الرقم المحوّل منه) والسحب (الرقم المحوّل إليه)، مع بحث برقم/اسم/موبايل."""
    db = get_db()
    kind = request.args.get("kind", "all")
    status = request.args.get("status", "all")
    q = clean_text(norm_digits(request.args.get("q")), 40)
    kind = kind if kind in ("topup", "withdraw") else "all"
    status = status if status in ("pending", "approved", "rejected") else "all"
    parts, args = [], {}
    base = {
        "topup": """SELECT 'topup' AS kind, t.id, t.user_id, u.name, u.phone, u.role, t.method, t.from_number AS number, NULL AS bal,
                           COALESCE(t.approved_amount, t.amount) AS amount, t.status, t.created_at, t.admin_note AS note
                    FROM topups t JOIN users u ON u.id=t.user_id""",
        "withdraw": """SELECT 'withdraw' AS kind, w.id, w.user_id, u.name, u.phone, u.role, w.method, w.account AS number, w.balance_before AS bal,
                              w.amount AS amount, w.status, w.created_at, w.admin_note AS note
                       FROM withdrawals w JOIN users u ON u.id=w.user_id""",
    }
    for k in (("topup", "withdraw") if kind == "all" else (kind,)):
        sql, alias = base[k], "t" if k == "topup" else "w"
        conds = []
        if status != "all":
            conds.append(f"{alias}.status = :status")
        if q:
            col = "t.from_number" if k == "topup" else "w.account"
            conds.append(f"({col} LIKE :q ESCAPE '\\' OR u.name LIKE :q ESCAPE '\\' OR u.phone LIKE :q ESCAPE '\\')")
        parts.append(sql + (" WHERE " + " AND ".join(conds) if conds else ""))
    if status != "all":
        args["status"] = status
    if q:
        args["q"] = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = db.execute("SELECT * FROM (" + " UNION ALL ".join(parts) + ") ORDER BY created_at DESC, id DESC LIMIT 150", args).fetchall()
    sums = {"topup": _scalar(db, "SELECT COALESCE(SUM(COALESCE(approved_amount, amount)),0) FROM topups WHERE status='approved'"),
            "withdraw": _scalar(db, "SELECT COALESCE(SUM(amount),0) FROM withdrawals WHERE status='approved'")}
    return render_template("admin/transfers.html", rows=rows, kind=kind, status=status, q=q, sums=sums)


# ---------------- طلبات تسجيل المتاجر ----------------
@bp.route("/applications")
@admin_only
def applications():
    status = request.args.get("status", "pending")
    status = status if status in ("pending", "rejected") else "pending"
    rows = get_db().execute("SELECT * FROM users WHERE role='store' AND approval=? ORDER BY id DESC LIMIT 100", (status,)).fetchall()
    return render_template("admin/applications.html", rows=rows, status=status)


@bp.route("/applications/<int:uid>/<action>", methods=["POST"])
@admin_only
def application_action(uid, action):
    if action not in ("approve", "reject"):
        abort(404)
    db = get_db()
    with tx(db):
        if action == "approve":
            cur = db.execute("UPDATE users SET approval='approved', is_active=1 WHERE id=? AND role='store' AND approval!='approved'", (uid,))
        else:
            cur = db.execute("UPDATE users SET approval='rejected', is_active=0 WHERE id=? AND role='store' AND approval='pending'", (uid,))
        if cur.rowcount == 1:
            sec.audit(f"store_{action}", f"user={uid}")
    if cur.rowcount != 1:
        flash("الطلب ده اتعالج قبل كده.", "error")
    else:
        cache.bump("catalog", "stores")
        flash("تمت الموافقة على المتجر وبقى يقدر يدخل ✓" if action == "approve" else "تم رفض طلب التسجيل.", "ok")
    return redirect(url_for("admin.applications"))


@bp.route("/users/<int:uid>/feature", methods=["POST"])
@admin_only
def feature_user(uid):
    """ترشيح متجر: بيظهر في قسم «مرشّح من الإدارة» أول الرئيسية وبيتقدّم في ترتيب المتاجر."""
    db = get_db()
    with tx(db):
        cur = db.execute("UPDATE users SET featured = 1 - featured WHERE id=? AND role='store' AND approval='approved' AND is_active=1", (uid,))
        if cur.rowcount == 1:
            sec.audit("feature_store", f"user={uid}")
    cache.bump("stores")
    flash("تم تحديث ترشيح المتجر." if cur.rowcount == 1 else "المتجر مش متاح للترشيح.", "ok" if cur.rowcount == 1 else "error")
    return redirect(request.referrer and sec.safe_next(request.form.get("next"), url_for("admin.users", role="store")) or url_for("admin.users", role="store"))


def _back(default):
    return redirect(request.referrer and sec.safe_next(request.form.get("next"), default) or default)


@bp.route("/users/<int:uid>/suspend", methods=["POST"])
@admin_only
def suspend_user(uid):
    """إيقاف مؤقت (4 / 8 / 12 ساعة، يوم، يومين كحد أقصى) أو حظر نهائي. الحساب الموقوف مابيدخلش ولا بيظهر (لو متجر)."""
    duration = request.form.get("duration", "")
    reason = clean_text(request.form.get("reason"), 120)
    hours = None
    if duration != "ban":
        try:
            hours = int(duration)
        except ValueError:
            hours = 0
        if hours not in SUSPEND_HOURS:
            flash("اختار مدة الإيقاف من القايمة (من 4 ساعات لحد يومين) أو حظر نهائي.", "error")
            return _back(url_for("admin.users"))
    db = get_db()
    with tx(db):
        if hours:
            until = now_str(datetime.now(timezone.utc) + timedelta(hours=hours))
            cur = db.execute("""UPDATE users SET is_active=0, banned=0, suspended_until=?, ban_reason=?
                                WHERE id=? AND role!='admin' AND approval='approved' AND id!=?""", (until, reason, uid, g.user["id"]))
        else:
            cur = db.execute("""UPDATE users SET is_active=0, banned=1, suspended_until=NULL, ban_reason=?
                                WHERE id=? AND role!='admin' AND approval='approved' AND id!=?""", (reason, uid, g.user["id"]))
        if cur.rowcount != 1:
            abort(404)
        sec.audit("user_ban" if not hours else "user_suspend", f"user={uid} h={hours or 'perm'} {reason}")
    cache.bump("catalog", "stores")
    flash("تم حظر الحساب نهائياً." if not hours else f"تم إيقاف الحساب {hours} ساعة.", "ok")
    return _back(url_for("admin.users"))


@bp.route("/users/<int:uid>/force-logout", methods=["POST"])
@admin_only
def force_logout(uid):
    """بيقفل كل جلسات المستخدم على كل أجهزته فوراً (حساب مشتبه فيه أو جهاز ضاع)."""
    db = get_db()
    with tx(db):
        cur = db.execute("UPDATE users SET sess_ver = sess_ver + 1 WHERE id=? AND role!='admin'", (uid,))
        if cur.rowcount != 1:
            abort(404)
        sec.audit("force_logout", f"user={uid}")
    flash("تم إخراج المستخدم من كل أجهزته.", "ok")
    return _back(url_for("admin.users"))


@bp.route("/users/<int:uid>/restore", methods=["POST"])
@admin_only
def restore_user(uid):
    """رفع الإيقاف أو الحظر وإرجاع الحساب للعمل."""
    db = get_db()
    with tx(db):
        cur = db.execute("""UPDATE users SET is_active=1, banned=0, suspended_until=NULL, ban_reason=''
                            WHERE id=? AND role!='admin' AND approval='approved'""", (uid,))
        if cur.rowcount != 1:
            abort(404)
        sec.audit("user_restore", f"user={uid}")
    cache.bump("catalog", "stores")
    flash("تم تفعيل الحساب ✓", "ok")
    return _back(url_for("admin.users"))


@bp.route("/users/<int:uid>/toggle", methods=["POST"])
@admin_only
def toggle_user(uid):
    db = get_db()
    with tx(db):
        cur = db.execute("""UPDATE users SET banned = CASE WHEN is_active = 1 THEN 1 ELSE 0 END, suspended_until = NULL,
                                       ban_reason = CASE WHEN is_active = 1 THEN ban_reason ELSE '' END, is_active = 1 - is_active
                            WHERE id=? AND role!='admin' AND approval='approved'""", (uid,))
    if cur.rowcount != 1:
        abort(404)
    cache.bump("catalog", "stores")
    sec.audit("user_toggle", f"user={uid}")
    flash("تم تغيير حالة الحساب.", "ok")
    return redirect(request.referrer and sec.safe_next(request.form.get("next"), url_for("admin.users")) or url_for("admin.users"))


# ---------------- إعدادات أرقام الدفع ----------------
@bp.route("/settings", methods=["GET", "POST"])
@admin_only
def settings():
    db = get_db()
    if request.method == "POST":
        with tx(db):
            for key in PAYMENT_MAP:
                val = clean_text(norm_digits(request.form.get(f"pay_{key}")), 60)
                db.execute("INSERT INTO settings (key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                           (f"pay_{key}", val))
        cache.bump("settings")
        sec.audit("settings_payment_numbers")
        flash("تم حفظ أرقام الدفع.", "ok")
        return redirect(url_for("admin.settings"))
    vals = {r["key"]: r["value"] for r in db.execute("SELECT * FROM settings WHERE key LIKE 'pay_%'")}
    return render_template("admin/settings.html", vals=vals)


# ---------------- طلبات استعادة كلمة السر ----------------
@bp.route("/resets", methods=["GET", "POST"])
@admin_only
def resets():
    db = get_db()
    link = None
    if request.method == "POST":
        try:
            rid, action = int(request.form.get("id", "")), request.form.get("action")
        except ValueError:
            abort(400)
        with tx(db):
            r = db.execute("SELECT * FROM reset_requests WHERE id=? AND status IN ('pending','issued')", (rid,)).fetchone()
            if not r:
                flash("الطلب ده اتعالج قبل كده.", "error")
            elif action == "issue":
                token = secrets.token_urlsafe(32)
                exp = now_str(datetime.now(timezone.utc) + timedelta(hours=1))
                db.execute("UPDATE reset_requests SET status='issued', token_hash=?, expires_at=?, decided_at=? WHERE id=?",
                           (hashlib.sha256(token.encode()).hexdigest(), exp, now_str(), rid))
                path = url_for("auth.reset", token=token)
                # لو ATLOB_BASE_URL متحدد بنستخدمه بدل Host من الطلب (منع host-header injection)
                link = (current_app.config["BASE_URL"] + path) if current_app.config["BASE_URL"] else url_for("auth.reset", token=token, _external=True)
                sec.audit("password_reset_issue", f"request={rid} user={r['user_id']}")
                # إرسال تلقائي: إشعار جهاز لصاحب الحساب (أجهزته المسجّلة بس). اللينك جوه الإشعار المشفّر ومابيتخزنش في قاعدة البيانات.
                devices = db.execute("SELECT COUNT(*) FROM push_subs WHERE user_id=?", (r["user_id"],)).fetchone()[0]
                if devices and push_mod.enabled(current_app):
                    push_mod.queue(r["user_id"], None, push_mod.build_payload(
                        "🔑 لينك استعادة كلمة السر", "الإدارة وافقت على طلبك. اضغط لتعيين كلمة سر جديدة (الرابط صالح ساعة ويشتغل مرة واحدة).",
                        path, "reset", "password-reset"))
                    flash(f"✅ اتبعت اللينك تلقائياً كإشعار على {devices} جهاز لصاحب الحساب.", "ok")
                else:
                    flash("⚠️ صاحب الحساب مفعّلش إشعارات الجهاز، فابعتله اللينك يدوياً (واتساب/رسالة).", "error")
            elif action == "reject":
                db.execute("UPDATE reset_requests SET status='rejected', decided_at=? WHERE id=?", (now_str(), rid))
                flash("تم رفض الطلب.", "ok")
    rows = db.execute("""SELECT r.*, u.name, u.phone, u.role FROM reset_requests r JOIN users u ON u.id=r.user_id
                         WHERE r.status IN ('pending','issued') ORDER BY r.id DESC LIMIT 100""").fetchall()
    return render_template("admin/resets.html", rows=rows, link=link, now=now_str())


# ---------------- السجل الأمني ----------------
@bp.route("/audit")
@admin_only
def audit_log():
    rows = get_db().execute("""SELECT a.*, u.name, u.phone FROM audit_log a LEFT JOIN users u ON u.id=a.user_id
                               ORDER BY a.id DESC LIMIT 300""").fetchall()
    return render_template("admin/audit.html", rows=rows)
