"""اشتراك الجهاز في إشعارات الموقع (Web Push)."""
from flask import Blueprint, abort, current_app, g, jsonify, request

from .. import push, security as sec
from ..db import get_db, tx

bp = Blueprint("push", __name__, url_prefix="/push")
any_user = sec.login_required()


def _ok():
    if not push.enabled(current_app):
        abort(404)


@bp.route("/key")
@any_user
def key():
    _ok()
    return jsonify(key=push.keys(current_app)[1])


@bp.route("/subscribe", methods=["POST"])
@any_user
def subscribe():
    _ok()
    if sec.action_limiter.blocked(("push-sub", g.user["id"])):
        abort(429)
    sec.action_limiter.hit(("push-sub", g.user["id"]))
    j = request.get_json(silent=True) or {}
    ep, k = str(j.get("endpoint") or ""), j.get("keys") or {}
    p256, auth = str(k.get("p256dh") or ""), str(k.get("auth") or "")
    if not (ep.startswith("https://") and len(ep) <= 700 and 20 <= len(p256) <= 200 and 8 <= len(auth) <= 100):
        return jsonify(ok=False, message="اشتراك غير صالح."), 400
    db = get_db()
    with tx(db):
        # نفس الجهاز لو دخل بحساب تاني الاشتراك بيتنقل للحساب الحالي
        db.execute("""INSERT INTO push_subs (user_id, endpoint, p256dh, auth, ua) VALUES (?,?,?,?,?)
                      ON CONFLICT(endpoint) DO UPDATE SET user_id=excluded.user_id, p256dh=excluded.p256dh, auth=excluded.auth, ua=excluded.ua, logged_out=0""",
                   (g.user["id"], ep, p256, auth, (request.headers.get("User-Agent") or "")[:160]))
        db.execute("""DELETE FROM push_subs WHERE user_id=? AND id NOT IN
                      (SELECT id FROM push_subs WHERE user_id=? ORDER BY id DESC LIMIT ?)""",
                   (g.user["id"], g.user["id"], push.MAX_SUBS_PER_USER))
    return jsonify(ok=True)


@bp.route("/unsubscribe", methods=["POST"])
@any_user
def unsubscribe():
    j = request.get_json(silent=True) or {}
    db = get_db()
    with tx(db):
        # تسجيل خروج: الجهاز مابيستقبلش إشعارات الحساب (رسايل/طلبات)، لكنه بيفضل مسجّل عشان لينك استعادة كلمة السر يوصله
        db.execute("UPDATE push_subs SET logged_out=1 WHERE user_id=? AND endpoint=?", (g.user["id"], str(j.get("endpoint") or "")))
    return jsonify(ok=True)


@bp.route("/test", methods=["POST"])
@any_user
def test():
    """إشعار تجريبي عشان المستخدم يتأكد إن الإشعارات بتوصله."""
    _ok()
    if sec.action_limiter.blocked(("push-test", g.user["id"])):
        abort(429)
    sec.action_limiter.hit(("push-test", g.user["id"]))
    push.queue(g.user["id"], None, push.build_payload("✅ تم تفعيل الإشعارات", f"أهلاً {g.user['name']}، هتوصلك الإشعارات الجديدة هنا حتى لو الموقع مقفول.",
                                                    "/", "info", "atlob-test"))
    return jsonify(ok=True)
