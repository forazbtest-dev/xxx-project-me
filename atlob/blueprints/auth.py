import hashlib
import time

from flask import abort, Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .. import security as sec
from .. import totp
from ..config import APPROVAL_TYPES, OWNER_NATIONAL_ID
from ..db import get_db, tx
from ..notify import notify_admins
from ..utils import to_cairo, PHONE_RE, SERVICE_NAME_RE, STORE_TYPE_MAP, clean_text, norm_phone, now_str, valid_password

bp = Blueprint("auth", __name__)

# هاش وهمي عشان وقت الرد يبقى ثابت سواء الرقم موجود أو لا
_DUMMY = generate_password_hash("dummy-password-1")


@bp.before_request
def _honeypot():
    """حقل مخفي: البني آدم مابيشوفوش، والبوت اللي بيملا كل الحقول بيتكشف."""
    if request.method == "POST" and request.form.get("website"):
        sec.audit("bot_blocked", request.path)
        abort(400)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(sec.home_for(g.user["role"]))
    if request.method == "POST":
        phone = norm_phone(request.form.get("phone"))
        pw = request.form.get("password", "")
        key = (sec.client_ip(), phone)
        if (sec.login_limiter.blocked(key) or sec.login_limiter.blocked(("ip", sec.client_ip()))
                or sec.phone_limiter.blocked(phone)):
            sec.alert_bruteforce(phone)
            flash("محاولات كتير غلط. استنى 15 دقيقة وحاول تاني.", "error")
            return render_template("common/login.html"), 429
        db = get_db()
        user = db.execute("SELECT * FROM users WHERE phone = ?", (phone,)).fetchone()
        ok = check_password_hash(user["password_hash"] if user else _DUMMY, pw)
        if user and ok and user["approval"] != "approved":
            sec.login_limiter.reset(key)
            if user["approval"] == "pending":
                flash("طلب تسجيل متجرك لسه قيد مراجعة الإدارة. هتقدر تدخل أول ما تتم الموافقة عليه.", "ok")
            else:
                flash("للأسف طلب تسجيل المتجر اترفض من الإدارة. تواصل معانا لو محتاج توضيح.", "error")
            return render_template("common/login.html")
        if user and ok and not user["is_active"] and user["approval"] == "approved":
            sec.login_limiter.reset(key)
            sec.sweep_suspensions(force=True)   # لو الإيقاف خلص قبل ثواني
            fresh = get_db().execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
            if fresh["is_active"]:
                user = fresh
            else:
                return render_template("common/blocked.html", b=sec.block_info(fresh))
        if user and ok and user["is_active"]:
            sec.login_limiter.reset(key)
            sec.login_user(user["id"], remember=request.form.get("remember") == "1")
            sec.note_device(user["id"])
            sec.audit("login_ok", user["role"] + (" +remember" if request.form.get("remember") == "1" else ""), user["id"])
            return redirect(sec.safe_next(request.args.get("next"), sec.home_for(user["role"])))
        sec.login_limiter.hit(key)
        sec.login_limiter.hit(("ip", sec.client_ip()))
        sec.phone_limiter.hit(phone)
        sec.audit("login_fail", phone, user["id"] if user else None)
        flash("رقم الموبايل أو كلمة السر غلط.", "error")
    return render_template("common/login.html")


