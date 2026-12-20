import gzip
from pathlib import Path

from flask import Flask, g, redirect, render_template, request, send_from_directory, url_for

from werkzeug.middleware.proxy_fix import ProxyFix

from . import assets, images, security, utils
from . import push
from .config import CHAT_STORE_TYPES, ONLINE_SECONDS, SUSPEND_HOURS, CUSTOMER_FEE_PCT, STORE_FEE_PCT, make_config
from .db import close_db, get_db, init_db
from .notify import latest_release


def create_app(overrides=None):
    app = Flask(__name__)
    app.config.update(make_config(overrides))
    Path(app.config["UPLOAD_DIR"]).mkdir(parents=True, exist_ok=True)
    init_db(app)

    if app.config["BEHIND_PROXY"]:  # خلف Nginx/Cloudflare: IP الحقيقي والبروتوكول من الـ proxy
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    app.teardown_appcontext(close_db)
    app.before_request(security.rate_limit_all)
    app.before_request(security.sweep_suspensions)
    app.before_request(security.load_user)
    app.before_request(security.redirect_blocked)
    app.before_request(security.require_terms)   # أي متجر لسه ماوافقش على الإقرار لازم يوافق الأول
    app.before_request(security.check_origin)
    app.before_request(security.check_csrf)
    app.after_request(security.add_security_headers)
    app.after_request(_compress)
    app.after_request(push.flush)   # إشعارات الجهاز بتتبعت بعد ما الرد يخرج (في خيط خلفي)

    # الملفات الثابتة بتتخزن سنة؛ ?v=<وقت التعديل> بيخلي أي تعديل يوصل فوراً
    app.config["SEND_FILE_MAX_AGE_DEFAULT"] = 31536000
    _static_dir = Path(app.static_folder)

    @app.url_defaults
    def _version_static(endpoint, values):
        if endpoint == "static" and "v" not in values and "filename" in values:
            try:
                values["v"] = int((_static_dir / values["filename"]).stat().st_mtime)
            except (OSError, ValueError):
                pass

    # ---- فلاتر وأدوات القوالب ----
    app.jinja_env.globals["csrf_field"] = security.csrf_field  # متاحة جوه الـ macros كمان
    app.jinja_env.globals["csrf_token"] = security.csrf_token
    app.jinja_env.globals["img_attrs"] = images.attrs
    app.jinja_env.globals["img_url"] = images.url_for_width
    app.jinja_env.globals["zoom"] = images.zoom_attrs
    app.jinja_env.globals["asset"] = lambda rel: assets.asset(app.static_folder, rel)
    app.jinja_env.globals["img_profile"] = images.profile_for_request  # src/srcset حسب الجهاز (أندرويد أصغر، آيفون أوضح)
    app.jinja_env.filters["money"] = utils.fmt_money
    app.jinja_env.filters["status_ar"] = lambda s: utils.STATUS_AR.get(s, s)
    app.jinja_env.filters["kind_ar"] = lambda s: utils.KIND_AR.get(s, s)
    app.jinja_env.filters["cat_ar"] = lambda s: utils.CATEGORY_MAP.get(s, s)
    app.jinja_env.filters["type_ar"] = lambda t, svc=None: utils.store_label(t, svc)
    app.jinja_env.filters["pay_ar"] = lambda s: utils.PAYMENT_MAP.get(s, s)
    app.jinja_env.filters["dt"] = lambda s: utils.to_cairo(s).strftime("%Y-%m-%d %H:%M") if s else ""
    app.jinja_env.filters["remain"] = utils.remain_text
    app.jinja_env.filters["hm"] = lambda s: utils.to_cairo(s).strftime("%H:%M") if s else ""
    app.jinja_env.filters["d"] = lambda s: utils.to_cairo(s).strftime("%Y-%m-%d") if s else ""

    @app.context_processor
    def inject():
        unread = last_notif = chat_unread = 0
        admin_counts = {}
        if g.get("user") is not None:
            from .db import get_db
            row = get_db().execute("""SELECT
                (SELECT COALESCE(SUM(is_read = 0), 0) FROM notifications WHERE user_id = :u),
                (SELECT COALESCE(MAX(id), 0) FROM notifications WHERE user_id = :u),
                CASE :r WHEN 'customer' THEN (SELECT COUNT(*) FROM chats WHERE customer_id = :u AND last_msg_id > customer_read)
                        WHEN 'store' THEN (SELECT COUNT(*) FROM chats WHERE store_id = :u AND last_msg_id > store_read) ELSE 0 END""",
                {"u": g.user["id"], "r": g.user["role"]}).fetchone()
            unread, last_notif, chat_unread = row[0], row[1], row[2]
            if g.user["role"] == "admin":
                a = get_db().execute("""SELECT
                    (SELECT COUNT(*) FROM users WHERE role='store' AND approval='pending'),
                    (SELECT COUNT(*) FROM topups WHERE status='pending'),
                    (SELECT COUNT(*) FROM withdrawals WHERE status='pending'),
                    (SELECT COUNT(*) FROM complaints WHERE status='open'),
                    (SELECT COUNT(*) FROM reset_requests WHERE status='pending'),
                    (SELECT COUNT(*) FROM users WHERE last_seen >= ?)""", (int(__import__("time").time()) - ONLINE_SECONDS,)).fetchone()
                admin_counts = dict(zip(("stores", "topups", "withdrawals", "complaints", "resets", "online"), a))
        return {
            "unread": unread, "last_notif": last_notif, "chat_unread": chat_unread,
            "SUSPEND_HOURS": SUSPEND_HOURS,
            "admin_counts": admin_counts,
            "REL": latest_release(get_db()) if g.get("user") is not None else {"id": 0},
            "TYPE_ICONS": {"restaurant": "🍴", "cafe": "☕", "pharmacy": "💊", "market": "🛒", "other": "🏪"},
            "csrf_field": security.csrf_field,
            "csrf_token": security.csrf_token,
            "me": g.get("user"),
            "CATEGORIES": utils.CATEGORIES,
            "STORE_TYPES": utils.STORE_TYPES,
            "PAYMENT_METHODS": utils.PAYMENT_METHODS,
            "CUSTOMER_FEE_PCT": CUSTOMER_FEE_PCT,
            "STORE_FEE_PCT": STORE_FEE_PCT,
            "CHAT_TYPES": CHAT_STORE_TYPES,
            "cart_count": sum((session_cart().values())),
            "current_path": request.full_path.rstrip("?"),
        }

    from .blueprints import admin, auth, chat, common, push as push_bp, shop, store
    for m in (auth, shop, store, admin, common, chat, push_bp):
        app.register_blueprint(m.bp)

    @app.route("/")
    def index():
        if g.user:
            return redirect(security.home_for(g.user["role"]))
        return redirect(url_for("auth.login"))

    @app.route("/sw.js")
    def service_worker():
        # Service Worker لازم يتقدّم من الجذر عشان يغطي الموقع كله؛ مابيتخزنش عشان تحديثاته توصل
        resp = send_from_directory(app.static_folder, "sw.js", mimetype="application/javascript")
        resp.headers["Cache-Control"] = "no-cache"
        resp.headers["Service-Worker-Allowed"] = "/"
        return resp

    @app.route("/manifest.webmanifest")
    def manifest():
        resp = send_from_directory(app.static_folder, "manifest.webmanifest", mimetype="application/manifest+json")
        resp.headers["Cache-Control"] = "public, max-age=86400"
        return resp

    @app.route("/healthz")
    def healthz():
        return "ok"

    def err(code, title, msg):
        try:
            return render_template("common/error.html", code=code, title=title, msg=msg), code
        except Exception:  # مثلاً Host غير موثوق: الـ routing مش متاح، نرد بنص بسيط
            return f"{code} {title}", code

    app.register_error_handler(400, lambda e: err(400, "طلب غير صالح", "الطلب ده مش صالح. ارجع وحاول تاني."))
    app.register_error_handler(403, lambda e: err(403, "غير مسموح", "مالكش صلاحية تدخل الصفحة دي."))
    app.register_error_handler(404, lambda e: err(404, "الصفحة مش موجودة", "الرابط ده مش موجود."))
    app.register_error_handler(405, lambda e: err(405, "غير مسموح", "الطريقة دي مش مسموحة."))
    app.register_error_handler(413, lambda e: err(413, "الملف كبير", "حجم الملف أكبر من المسموح (6 ميجا)."))
    app.register_error_handler(429, lambda e: err(429, "طلبات كتيرة", "بتبعت طلبات كتير. استنى دقيقة وحاول تاني."))
    app.register_error_handler(500, lambda e: err(500, "حصلت مشكلة", "حصل خطأ عندنا. حاول تاني بعد شوية."))
    return app


