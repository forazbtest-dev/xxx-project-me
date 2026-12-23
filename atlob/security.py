import hashlib
import hmac
import secrets
import time
from functools import wraps
from threading import Lock
from urllib.parse import urlparse

from flask import abort, flash, g, redirect, request, session, url_for
from markupsafe import Markup

from .config import (ADMIN_IDLE_SECONDS, REMEMBER_IDLE_ADMIN, REMEMBER_IDLE_USER, REMEMBER_MAX_ADMIN, REMEMBER_MAX_USER,
                     SESSION_MAX_SECONDS, USER_IDLE_SECONDS)
from .db import get_db, tx


# ---------------- CSRF ----------------
def csrf_token() -> str:
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def csrf_field() -> Markup:
    return Markup(f'<input type="hidden" name="csrf_token" value="{csrf_token()}">')


def check_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
        real = session.get("_csrf", "")
        if not real or not hmac.compare_digest(sent, real):
            abort(400, "طلب غير صالح (CSRF).")


def check_origin():
    """دفاع إضافي ضد CSRF: لو المتصفح بعت Origin/Referer لازم يبقى نفس موقعنا."""
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return
    src = request.headers.get("Origin") or request.headers.get("Referer")
    if src and urlparse(src).netloc != request.host:
        abort(400, "مصدر الطلب غير موثوق.")


def is_fetch() -> bool:
    return request.headers.get("X-Requested-With") == "fetch"


# ---------------- المستخدم الحالي ----------------
_sweep_at = [0.0]


def sweep_suspensions(force=False):
    """بيفك الإيقاف المؤقت اللي انتهى: يرجّع is_active=1 (فالمتجر يرجع يظهر والحساب يدخل). كل 15 ثانية كحد أقصى."""
    now = time.time()
    if not force and now - _sweep_at[0] < 15:
        return
    _sweep_at[0] = now
    from .db import get_db, tx
    from .utils import now_str
    db = get_db()
    if db.execute("SELECT 1 FROM users WHERE suspended_until IS NOT NULL AND banned=0 AND suspended_until <= ? LIMIT 1", (now_str(),)).fetchone():
        with tx(db):
            db.execute("UPDATE users SET is_active=1, suspended_until=NULL, ban_reason='' WHERE suspended_until IS NOT NULL AND banned=0 AND suspended_until <= ?", (now_str(),))
        from . import cache
        cache.bump("stores", "catalog")


def block_info(row):
    """بيانات شاشة الإيقاف/الحظر: نوعه، السبب، ميعاد الانتهاء بتوقيت القاهرة، والثواني المتبقية."""
    from datetime import datetime, timezone
    from .utils import to_cairo
    banned = bool(row["banned"]) or not row["suspended_until"]
    secs, until = 0, ""
    if not banned:
        until = to_cairo(row["suspended_until"]).strftime("%Y-%m-%d %H:%M")
        end = datetime.strptime(row["suspended_until"], "%Y-%m-%d %H:%M:%S")
        secs = max(0, int((end - datetime.now(timezone.utc).replace(tzinfo=None)).total_seconds()))
    return {"banned": banned, "reason": row["ban_reason"] or "", "until": until, "secs": secs}


_BLOCK_OK = ("auth.blocked", "auth.login", "auth.agreement", "auth.logout")


def redirect_blocked():
    """حساب اتوقف/اتحظر وهو داخل: بنوديه لشاشة الإيقاف الواضحة (والـ polling بياخد 401 فالصفحة نفسها بتتحوّل فوراً)."""
    if g.get("blk") and request.endpoint not in _BLOCK_OK:
        if request.headers.get("X-Poll") or is_fetch():
            return ({"blocked": True}, 401)
        return redirect(url_for("auth.blocked"))


def load_user():
    g.user = None
    g.blk = False
    if request.endpoint in PUBLIC_FILES:
        return  # ملفات عامة: مفيش داعي لاستعلام المستخدم
    uid = session.get("uid")
    if uid:
        row = get_db().execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if row and not row["is_active"]:
            if row["approval"] == "approved":   # موقوف/محظور أثناء الجلسة: نخزّن بياناته لشاشة الإيقاف
                session.clear()
                session["blk"] = block_info(row)
                g.blk = True
            else:
                session.clear()
            return
        now = time.time()
        adm = bool(row and row["role"] == "admin")
        if session.get("rm"):   # جهاز محفوظ: صلاحية أطول (والأدمن أشد)
            idle, maxlife = (REMEMBER_IDLE_ADMIN, REMEMBER_MAX_ADMIN) if adm else (REMEMBER_IDLE_USER, REMEMBER_MAX_USER)
        else:
            idle, maxlife = (ADMIN_IDLE_SECONDS if adm else USER_IDLE_SECONDS), SESSION_MAX_SECONDS
        # لو الباسورد اتغيّر، أو «خروج من كل الأجهزة» اتعمل، أو الجلسة خملت/عدّى عمرها الأقصى، تتقفل
        if (row and session.get("pv") == pw_stamp(row["password_hash"]) and session.get("sv", 0) == (row["sess_ver"] or 0)
                and now - session.get("ts", 0) <= idle and now - session.get("iat", 0) <= maxlife):
            g.user = row
            if now - (row["last_seen"] or 0) > 45:   # «متصل الآن» للأدمن: كتابة واحدة كل 45 ثانية لكل مستخدم
                try:
                    db_ = get_db()
                    with tx(db_):
                        db_.execute("UPDATE users SET last_seen=? WHERE id=?", (int(now), row["id"]))
                except Exception:   # نبض الحضور مش لازم يكسر الطلب
                    pass
            if not request.headers.get("X-Poll") and now - session.get("ts", 0) > 60:
                session["ts"] = int(now)  # التحديث التلقائي (polling) مايمدّدش الجلسة
        else:
            session.clear()