@bp.route("/register", methods=["GET", "POST"])
def register():
    if g.user:
        return redirect(sec.home_for(g.user["role"]))
    form = {}
    if request.method == "POST":
        if sec.register_limiter.blocked(sec.client_ip()):
            flash("حاولت تسجّل كتير. جرّب بعد شوية.", "error")
            return render_template("common/register.html", form=form), 429
        sec.register_limiter.hit(sec.client_ip())
        role = request.form.get("role")
        name = clean_text(request.form.get("name"), 60)
        phone = norm_phone(request.form.get("phone"))
        address = clean_text(request.form.get("address"), 200)
        pw, pw2 = request.form.get("password", ""), request.form.get("password2", "")
        stype = request.form.get("store_type") if role == "store" else None
        agreed = request.form.get("agree") == "1"
        service = clean_text(request.form.get("service_name"), 30) if stype == "other" else ""
        form = {"role": role, "name": name, "phone": phone, "address": address, "store_type": stype,
                "service_name": clean_text(request.form.get("service_name"), 30)}
        errors = []
        if role not in ("customer", "store"):
            errors.append("اختار نوع الحساب (عميل أو متجر).")
        if len(name) < 3:
            errors.append("الاسم لازم يكون 3 حروف على الأقل.")
        if not PHONE_RE.match(phone):
            errors.append("رقم الموبايل لازم يكون مصري صحيح (مثال: 01012345678).")
        if role == "store" and stype not in STORE_TYPE_MAP:
            errors.append("اختار نوع المتجر (مطعم / صيدلية / سوبر ماركت).")
        if len(address) < 5:
            errors.append("اكتب العنوان.")
        err = valid_password(pw)
        if err:
            errors.append(err)
        elif pw != pw2:
            errors.append("كلمتا السر مش متطابقتين.")
        if role == "store" and stype == "other" and not SERVICE_NAME_RE.match(service):
            errors.append("اكتب اسم الخدمة أو النشاط (حروف وأرقام فقط، من 2 لـ 30 حرف). مثال: مكتبة، ملابس، هدايا.")
        needs_approval = role == "store" and stype in APPROVAL_TYPES  # المطاعم والكافيهات والأنشطة الأخرى بتقدّم طلب للأدمن
        if needs_approval and not agreed:
            errors.append("لازم تقرأ الإقرار وتوافق عليه عشان نقبل طلب تسجيل متجرك.")
        if not errors:
            db = get_db()
            try:
                if needs_approval:
                    # المطعم ما بيتسجلش على طول: طلب للأدمن (is_active=0 يخفيه من كل القوائم لحد الموافقة)
                    with tx(db):
                        cur = db.execute(
                            "INSERT INTO users (role, name, phone, password_hash, store_type, address, is_active, approval, terms_at, service_name) "
                            "VALUES (?,?,?,?,?,?,0,'pending',?,?)",
                            (role, name, phone, generate_password_hash(pw), stype, address, now_str(), service),
                        )
                        notify_admins(db, "طلب تسجيل متجر جديد", f"{name} · {service or STORE_TYPE_MAP.get(stype, '')}", "/admin/applications", "application")
                        sec.audit("store_apply", f"{name} {phone}", cur.lastrowid)
                    flash("تم إرسال طلب تسجيل متجرك للإدارة ✓ هنراجعه ونبلغك، وتقدر تدخل بعد الموافقة.", "ok")
                    return redirect(url_for("auth.login"))
                with tx(db):
                    cur = db.execute(
                        "INSERT INTO users (role, name, phone, password_hash, store_type, address, service_name) VALUES (?,?,?,?,?,?,?)",
                        (role, name, phone, generate_password_hash(pw), stype, address, service),
                    )
                if role == "store":
                    from .. import cache
                    cache.bump("stores")
                sec.login_user(cur.lastrowid, remember=True)
                flash("أهلاً بيك في اطلب القنطرة! تم إنشاء حسابك.", "ok")
                return redirect(sec.home_for(role))
            except Exception as e:  # الرقم مكرر
                if "UNIQUE" in str(e):
                    errors.append("الرقم ده مسجّل قبل كده.")
                else:
                    raise
        for e in errors:
            flash(e, "error")
    return render_template("common/register.html", form=form)


@bp.route("/blocked")
def blocked():
    """شاشة واضحة للحساب الموقوف/المحظور: النوع، السبب، وعدّاد تنازلي لانتهاء الإيقاف."""
    b = session.pop("blk", None)
    if not b:
        return redirect(url_for("auth.login"))
    return render_template("common/blocked.html", b=b)


@bp.route("/agreement")
def agreement():
    return render_template("common/agreement.html", national_id=OWNER_NATIONAL_ID)