def session_cart():
    from flask import session
    cart = session.get("cart")
    return cart if isinstance(cart, dict) else {}



_COMPRESSIBLE = ("text/html", "text/css", "text/plain", "application/javascript", "text/javascript",
                 "application/json", "image/svg+xml")


_gz_memo = {}


def _compress(resp):
    """gzip للـ HTML/CSS/JS/JSON/SVG (بيصغّر الصفحة 70-80% وده أهم حاجة على الموبايل).
    ملفات static بتتضغط مرة واحدة وتتخزن (مش مع كل طلب)."""
    if (resp.status_code != 200 or "gzip" not in request.headers.get("Accept-Encoding", "")
            or "Content-Encoding" in resp.headers or resp.mimetype not in _COMPRESSIBLE):
        return resp
    resp.vary.add("Accept-Encoding")
    is_static = request.endpoint == "static"
    etag = resp.headers.get("ETag")
    if is_static and etag and (request.path, etag) in _gz_memo:
        resp.direct_passthrough = False
        resp.set_data(_gz_memo[(request.path, etag)])
    else:
        if resp.direct_passthrough:  # ملفات static: نقراها كاملة (صغيرة)
            resp.direct_passthrough = False
        data = resp.get_data()
        if len(data) < 600:
            return resp
        data = gzip.compress(data, compresslevel=9 if is_static else 5, mtime=0)
        if is_static and etag and len(_gz_memo) < 200:
            _gz_memo[(request.path, etag)] = data
        resp.set_data(data)
    resp.headers["Content-Encoding"] = "gzip"
    if etag and not etag.startswith("W/"):
        resp.headers["ETag"] = "W/" + etag
    return resp