_TERMS_OK = ("store.accept_terms", "auth.logout", "auth.agreement", "common.notif_poll")


def require_terms():
    """الإقرار لكل المتاجر: المتجر القديم (اتسجّل قبل الإقرار) لازم يوافق عليه عند أول دخول قبل ما يستخدم لوحته."""
    u = g.get("user")
    if not u or u["role"] != "store" or u["terms_at"] or request.endpoint in _TERMS_OK or request.endpoint in PUBLIC_FILES:
        return
    if request.headers.get("X-Poll") or is_fetch():
        return ("", 204)
    return redirect(url_for("store.accept_terms"))


def login_required(*roles):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if g.user is None:
                flash("سجّل دخول الأول.", "error")
                return redirect(url_for("auth.login"))
            if roles and g.user["role"] not in roles:
                abort(403)
            return fn(*a, **kw)
        return wrapper
    return deco


def pw_stamp(password_hash: str) -> str:
    return hashlib.sha256(password_hash.encode()).hexdigest()[:16]


def login_user(user_id: int, remember: bool = False):
    row = get_db().execute("SELECT password_hash, sess_ver FROM users WHERE id = ?", (user_id,)).fetchone()
    session.clear()  # منع session fixation
    session["pv"] = pw_stamp(row["password_hash"])
    session["sv"] = row["sess_ver"] or 0
    session["iat"] = session["ts"] = int(time.time())
    session["rm"] = 1 if remember else 0
    session.permanent = bool(remember)   # من غير «تذكرني»: الكوكي بيروح بقفل المتصفح
    session["uid"] = user_id
    session["_csrf"] = secrets.token_urlsafe(32)


def home_for(role: str) -> str:
    return url_for({"customer": "shop.home", "store": "store.dashboard", "admin": "admin.dashboard"}[role])


def safe_next(target, fallback):
    """يمنع open-redirect: المسارات الداخلية بس."""
    if not target:
        return fallback
    p = urlparse(target)
    if p.scheme or p.netloc or not target.startswith("/") or target.startswith("//") or "\\" in target:
        return fallback
    return target


# ---------------- تحديد المحاولات (ضد التخمين) ----------------
class RateLimiter:
    def __init__(self, limit: int, window: int):
        self.limit, self.window, self.hits = limit, window, {}
        self._lock = Lock()  # حماية القواميس من تداخل طلبات Waitress المتزامنة

    def _prune(self, key):
        now = time.time()
        self.hits[key] = [t for t in self.hits.get(key, []) if now - t < self.window]
        return self.hits[key]

    def blocked(self, key) -> bool:
        with self._lock:
            return len(self._prune(key)) >= self.limit

    def hit(self, key):
        with self._lock:
            self._prune(key).append(time.time())
            if len(self.hits) > 10000:
                for k in list(self.hits)[:5000]:
                    self._prune(k)
                    if not self.hits[k]:
                        self.hits.pop(k, None)

    def reset(self, key):
        with self._lock:
            self.hits.pop(key, None)


def audit(action: str, detail: str = "", user_id=None):
    """سجل أمني (بيتكتب جوه نفس المعاملة لو فيه معاملة مفتوحة)."""
    uid = user_id if user_id is not None else (g.user["id"] if g.get("user") else None)
    get_db().execute("INSERT INTO audit_log (user_id, action, detail, ip) VALUES (?,?,?,?)",
                     (uid, action, (detail or "")[:300], client_ip()))


PUBLIC_FILES = ("static", "service_worker", "common.product_image", "common.store_image")
_warned = []


def _warn_proxy_once():
    """لو الطلبات جاية من proxy بس ATLOB_BEHIND_PROXY مش مفعّل، كل العملاء بيتحسبوا IP واحد → 429 وبطء."""
    from flask import current_app
    if not _warned and not current_app.config.get("BEHIND_PROXY") and request.headers.get("X-Forwarded-For"):
        _warned.append(1)
        current_app.logger.warning("X-Forwarded-For موجود لكن ATLOB_BEHIND_PROXY مش مفعّل: كل العملاء هيتحسبوا IP واحد (حدود الطلبات هتضرب بدري). فعّل ATLOB_BEHIND_PROXY=1.")