@bp.route("/security")
@sec.login_required()
def my_security():
    """أمان حسابي: حالة الجهاز المحفوظ + الخروج من كل الأجهزة."""
    from datetime import datetime, timezone
    left = None
    if session.get("rm"):
        from ..config import REMEMBER_IDLE_ADMIN, REMEMBER_IDLE_USER, REMEMBER_MAX_ADMIN, REMEMBER_MAX_USER
        adm = g.user["role"] == "admin"
        idle, mx = (REMEMBER_IDLE_ADMIN, REMEMBER_MAX_ADMIN) if adm else (REMEMBER_IDLE_USER, REMEMBER_MAX_USER)
        left = int(min(mx - (time.time() - session.get("iat", 0)), idle) // 86400)
    return render_template("common/security.html", remembered=bool(session.get("rm")), days_left=left)


@bp.route("/logout-all", methods=["POST"])
@sec.login_required()
def logout_all():
    """بيقفل الجلسة على كل الأجهزة (لو حد غيرك دخل أو ضاع منك جهاز)."""
    db = get_db()
    with tx(db):
        db.execute("UPDATE users SET sess_ver = sess_ver + 1 WHERE id=?", (g.user["id"],))
        sec.audit("logout_all")
    session.clear()
    flash("تم تسجيل الخروج من كل الأجهزة. سجّل دخول تاني.", "ok")
    return redirect(url_for("auth.login"))


@bp.route("/logout", methods=["POST"])
def logout():
    if g.user:
        sec.audit("logout")
    session.clear()
    flash("تم تسجيل الخروج.", "ok")
    return redirect(url_for("auth.login"))


# ---------------- نسيت كلمة السر ----------------
@bp.route("/forgot", methods=["GET", "POST"])
def forgot():
    if g.user:
        return redirect(sec.home_for(g.user["role"]))
    step_name = request.args.get("step", "phone")
    if request.method == "POST":
        ip = sec.client_ip()
        if sec.reset_limiter.blocked(ip):
            flash("طلبات كتير. جرّب بعد شوية.", "error")
            return render_template("common/forgot.html", step=step_name), 429
        sec.reset_limiter.hit(ip)
        db = get_db()

        if request.form.get("step") == "phone":
            # أي محاولة استعادة جديدة تلغي أي خطوة قديمة داخل نفس الجلسة.
            session.pop("admin_recovery", None)
            session.pop("admin_recovery_verified", None)
            phone = norm_phone(request.form.get("phone"))
            admin_user = db.execute("SELECT id, totp_secret FROM users WHERE phone=? AND role='admin' AND is_active=1", (phone,)).fetchone()
            if admin_user:
                if admin_user["totp_secret"]:
                    session["admin_recovery"] = {"uid": admin_user["id"], "expires": int(time.time()) + 300}
                    return redirect(url_for("auth.forgot", step="admin-code"))
                flash("استعادة حساب الأدمن تحتاج تفعيل Google Authenticator أولاً. استخدم أمر reset-password من السيرفر.", "error")
                return render_template("common/forgot.html", step="phone")

            u = db.execute("SELECT id FROM users WHERE phone=? AND role != 'admin' AND is_active=1", (phone,)).fetchone()
            if u:
                with tx(db):
                    if not db.execute("SELECT 1 FROM reset_requests WHERE user_id=? AND status='pending'", (u["id"],)).fetchone():
                        db.execute("INSERT INTO reset_requests (user_id) VALUES (?)", (u["id"],))
                        notify_admins(db, "طلب استعادة كلمة سر", phone, "/admin/resets", "reset")
            flash("لو الرقم مسجّل عندنا، الإدارة هتتواصل معاك على نفس الرقم وتبعتلك رابط لتغيير كلمة السر.", "ok")
            return redirect(url_for("auth.login"))

        recovery = session.get("admin_recovery") or {}
        if request.form.get("step") == "admin-code":
            if int(recovery.get("expires", 0)) < int(time.time()):
                session.pop("admin_recovery", None)
                flash("انتهت صلاحية التحقق. ابدأ من جديد.", "error")
                return redirect(url_for("auth.forgot"))
            admin_user = db.execute("SELECT * FROM users WHERE id=? AND role='admin' AND is_active=1", (recovery.get("uid"),)).fetchone()
            key = ("admin-recovery", sec.client_ip(), recovery.get("uid"))
            if sec.admin_2fa_limiter.blocked(key):
                session.pop("admin_recovery", None)
                flash("محاولات تحقق كتير. ابدأ من جديد بعد شوية.", "error")
                return redirect(url_for("auth.forgot"))
            code_step = (totp.verify(admin_user["totp_secret"], request.form.get("code", ""), admin_user["totp_last"])
                         if admin_user and admin_user["totp_secret"] else None)
            if code_step is None:
                sec.admin_2fa_limiter.hit(key)
                flash("رمز Google Authenticator غير صحيح.", "error")
                return render_template("common/forgot.html", step="admin-code")
            with tx(db):
                cur = db.execute("UPDATE users SET totp_last=? WHERE id=? AND totp_last<?", (code_step, admin_user["id"], code_step))
                if cur.rowcount != 1:
                    flash("الرمز اتستخدم قبل كده. اطلب رمز جديد.", "error")
                    return render_template("common/forgot.html", step="admin-code")
            sec.admin_2fa_limiter.reset(key)
            session["admin_recovery_verified"] = {"uid": admin_user["id"], "expires": int(time.time()) + 300}
            session.pop("admin_recovery", None)
            return redirect(url_for("auth.forgot", step="admin-password"))

        if request.form.get("step") == "admin-password":
            verified = session.get("admin_recovery_verified") or {}
            admin_user = db.execute("SELECT id FROM users WHERE id=? AND role='admin' AND is_active=1", (verified.get("uid"),)).fetchone()
            if not admin_user or int(verified.get("expires", 0)) < int(time.time()):
                session.pop("admin_recovery_verified", None)
                flash("انتهت صلاحية التحقق. ابدأ استعادة كلمة السر من جديد.", "error")
                return redirect(url_for("auth.forgot"))
            pw, pw2 = request.form.get("password", ""), request.form.get("password2", "")
            err = valid_password(pw)
            if not err and len(pw) < 10:
                err = "كلمة سر الأدمن لازم تكون 10 خانات على الأقل."
            if not err and pw != pw2:
                err = "كلمتا السر مش متطابقتين."
            if err:
                flash(err, "error")
                return render_template("common/forgot.html", step="admin-password")
            with tx(db):
                db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(pw), admin_user["id"]))
                db.execute("UPDATE reset_requests SET status='rejected', decided_at=? WHERE user_id=? AND status IN ('pending','issued')",
                           (now_str(), admin_user["id"]))
                sec.audit("admin_password_recovered", "verified with TOTP", admin_user["id"])
            session.pop("admin_recovery_verified", None)
            flash("تم تغيير كلمة سر الأدمن بنجاح. سجّل دخول بكلمة السر الجديدة.", "ok")
            return redirect(url_for("auth.login"))

    if step_name == "admin-code":
        recovery = session.get("admin_recovery") or {}
        if int(recovery.get("expires", 0)) < int(time.time()):
            session.pop("admin_recovery", None)
            flash("انتهت صلاحية خطوة التحقق. ابدأ من جديد.", "error")
            return redirect(url_for("auth.forgot"))
    if step_name == "admin-password":
        verified = session.get("admin_recovery_verified") or {}
        if int(verified.get("expires", 0)) < int(time.time()):
            session.pop("admin_recovery_verified", None)
            flash("انتهت صلاحية التحقق. ابدأ من جديد.", "error")
            return redirect(url_for("auth.forgot"))
    return render_template("common/forgot.html", step=step_name)


