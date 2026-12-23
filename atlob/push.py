"""إشعارات الجهاز (Web Push): بتوصل للموبايل/الكمبيوتر حتى لو الموقع مقفول أو المتصفح في الخلفية.

- مفاتيح VAPID بتتولّد تلقائياً أول مرة وبتتخزن في instance/ (احتفظ بيها في الباك أب).
- notify() بيسجّل الإشعار في طابور الطلب الحالي، وبعد ما الرد يتبعت (after_request) بيتبعت في خيط خلفي
  فمفيش أي بطء على المستخدم. لو الإشعار اتلغى (rollback) بنتأكد إنه موجود في القاعدة قبل الإرسال.
- الاشتراكات الميتة (404/410) بتتمسح لوحدها.
"""
import base64
import json
import logging
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from flask import current_app, g, has_request_context

log = logging.getLogger("atlob.push")

try:  # الميزة اختيارية: لو المكتبة مش موجودة الموقع يشتغل عادي من غيرها
    from py_vapid import Vapid
    from pywebpush import WebPushException, webpush
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    AVAILABLE = True
except Exception:  # pragma: no cover
    AVAILABLE = False
    webpush = None

_lock = threading.Lock()
_pool = None
MAX_SUBS_PER_USER = 8
BODY_MAX = 160


def _b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def keys(app):
    """(مسار المفتاح الخاص, المفتاح العام بصيغة base64url). بيتولّد مرة واحدة."""
    cached = app.extensions.get("vapid")
    if cached:
        return cached
    with _lock:
        cached = app.extensions.get("vapid")
        if cached:
            return cached
        priv = Path(app.config["DATABASE"]).parent / "vapid_private.pem"
        if priv.exists():
            v = Vapid.from_file(str(priv))
        else:
            v = Vapid()
            v.generate_keys()
            v.save_key(str(priv))
            try:
                priv.chmod(0o600)
            except OSError:
                pass
        pub = _b64url(v.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint))
        app.extensions["vapid"] = (str(priv), pub)
        return app.extensions["vapid"]


def enabled(app) -> bool:
    return AVAILABLE and app.config.get("PUSH_ENABLED", True)


# ---------------- الطابور (جوه الطلب) ----------------
def queue(user_id: int, notif_id, payload: dict):
    if not has_request_context() or not enabled(current_app):
        return
    g.setdefault("_pushes", []).append((user_id, notif_id, payload))


def flush(resp):
    """after_request: بعد ما الرد يجهز نبعت الإشعارات في الخلفية (أو فوراً لو PUSH_SYNC للاختبارات)."""
    items = g.pop("_pushes", None)
    if items:
        app = current_app._get_current_object()
        if app.config.get("PUSH_SYNC"):
            _send_all(app, items)
        else:
            global _pool
            if _pool is None:
                _pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="push")
            for i in range(0, len(items), 25):   # البث لناس كتير بيتقسّم لدفعات بتتبعت بالتوازي
                _pool.submit(_send_all, app, items[i:i + 25])
    return resp


# ---------------- الإرسال ----------------
def _send_all(app, items):
    try:
        priv, _ = keys(app)
    except Exception:
        log.exception("push: VAPID keys unavailable")
        return
    con = sqlite3.connect(app.config["DATABASE"], timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=10000")
    subject = app.config.get("VAPID_SUBJECT", "mailto:support@atlob-elqantara.com")
    try:
        for user_id, notif_id, payload in items:
            if notif_id is not None and not con.execute("SELECT 1 FROM notifications WHERE id=? AND user_id=?", (notif_id, user_id)).fetchone():
                continue  # المعاملة اتلغت: مفيش إشعار
            if not con.execute("SELECT 1 FROM users WHERE id=? AND is_active=1", (user_id,)).fetchone():
                continue  # حساب موقوف/محظور: مفيش إشعارات جهاز
            stat = payload.get("stat")   # ("broadcasts"|"releases", id): نحسب كام جهاز استلم فعلاً
            data = json.dumps({k: v for k, v in payload.items() if k != "stat"}, ensure_ascii=False)
            only_active = 0 if payload.get("kind") == "reset" else 1   # لينك الاستعادة بيوصل حتى للجهاز اللي عمل خروج
            for s in con.execute("SELECT id, endpoint, p256dh, auth FROM push_subs WHERE user_id=? AND (logged_out=0 OR ?=0)", (user_id, only_active)).fetchall():
                ok_ = _one(app, con, priv, subject, s, data)
                if stat and stat[0] in ("broadcasts", "releases"):
                    col = "push_ok" if ok_ else "push_fail"
                    con.execute(f"UPDATE {stat[0]} SET {col} = {col} + 1 WHERE id=?", (int(stat[1]),))
                    con.commit()
    except Exception:
        log.exception("push: send failed")
    finally:
        con.close()


def _one(app, con, priv, subject, s, data):
    try:
        webpush(subscription_info={"endpoint": s["endpoint"], "keys": {"p256dh": s["p256dh"], "auth": s["auth"]}},
                data=data, vapid_private_key=priv, vapid_claims={"sub": subject},
                ttl=86400, timeout=8, headers={"Urgency": "high"})
        con.execute("UPDATE push_subs SET last_ok=datetime('now') WHERE id=?", (s["id"],))
        con.commit()
        return True
    except Exception as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
        if status in (404, 410):   # الاشتراك اتلغى من المتصفح/الجهاز
            con.execute("DELETE FROM push_subs WHERE id=?", (s["id"],))
            con.commit()
        else:
            log.warning("push: %s -> %s %s", s["endpoint"][:60], status, e)
        return False


def build_payload(title, body, url="", kind="info", tag=None, notif_id=None, stat=None):
    return {"title": (title or "اطلب القنطرة")[:100], "body": (body or "")[:BODY_MAX], "url": url or "/",
            "kind": kind, "tag": tag or (f"n-{notif_id}" if notif_id else "atlob"), "ts": 0}