def rate_limit_all():
    """حد عام لكل IP: يحمي من الإغراق والـ scraping."""
    if request.endpoint in PUBLIC_FILES or request.endpoint in ("common.notif_poll", "healthz"):
        return  # الصور والـ polling ليهم حدود خاصة (لكل مستخدم) عشان ما يملّوش حد الـ IP على الشبكات المشتركة
    ip = client_ip()
    _warn_proxy_once()
    lim = post_limiter if request.method == "POST" else global_limiter
    if lim.blocked(ip):
        abort(429)
    lim.hit(ip)


login_limiter = RateLimiter(limit=5, window=15 * 60)
register_limiter = RateLimiter(limit=10, window=60 * 60)
reset_limiter = RateLimiter(limit=8, window=60 * 60)
admin_2fa_limiter = RateLimiter(limit=5, window=15 * 60)
search_limiter = RateLimiter(limit=45, window=60)
action_limiter = RateLimiter(limit=30, window=60)
phone_limiter = RateLimiter(limit=12, window=15 * 60)   # تخمين على رقم واحد من أماكن كتير
global_limiter = RateLimiter(limit=900, window=60)
post_limiter = RateLimiter(limit=90, window=60)
chat_poll_limiter = RateLimiter(limit=60, window=60)   # تحديث الدردشة المفتوحة
chat_send_limiter = RateLimiter(limit=30, window=60)   # إرسال رسائل/صور/فواتير
poll_limiter = RateLimiter(limit=40, window=60)      # التحديث التلقائي: لكل مستخدم


def client_ip() -> str:
    return request.remote_addr or "unknown"


# ---------------- ترويسات الأمان ----------------
CSP = (
    "default-src 'self'; img-src 'self' data: https://images.unsplash.com; style-src 'self'; script-src 'self'; "
    "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
)


def add_security_headers(resp):
    resp.headers["Content-Security-Policy"] = CSP
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    resp.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    resp.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    resp.headers["X-Permitted-Cross-Domain-Policies"] = "none"
    from flask import current_app
    if current_app.config.get("SECURE_COOKIES"):
        resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if g.get("user") is not None and not request.path.startswith(("/static/", "/media/products/", "/media/chat/")):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------- تنبيهات الحماية ----------------
bruteforce_alert_limiter = RateLimiter(limit=1, window=60 * 60)   # تنبيه واحد للأدمن في الساعة لكل رقم


def device_label(ua: str) -> str:
    system = next((n for k, n in (("iPhone", "آيفون"), ("iPad", "آيباد"), ("Android", "أندرويد"), ("Windows", "ويندوز"), ("Mac OS", "ماك"), ("Linux", "لينكس")) if k in ua), "جهاز غير معروف")
    browser = next((n for k, n in (("Edg", "Edge"), ("SamsungBrowser", "Samsung"), ("Firefox", "Firefox"), ("Chrome", "Chrome"), ("Safari", "Safari")) if k in ua), "متصفح")
    return f"{system} · {browser}"


def note_device(user_id: int):
    """بعد دخول بكلمة السر: لو الجهاز جديد على الحساب (وله أجهزة قبل كده) نبعتله تنبيه."""
    import hashlib
    import re

    from .notify import notify
    ua = (request.headers.get("User-Agent") or "")[:300]
    # من غير أرقام الإصدارات عشان تحديث المتصفح مايتحسبش جهاز جديد
    digest = hashlib.sha256(re.sub(r"[0-9._]+", "", ua).encode()).hexdigest()[:32]
    db = get_db()
    with tx(db):
        known = {r[0] for r in db.execute("SELECT ua_hash FROM login_devices WHERE user_id=?", (user_id,))}
        db.execute("""INSERT INTO login_devices (user_id, ua_hash, label) VALUES (?,?,?)
                      ON CONFLICT(user_id, ua_hash) DO UPDATE SET last_seen=strftime('%Y-%m-%d %H:%M:%S','now')""",
                   (user_id, digest, device_label(ua)))
        db.execute("""DELETE FROM login_devices WHERE user_id=? AND rowid NOT IN
                      (SELECT rowid FROM login_devices WHERE user_id=? ORDER BY last_seen DESC, rowid DESC LIMIT 10)""", (user_id, user_id))
        if known and digest not in known:
            notify(db, user_id, "🔐 تسجيل دخول من جهاز جديد",
                   f"{device_label(ua)} · لو مش انت: غيّر كلمة السر وسجّل خروج من كل الأجهزة.", "/security", "security")
            audit("new_device", device_label(ua), user_id)


def alert_bruteforce(phone: str):
    """محاولات دخول غلط كتير على رقم واحد: ننبّه الأدمن (مرة في الساعة) ونسجّل الحدث."""
    from .notify import notify_admins
    if not phone or bruteforce_alert_limiter.blocked(phone):
        return
    bruteforce_alert_limiter.hit(phone)
    db = get_db()
    with tx(db):
        notify_admins(db, "🚨 محاولات دخول مشبوهة", f"محاولات غلط متكررة على الرقم {phone} من IP {client_ip()}. الدخول اتقفل مؤقتاً.", "/admin/audit", "security")
        audit("bruteforce", phone)