def _find_reset(token):
    h = hashlib.sha256(token.encode()).hexdigest()
    return get_db().execute(
        """SELECT r.id, r.user_id, u.name FROM reset_requests r JOIN users u ON u.id=r.user_id
           WHERE r.token_hash=? AND r.status='issued' AND r.expires_at > ? AND u.is_active=1""", (h, now_str())).fetchone()


@bp.route("/reset/<token>", methods=["GET", "POST"])
def reset(token):
    if sec.reset_limiter.blocked(("tok", sec.client_ip())):
        flash("محاولات كتير. جرّب بعد شوية.", "error")
        return redirect(url_for("auth.login"))
    row = _find_reset(token) if len(token) < 100 else None
    if not row:
        sec.reset_limiter.hit(("tok", sec.client_ip()))
        flash("الرابط غير صالح أو انتهت صلاحيته. اطلب رابط جديد.", "error")
        return redirect(url_for("auth.forgot"))
    if request.method == "POST":
        pw, pw2 = request.form.get("password", ""), request.form.get("password2", "")
        err = valid_password(pw) or (None if pw == pw2 else "كلمتا السر مش متطابقتين.")
        if err:
            flash(err, "error")
            return render_template("common/reset.html", name=row["name"])
        db = get_db()
        with tx(db):
            cur = db.execute("UPDATE reset_requests SET status='used', decided_at=? WHERE id=? AND status='issued'",
                             (now_str(), row["id"]))
            if cur.rowcount == 1:
                db.execute("UPDATE users SET password_hash=? WHERE id=?", (generate_password_hash(pw), row["user_id"]))
                db.execute("UPDATE reset_requests SET status='rejected' WHERE user_id=? AND status IN ('pending','issued')",
                           (row["user_id"],))
                sec.audit("password_reset_used", "", row["user_id"])
        flash("تم تغيير كلمة السر. سجّل دخول بالجديدة.", "ok")
        return redirect(url_for("auth.login"))
    return render_template("common/reset.html", name=row["name"])
