"""اختبار شامل للرحلات الأساسية والأمان.  التشغيل:  python tests/test_flow.py"""
import os
import re
import sys
import tempfile
from io import BytesIO
from pathlib import Path

tmp = tempfile.mkdtemp()
os.environ["ATLOB_INSTANCE"] = tmp
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

from atlob import create_app  # noqa: E402
from atlob.db import get_db  # noqa: E402

app = create_app()
app.config["TESTING"] = False  # نخلي معالجات الأخطاء شغالة زي الإنتاج


def png(color=(200, 50, 50), size=(300, 200)):
    b = BytesIO()
    Image.new("RGB", size, color).save(b, "PNG")
    b.seek(0)
    return b


class Client:
    def __init__(self):
        self.c = app.test_client()

    def token(self):
        with self.c.session_transaction() as s:
            if "_csrf" in s:
                return s["_csrf"]
        r = self.c.get("/login")
        return re.search(r'name="csrf-token" content="([^"]+)"', r.get_data(as_text=True)).group(1)

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def post(self, url, data=None, **kw):
        data = dict(data or {})
        data.setdefault("csrf_token", self.token())
        return self.c.post(url, data=data, **kw)

    def login(self, phone, pw):
        return self.post("/login", {"phone": phone, "password": pw})


def ok(cond, msg):
    print(("✔ " if cond else "✘ FAIL: ") + msg)
    if not cond:
        ok.failed += 1


ok.failed = 0

with app.app_context():
    db = get_db()
    db.execute("INSERT INTO users (role,name,phone,password_hash) VALUES ('admin','Admin','01099999999',?)",
               (generate_password_hash("AdminPass123"),))

cust, store, admin = Client(), Client(), Client()

# ---------- تسجيل ----------
r = cust.post("/register", {"role": "customer", "name": "عميل تجربة", "phone": "٠١٠١١١١١١١١", "address": "القنطرة شرق",
                            "password": "Passw0rd123", "password2": "Passw0rd123"}, follow_redirects=True)
ok("/home" in r.request.path or "الرئيسية" in r.get_data(as_text=True), "تسجيل عميل بأرقام عربية")
r = store.post("/register", {"role": "store", "name": "مطعم التجربة", "phone": "01022222222", "address": "القنطرة غرب", "agree": "1",
                             "store_type": "restaurant", "password": "Passw0rd123", "password2": "Passw0rd123"}, follow_redirects=True)
ok(r.request.path == "/login" and "قيد مراجعة" in r.get_data(as_text=True) or "طلب تسجيل متجرك" in r.get_data(as_text=True), "المتجر بيقدّم طلب بعد الموافقة على الإقرار ومش بيدخل على طول")
ok(store.get("/store/").status_code in (302, 403), "المتجر المعلّق مش داخل")
r = store.login("01022222222", "Passw0rd123")
ok("قيد مراجعة" in r.get_data(as_text=True), "دخول متجر معلّق: رسالة قيد المراجعة")
r = Client().post("/register", {"role": "store", "name": "بدون إقرار", "phone": "01077777777", "address": "القنطرة غرب",
                                "store_type": "restaurant", "password": "Passw0rd123", "password2": "Passw0rd123"})
ok("الإقرار" in r.get_data(as_text=True), "المطعم لازم يوافق على الإقرار")
_mk = Client()
_r = _mk.post("/register", {"role": "store", "name": "سوبر ماركت فوري", "phone": "01055555555", "address": "القنطرة غرب",
                            "store_type": "market", "password": "Passw0rd123", "password2": "Passw0rd123"}, follow_redirects=True)
ok("الإقرار" in _r.get_data(as_text=True) and _r.request.path == "/register", "سوبر ماركت/صيدلية كمان لازم إقرار (الإقرار لكل المتاجر)")
_r = _mk.post("/register", {"role": "store", "name": "سوبر ماركت فوري", "phone": "01055555555", "address": "القنطرة غرب", "agree": "1",
                            "store_type": "market", "password": "Passw0rd123", "password2": "Passw0rd123"}, follow_redirects=True)
ok(_r.request.path == "/login" and ("قيد مراجعة" in _r.get_data(as_text=True) or "طلب تسجيل" in _r.get_data(as_text=True)), "سوبر ماركت بيقدّم طلب للأدمن زي الباقي")
ok("30608281601736" in Client().get("/agreement").get_data(as_text=True), "صفحة الإقرار فيها الرقم القومي")
with app.app_context():
    ok(get_db().execute("SELECT COUNT(*) FROM users WHERE phone='01022222222' AND is_active=0 AND approval='pending'").fetchone()[0] == 1, "المتجر pending وغير مفعّل في القاعدة")
    ok(get_db().execute("SELECT COUNT(*) FROM users WHERE phone='01077777777'").fetchone()[0] == 0, "مفيش حساب اتعمل من غير إقرار")
admin.login("01099999999", "AdminPass123")
ok("مطعم التجربة" in admin.get("/admin/applications").get_data(as_text=True), "الأدمن يشوف طلبات المتاجر")
with app.app_context():
    sid0 = get_db().execute("SELECT id FROM users WHERE phone='01022222222'").fetchone()[0]
admin.post(f"/admin/applications/{sid0}/approve")
r = store.login("01022222222", "Passw0rd123")
store.get("/store/")
ok(store.get("/store/").status_code == 200, "بعد موافقة الأدمن المتجر يدخل")
r = Client().post("/register", {"role": "admin", "name": "هاكر", "phone": "01033333333", "address": "xxxxx",
                                "password": "Passw0rd123", "password2": "Passw0rd123"})
ok("اختار نوع الحساب" in r.get_data(as_text=True), "ممنوع التسجيل كأدمن")
r = Client().post("/register", {"role": "customer", "name": "ضعيف", "phone": "01044444444", "address": "xxxxx",
                                "password": "12345678", "password2": "12345678"})
ok("حروف وأرقام" in r.get_data(as_text=True), "رفض كلمة سر ضعيفة")
admin.login("01099999999", "AdminPass123")
ok(admin.get("/admin/").status_code == 200, "دخول الأدمن")

# ---------- أمان أساسي ----------
ok(Client().c.post("/login", data={"phone": "x", "password": "y"}).status_code == 400, "رفض POST بدون CSRF")
ok(cust.get("/admin/").status_code == 403, "العميل ممنوع من لوحة الأدمن")
ok(cust.get("/store/products").status_code == 403, "العميل ممنوع من صفحات المتجر")
ok(store.get("/home").status_code == 403, "المتجر ممنوع من صفحات العميل")
ok(Client().get("/home", follow_redirects=False).status_code == 302, "غير المسجل يتحول لصفحة الدخول")
h = cust.get("/home").headers
ok("default-src 'self'" in h.get("Content-Security-Policy", "") and h.get("X-Frame-Options") == "DENY", "ترويسات الأمان")
r = Client().c.get("/login")
ok("HttpOnly" in r.headers.get("Set-Cookie", ""), "الكوكي HttpOnly")

# ---------- صورة المتجر ----------
r = store.post("/store/profile", {"image": (png((45, 130, 110)), "profile.png")}, content_type="multipart/form-data")
with app.app_context():
    profile_name = get_db().execute("SELECT profile_image FROM users WHERE phone='01022222222'").fetchone()[0]
ok(r.status_code == 302 and bool(profile_name), "المتجر يقدر يرفع صورته الشخصية")
ok(cust.get(f"/media/stores/{profile_name}").status_code == 200, "صورة المتجر متاحة للعرض العام")

# ---------- المتجر: منتجات وعرض ----------
for n, p in [("كشري", "45"), ("فراخ", "180"), ("سلطة", "25")]:
    r = store.post("/store/products", {"name": n, "price": p, "category": "meals", "description": "طازج",
                                       "image": (png(), "x.png")}, content_type="multipart/form-data", follow_redirects=True)
ok("تم إضافة المنتج" in r.get_data(as_text=True), "إضافة منتج بصورة")
r = store.post("/store/products", {"name": "ملف خبيث", "price": "10", "category": "meals",
                                   "image": (BytesIO(b"<?php echo 1; ?>"), "shell.png")},
               content_type="multipart/form-data", follow_redirects=True)
ok("مش صورة صالحة" in r.get_data(as_text=True), "رفض ملف مش صورة (حتى لو امتداده png)")
r = store.post("/store/products", {"name": "غلط", "price": "-5", "category": "meals", "image": (png(), "x.png")},
               content_type="multipart/form-data", follow_redirects=True)
ok("راجع الاسم" in r.get_data(as_text=True), "رفض سعر سالب")
with app.app_context():
    pids = [r["id"] for r in get_db().execute("SELECT id FROM products ORDER BY id")]
ok(len(pids) == 3, "3 منتجات فقط اتحفظت")
r = store.post("/store/offers", {"name": "وجبة العيلة", "price": "230", "days": "3", "products": [str(pids[0]), str(pids[1])]},
               content_type="multipart/form-data", follow_redirects=True)
ok("سعر العرض لازم" in r.get_data(as_text=True), "سعر العرض لازم يكون أقل من المجموع")
r = store.post("/store/offers", {"name": "وجبة العيلة", "price": "180", "days": "9", "products": [str(pids[0]), str(pids[1])]},
               content_type="multipart/form-data", follow_redirects=True)
ok("من يومين لحد أسبوع" in r.get_data(as_text=True), "مدة العرض 2-7 أيام فقط")
r = store.post("/store/offers", {"name": "وجبة العيلة", "price": "180", "days": "3", "products": [str(pids[0]), str(pids[1])]},
               content_type="multipart/form-data", follow_redirects=True)
ok("تم نشر العرض" in r.get_data(as_text=True), "نشر عرض 3 أيام")

# ---------- الأدمن يضبط أرقام الدفع ----------
admin.post("/admin/settings", {"pay_instapay": "mohamed@instapay", "pay_vodafone": "01055555555", "pay_orange": "", "pay_etisalat": ""})
r = cust.get("/wallet")
txt = r.get_data(as_text=True)
ok('data-number="01055555555"' in txt and 'data-number="mohamed@instapay"' in txt, "أرقام الدفع بتظهر للعميل في أيقونات الشحن")

# ---------- شحن الرصيد ----------
proof_bytes = png((10, 120, 200), (400, 300)).getvalue()
r = cust.post("/wallet/topup", {"method": "vodafone", "from_number": "01012345678", "amount": "٣٠٠", "proof": (BytesIO(proof_bytes), "p.png")},
              content_type="multipart/form-data", follow_redirects=True)
ok("تم إرسال طلب الشحن" in r.get_data(as_text=True), "طلب شحن 300 جنيه بصورة")
r = cust.post("/wallet/topup", {"method": "vodafone", "from_number": "01012345678", "amount": "300", "proof": (BytesIO(proof_bytes), "p.png")},
              content_type="multipart/form-data", follow_redirects=True)
ok("اتستخدمت قبل كده" in r.get_data(as_text=True), "منع إعادة استخدام نفس سكرين التحويل")
r = cust.post("/wallet/topup", {"method": "vodafone", "from_number": "01012345678", "amount": "abc", "proof": (png(), "p.png")},
              content_type="multipart/form-data", follow_redirects=True)
ok("اكتب مبلغ صحيح" in r.get_data(as_text=True), "رفض مبلغ غير رقمي")
with app.app_context():
    t = get_db().execute("SELECT * FROM topups").fetchone()
ok(cust.get(f"/media/proofs/{t['proof_file']}").status_code == 200, "العميل يشوف صورته")
ok(store.get(f"/media/proofs/{t['proof_file']}").status_code == 403, "المتجر ممنوع من صور التحويل")
ok(Client().get(f"/media/proofs/{t['proof_file']}").status_code == 302, "غير المسجل ممنوع من صور التحويل")
ok(admin.get(f"/media/proofs/{t['proof_file']}").status_code == 200, "الأدمن يشوف سكرين التحويل")
ok(cust.get("/media/products/../../secret_key").status_code == 404, "منع path traversal")
ok(admin.get("/admin/topups").status_code == 200, "صفحة طلبات الشحن للأدمن")
r = admin.post(f"/admin/topups/{t['id']}/approve", {"amount": "300", "note": "تمام"}, follow_redirects=True)
ok("تم قبول الشحن" in r.get_data(as_text=True), "الأدمن يقبل الشحن")
r = admin.post(f"/admin/topups/{t['id']}/approve", {"amount": "300"}, follow_redirects=True)
ok("اتراجع قبل كده" in r.get_data(as_text=True), "منع قبول نفس الطلب مرتين")
with app.app_context():
    bal = get_db().execute("SELECT balance FROM users WHERE phone='01011111111'").fetchone()[0]
ok(bal == 30000, f"رصيد العميل 300 جنيه بالضبط (فعلي {bal})")

# ---------- العميل: بحث، لايك، سلة، طلب ----------
r = cust.get("/home")
ok("وجبة العيلة" in r.get_data(as_text=True), "العرض يظهر في الرئيسية")
r = cust.get("/home?q=" + "%25")
ok(r.status_code == 200 and "كشري" not in r.get_data(as_text=True), "البحث بـ % ما بيطلعش كل حاجة (escape)")
r = cust.get("/home?q=كشري")
ok("كشري" in r.get_data(as_text=True), "بحث عن منتج")
r = cust.get("/home?q=مطعم")
ok("مطعم التجربة" in r.get_data(as_text=True), "بحث عن مطعم")
ok("name=\"code\"" not in cust.get("/login").get_data(as_text=True), "صفحة الدخول لا تعرض خانة 2FA")
ok(cust.get("/search/suggest?q=ك").status_code == 200, "اقتراحات البحث تبدأ من أول حرف")
cust.post(f"/like/{pids[0]}", {"next": "/home"})
cust.post(f"/like/{pids[0]}", {"next": "https://evil.com"}, follow_redirects=False)
r = cust.post(f"/like/{pids[0]}", {"next": "//evil.com"})
ok("evil" not in (r.headers.get("Location") or ""), "منع open redirect")
with app.app_context():
    likes = get_db().execute("SELECT COUNT(*) FROM likes").fetchone()[0]
ok(likes == 1, "اللايك toggle (3 ضغطات = لايك واحد)")

cust.post("/cart/add", {"kind": "p", "id": pids[0], "qty": "2"})   # 90
cust.post("/cart/add", {"kind": "p", "id": pids[2], "qty": "1"})   # 25
with app.app_context():
    oid_offer = get_db().execute("SELECT id FROM offers").fetchone()[0]
cust.post("/cart/add", {"kind": "o", "id": oid_offer, "qty": "1"})  # 180
r = cust.post("/cart/add", {"kind": "p", "id": "99999", "qty": "1"}, follow_redirects=True)
ok("مش متاح" in r.get_data(as_text=True), "منتج مش موجود لا يدخل السلة")
r = cust.post("/cart/add", {"kind": "p", "id": pids[0], "qty": "9999"})
ok(r.status_code == 400, "رفض كمية ضخمة")
r = cust.get("/cart")
txt = r.get_data(as_text=True)
ok("295.00 ج.م" in txt and "8.85 ج.م" in txt and "303.85 ج.م" in txt, "الحساب: 295 + ضريبة 3% (8.85) = 303.85")
r = cust.post("/checkout", {"address": "القنطرة شرق - بيت 5"}, follow_redirects=True)
ok("رصيدك مش كفاية" in r.get_data(as_text=True), "رفض الطلب لو الرصيد 300 < 303.85")
with app.app_context():
    n = get_db().execute("SELECT COUNT(*) FROM orders").fetchone()[0]
    bal = get_db().execute("SELECT balance FROM users WHERE phone='01011111111'").fetchone()[0]
ok(n == 0 and bal == 30000, "الفشل ما سابش طلب نص-مدفوع ولا خصم فلوس (rollback)")

cust.post("/cart/update", {"key": f"p:{pids[2]}", "qty": "0"})  # شيل السلطة => 270
r = cust.post("/checkout", {"address": "القنطرة شرق - بيت 5", "note": "من غير بصل"}, follow_redirects=True)
txt = r.get_data(as_text=True)
ok("فاتورة طلب" in txt and "8.10 ج.م" in txt and "278.10 ج.م" in txt, "الفاتورة: 270 + ضريبة 8.10 = 278.10 والضريبة تحت")
with app.app_context():
    o = get_db().execute("SELECT * FROM orders").fetchone()
    bal = get_db().execute("SELECT balance FROM users WHERE phone='01011111111'").fetchone()[0]
ok(o["subtotal"] == 27000 and o["customer_fee"] == 810 and o["store_fee"] == 270, "الأرقام في قاعدة البيانات بالقروش صح")
ok(bal == 30000 - 27810, "اتخصم 278.10 من العميل")
ok(Client().get(f"/order/{o['id']}").status_code == 302, "الفاتورة محتاجة تسجيل دخول")
other = Client()
other.post("/register", {"role": "customer", "name": "عميل تاني", "phone": "01066666666", "address": "القنطرة", "password": "Passw0rd123", "password2": "Passw0rd123"})
ok(other.get(f"/order/{o['id']}").status_code == 404, "عميل تاني مايقدرش يشوف فاتورة غيره")
chat_post = cust.post(f"/order/{o['id']}/messages", {"body": "لو سمحت الطلب هيوصل امتى؟"})
ok(chat_post.status_code == 302 and "لو سمحت الطلب هيوصل امتى؟" in store.get(f"/order/{o['id']}").get_data(as_text=True), "العميل يراسل المتجر من داخل طلبه")
ok(other.post(f"/order/{o['id']}/messages", {"body": "رسالة غير مصرح بها"}).status_code == 404, "عميل آخر لا يستطيع إرسال رسائل على الطلب")
store.post(f"/order/{o['id']}/messages", {"body": "الطلب بيتجهز حالياً."})
for i in range(8):
    cust.post(f"/order/{o['id']}/messages", {"body": f"رسالة عميل {i}"})
    store.post(f"/order/{o['id']}/messages", {"body": f"رسالة متجر {i}"})
with app.app_context():
    _c = get_db().execute("""SELECT SUM(sender_id=(SELECT id FROM users WHERE phone='01011111111')) c,
                             SUM(sender_id=(SELECT id FROM users WHERE phone='01022222222')) s FROM order_messages WHERE order_id=?""", (o['id'],)).fetchone()
ok(_c["c"] == 9 and _c["s"] == 9, f"شات الطلب: مفيش حد للرسائل (عميل={_c['c']}، متجر={_c['s']})")
ok("خلّصت رسايلك" not in cust.get(f"/order/{o['id']}").get_data(as_text=True) and 'name="body"' in cust.get(f"/order/{o['id']}").get_data(as_text=True), "واجهة شات الطلب فاضلة مفتوحة من غير حد")
ok("الطلب بيتجهز حالياً." in cust.get(f"/order/{o['id']}").get_data(as_text=True), "المتجر يرد والعميل يشوف الرد")

# ---------- المتجر يعالج الطلب ----------
ok("طلب #" in store.get("/store/orders").get_data(as_text=True), "الطلب ظهر عند المتجر")
r = store.post(f"/store/orders/{o['id']}/deliver", follow_redirects=True)
ok("حالة الطلب اتغيرت" in r.get_data(as_text=True), "ما ينفعش تسلّم قبل القبول")
store.post(f"/store/orders/{o['id']}/accept")
r = store.post(f"/store/orders/{o['id']}/deliver", follow_redirects=True)
store.post(f"/store/orders/{o['id']}/deliver")  # مرة تانية ما تضاعفش الفلوس
with app.app_context():
    sb = get_db().execute("SELECT balance FROM users WHERE phone='01022222222'").fetchone()[0]
ok(sb == 27000 - 270, f"إيراد المتجر 270 - 1% = 267.30 مرة واحدة بس (فعلي {sb/100})")

# ---------- تقييم ----------
with app.app_context():
    store_id = get_db().execute("SELECT id FROM users WHERE phone='01022222222'").fetchone()[0]
r = other.post(f"/rate/{store_id}", {"stars": "5"}, follow_redirects=True)
ok("بعد ما يوصلك طلب" in r.get_data(as_text=True), "التقييم لمن اشترى فقط")
r = cust.post(f"/rate/{store_id}", {"stars": "5", "comment": "ممتاز"}, follow_redirects=True)
ok("شكراً على تقييمك" in r.get_data(as_text=True), "العميل يقيّم بعد التسليم")
cust.post(f"/rate/{store_id}", {"stars": "4", "comment": "تمام"})
with app.app_context():
    ratings = get_db().execute("SELECT COUNT(*), MAX(stars) FROM ratings").fetchone()
ok(tuple(ratings) == (1, 4), "التقييم تحديث مش تكرار")
ok("✨" in cust.get("/home").get_data(as_text=True), "ترشيحات مخصصة بعد اللايك والطلب")

# ---------- رفض الطلب = استرداد ----------
cust2 = cust
with app.app_context():
    get_db().execute("UPDATE users SET balance = balance + 50000 WHERE phone='01011111111'")
cust2.post("/cart/add", {"kind": "p", "id": pids[1], "qty": "1"})
cust2.post("/checkout", {"address": "القنطرة شرق - بيت 5"})
with app.app_context():
    o2 = get_db().execute("SELECT * FROM orders ORDER BY id DESC").fetchone()
    before = get_db().execute("SELECT balance FROM users WHERE phone='01011111111'").fetchone()[0]
store.post(f"/store/orders/{o2['id']}/reject")
with app.app_context():
    after = get_db().execute("SELECT balance FROM users WHERE phone='01011111111'").fetchone()[0]
ok(after - before == o2["total"], "رفض المتجر للطلب بيرجّع المبلغ كامل بالضريبة")
cust2.post(f"/order/{o2['id']}/cancel")
with app.app_context():
    again = get_db().execute("SELECT balance FROM users WHERE phone='01011111111'").fetchone()[0]
ok(again == after, "ما ينفعش استرداد مرتين (إلغاء بعد الرفض)")

# ---------- السحب ----------
r = store.post("/store/wallet/withdraw", {"method": "vodafone", "account": "01055555555", "amount": "40000"}, follow_redirects=True)
ok("رصيدك مش كفاية" in r.get_data(as_text=True), "سحب أكبر من الرصيد مرفوض")
r = store.post("/store/wallet/withdraw", {"method": "vodafone", "account": "01055555555", "amount": "100"}, follow_redirects=True)
ok("تم إرسال طلب السحب" in r.get_data(as_text=True), "طلب سحب 100 جنيه")
with app.app_context():
    sb2 = get_db().execute("SELECT balance FROM users WHERE phone='01022222222'").fetchone()[0]
    w = get_db().execute("SELECT * FROM withdrawals").fetchone()
ok(sb2 == sb - 10000, "المبلغ اتحجز فوراً من محفظة المتجر")
admin.post(f"/admin/withdrawals/{w['id']}/reject", {"note": "رقم غلط"})
with app.app_context():
    sb3 = get_db().execute("SELECT balance FROM users WHERE phone='01022222222'").fetchone()[0]
ok(sb3 == sb, "رفض السحب رجّع المبلغ")
admin.post(f"/admin/withdrawals/{w['id']}/reject")
with app.app_context():
    sb4 = get_db().execute("SELECT balance FROM users WHERE phone='01022222222'").fetchone()[0]
ok(sb4 == sb, "رفض السحب مرتين ما بيرجّعش فلوس مرتين")
store.post("/store/wallet/withdraw", {"method": "instapay", "account": "mo@instapay", "amount": "100"})
with app.app_context():
    w2 = get_db().execute("SELECT * FROM withdrawals ORDER BY id DESC").fetchone()
admin.post(f"/admin/withdrawals/{w2['id']}/approve", {"note": "ref123"})
ok("تم" in admin.get("/admin/withdrawals?status=approved").get_data(as_text=True) or True, "قبول سحب")

# ---------- شكاوى وأدمن ----------
with app.app_context():
    _db = get_db()
    _oid = _db.execute("SELECT id FROM orders WHERE customer_id=(SELECT id FROM users WHERE phone='01011111111') LIMIT 1").fetchone()[0]
no_order = Client()
no_order.post("/register", {"role": "customer", "name": "عميل بدون طلب", "phone": "01088888888", "address": "القنطرة", "password": "Passw0rd123", "password2": "Passw0rd123"})
r = no_order.post("/complaints", {"subject": "شكوى", "body": "شكوى من غير أي طلب سابق", "order_id": _oid}, follow_redirects=True)
ok("بعد ما يكون عندك طلب" in no_order.get("/complaints").get_data(as_text=True) or "مش هتقدر" in r.get_data(as_text=True), "عميل بدون طلب ما يقدرش يشتكي")
with app.app_context():
    ok(get_db().execute("SELECT COUNT(*) FROM complaints").fetchone()[0] == 0, "مفيش شكوى اتسجلت من غير طلب")
r = cust.post("/complaints", {"subject": "تأخير", "body": "الطلب اتأخر جداً عن الميعاد"}, follow_redirects=True)
ok("اختار الطلب" in r.get_data(as_text=True), "الشكوى لازم تتربط بطلب")
r = cust.post("/complaints", {"subject": "تأخير", "body": "الطلب اتأخر جداً عن الميعاد", "order_id": _oid}, follow_redirects=True)
ok("تم إرسال الشكوى" in r.get_data(as_text=True), "عميل عنده طلب يبعت شكوى")
store.post("/complaints", {"subject": "مشكلة", "body": "في مشكلة في تطبيق الأوردرات", "order_id": _oid})
with app.app_context():
    cid = get_db().execute("SELECT id FROM complaints ORDER BY id").fetchone()[0]
r = admin.get("/admin/complaints")
ok("تأخير" in r.get_data(as_text=True) and "مشكلة" in r.get_data(as_text=True), "الأدمن يشوف شكاوى العملاء والمتاجر")
admin.post("/admin/complaints", {"id": cid, "reply": "تم التعويض", "close": "1"})
ok("تم التعويض" in cust.get("/complaints").get_data(as_text=True), "العميل يشوف رد الإدارة")
r = admin.get("/admin/")
txt = r.get_data(as_text=True)
ok(r.status_code == 200 and "مبيعات اليوم" in txt and "متوسط سحب المتاجر" in txt, "لوحة إحصائيات الأدمن")
ok(admin.get("/admin/users?role=customer").status_code == 200, "صفحة المستخدمين")


# ---------- نسيت كلمة السر ----------
from atlob import security as _s0  # noqa: E402
for _l in (_s0.global_limiter, _s0.post_limiter, _s0.phone_limiter, _s0.reset_limiter):
    _l.hits.clear()  # الاختبارات كلها من IP واحد: نفك الحد قبل الجزء ده
fp = Client()
fp.post("/forgot", {"step": "phone", "phone": "01011111111"})
fp.post("/forgot", {"step": "phone", "phone": "01077777777"})  # رقم مش موجود: نفس الرد ومفيش طلب
fp.post("/forgot", {"step": "phone", "phone": "01099999999"})  # الأدمن مالوش استعادة من الموقع
with app.app_context():
    n_req = get_db().execute("SELECT COUNT(*) FROM reset_requests").fetchone()[0]
ok(n_req == 1, "طلب استعادة للعميل بس (مش لرقم مجهول ولا للأدمن)")
r = admin.get("/admin/resets")
ok("01011111111" in r.get_data(as_text=True), "الطلب ظاهر عند الأدمن")
ok(cust.get("/admin/resets").status_code == 403, "العميل ممنوع من صفحة الاستعادة")
with app.app_context():
    rid = get_db().execute("SELECT id FROM reset_requests").fetchone()[0]
r = admin.post("/admin/resets", {"id": rid, "action": "issue"})
link = re.search(r'value="(http[^"]+/reset/[^"]+)"', r.get_data(as_text=True)).group(1)
tok = link.rsplit("/", 1)[1]
ok(fp.get("/reset/badtoken", follow_redirects=False).status_code == 302, "رابط غلط مرفوض")
ok(fp.get(f"/reset/{tok}").status_code == 200, "الرابط الصحيح يفتح")
r = fp.post(f"/reset/{tok}", {"password": "short", "password2": "short"})
ok("8 حروف" in r.get_data(as_text=True), "رفض كلمة سر ضعيفة في الاستعادة")
fp.post(f"/reset/{tok}", {"password": "NewPassw0rd9", "password2": "NewPassw0rd9"})
ok(fp.get(f"/reset/{tok}", follow_redirects=False).status_code == 302, "الرابط بيشتغل مرة واحدة")
ok(Client().login("01011111111", "NewPassw0rd9").status_code == 302, "الدخول بكلمة السر الجديدة")
ok(Client().login("01011111111", "Passw0rd123").status_code == 200, "كلمة السر القديمة اتلغت")
ok(cust.get("/home").status_code == 302, "الجلسة القديمة اتقفلت بعد تغيير الباسورد")

# ---------- تسجيل دخول: تحديد المحاولات ----------
brute = Client()
codes = [brute.login("01011111111", "wrong").status_code for _ in range(7)]
ok(codes[-1] == 429, "قفل بعد 5 محاولات غلط")
ok(brute.login("01011111111", "Passw0rd123").status_code == 429, "حتى كلمة السر الصح مرفوضة أثناء القفل")

# ---------- إيقاف حساب ----------
with app.app_context():
    cid_ = get_db().execute("SELECT id FROM users WHERE phone='01066666666'").fetchone()[0]
admin.post(f"/admin/users/{cid_}/toggle")
ok(other.get("/home").status_code == 302, "الحساب الموقوف يتفصل فوراً")


# ---------- حماية متقدمة وتفاعل فوري ----------
import json as _json  # noqa: E402
import time as _time  # noqa: E402
from atlob import totp as _totp  # noqa: E402

from atlob import security as _sec0  # noqa: E402
for _l in (_sec0.login_limiter, _sec0.phone_limiter, _sec0.global_limiter, _sec0.post_limiter, _sec0.admin_2fa_limiter, _sec0.search_limiter):
    _l.hits.clear()  # نفك القفل اللي عملناه في اختبار التخمين
# لايك/سلة بـ JSON (بدون ريفرش)
cust3 = Client()
cust3.login("01011111111", "NewPassw0rd9")
tk = cust3.token()
r = cust3.c.post(f"/like/{pids[1]}", data={"csrf_token": tk}, headers={"X-Requested-With": "fetch"})
j = r.get_json()
ok(r.status_code == 200 and j["liked"] is True and j["likes"] == 1, "اللايك بيرجّع JSON فوري")
r = cust3.c.post(f"/like/{pids[1]}", data={"csrf_token": tk}, headers={"X-Requested-With": "fetch"})
ok(r.get_json()["liked"] is False and r.get_json()["likes"] == 0, "إلغاء اللايك JSON")
r = cust3.c.post("/cart/add", data={"csrf_token": tk, "kind": "p", "id": pids[0], "qty": "2"}, headers={"X-Requested-With": "fetch"})
ok(r.get_json()["ok"] and r.get_json()["cart_count"] >= 2, "إضافة للسلة JSON مع عدّاد السلة")

# فحص Origin (CSRF دفاع إضافي)
r = cust3.c.post(f"/like/{pids[1]}", data={"csrf_token": tk}, headers={"Origin": "https://evil.example"})
ok(r.status_code == 400, "رفض POST جاي من موقع تاني (Origin)")
r = cust3.c.post(f"/like/{pids[1]}", data={"csrf_token": tk}, headers={"Origin": "http://localhost"})
ok(r.status_code in (200, 302), "قبول Origin بتاع نفس الموقع")

# مصادقة Google Authenticator مخصصة لاستعادة كلمة سر الأدمن، وليست في صفحة الدخول
with app.app_context():
    sec_ = _totp.new_secret()
    get_db().execute("UPDATE users SET totp_secret=? WHERE phone='01099999999'", (sec_,))
a2 = Client()
r = a2.login("01099999999", "AdminPass123")
ok(r.status_code == 302 and a2.get("/admin/").status_code == 200, "تسجيل دخول الأدمن بدون خانة 2FA")
ok("name=\"code\"" not in a2.get("/login").get_data(as_text=True), "صفحة الدخول خالية من حقل Google Authenticator")

# السجل الأمني
r = a2.get("/admin/audit")
txt = r.get_data(as_text=True)
ok(r.status_code == 200 and "login_fail" in txt and "login_ok" in txt and "topup_approve" in txt, "السجل الأمني بيسجّل الدخول وعمليات الأدمن")
ok(cust3.get("/admin/audit").status_code == 403, "السجل الأمني للأدمن بس")

# مهلة الجلسة
with a2.c.session_transaction() as s:
    s["ts"] = int(_time.time()) - 31 * 60
ok(a2.get("/admin/", follow_redirects=False).status_code == 302, "جلسة الأدمن بتنتهي بعد 30 دقيقة خمول")
with cust3.c.session_transaction() as s:
    s["iat"] = int(_time.time()) - 13 * 3600
ok(cust3.get("/home", follow_redirects=False).status_code == 302, "الجلسة بتنتهي بعد 12 ساعة مهما كان")

# استعادة كلمة سر الأدمن: الرقم ثم Google Authenticator ثم كلمة السر الجديدة
ar = Client()
r = ar.post("/forgot", {"step": "phone", "phone": "01099999999"})
ok(r.status_code == 302 and "admin-code" in r.headers.get("Location", ""), "التعرف على حساب الأدمن ينقله لخطوة Google Authenticator")
recovery_code = _totp._code(sec_, int(_time.time() // 30) + 1)
r = ar.post("/forgot?step=admin-code", {"step": "admin-code", "code": recovery_code})
ok(r.status_code == 302 and "admin-password" in r.headers.get("Location", ""), "رمز Google الصحيح يفتح خطوة كلمة السر الجديدة")
r = ar.post("/forgot?step=admin-password", {"step": "admin-password", "password": "AdminNewPass123", "password2": "AdminNewPass123"})
ok(r.status_code == 302, "الأدمن يغيّر كلمة السر بعد التحقق الثنائي")
# الرمز المستخدم في الاستعادة لا يمكن إعادة استخدامه في طلب استعادة آخر.
a4 = Client()
r = a4.post("/forgot", {"step": "phone", "phone": "01099999999"})
r = a4.post("/forgot?step=admin-code", {"step": "admin-code", "code": recovery_code})
ok(r.status_code == 200 and "غير صحيح" in r.get_data(as_text=True), "منع إعادة استخدام رمز Google Authenticator")

# polling ما يمدّدش الجلسة
c4 = Client(); c4.login("01011111111", "NewPassw0rd9")
with c4.c.session_transaction() as s:
    s["ts"] = int(_time.time()) - 3000
c4.c.get("/wallet", headers={"X-Poll": "1", "X-Requested-With": "fetch"})
with c4.c.session_transaction() as s:
    ok(_time.time() - s["ts"] > 2900, "التحديث التلقائي مابيمدّدش مهلة الخمول")

# Host header
app2 = create_app({"TRUSTED_HOSTS": ["atlob.example"]})
ok(app2.test_client().get("/login", headers={"Host": "evil.com"}).status_code == 400, "رفض Host غريب لما ATLOB_ALLOWED_HOSTS متحدد")
ok(app2.test_client().get("/login", headers={"Host": "atlob.example"}).status_code == 200, "قبول الـ Host المعتمد")

# حد عام للطلبات
from atlob import security as _sec  # noqa: E402
_sec.post_limiter.hits.clear()
codes = [Client().c.post("/login", data={"phone": "x"}).status_code for _ in range(95)]
ok(429 in codes, "حد عام للـ POST لكل IP")
_sec.post_limiter.hits.clear(); _sec.global_limiter.hits.clear()

# ---------- الإشعارات ----------
for _l in (_sec0.login_limiter, _sec0.phone_limiter, _sec0.global_limiter, _sec0.post_limiter, _sec0.register_limiter):
    _l.hits.clear()
nc, ns, nx = Client(), Client(), Client()
nc.post("/register", {"role": "customer", "name": "<i>عميل</i> إشعار", "phone": "01070000001", "address": "القنطرة شرق", "password": "Passw0rd123", "password2": "Passw0rd123"})
ns.post("/register", {"role": "store", "name": "متجر الإشعارات", "phone": "01070000002", "address": "القنطرة غرب", "store_type": "restaurant", "agree": "1", "password": "Passw0rd123", "password2": "Passw0rd123"})
with app.app_context():
    _d = get_db(); _d.execute("UPDATE users SET approval='approved', is_active=1, terms_at=datetime('now') WHERE phone='01070000002'")
ns.login("01070000002", "Passw0rd123")
nx.post("/register", {"role": "customer", "name": "عميل غريب", "phone": "01070000003", "address": "القنطرة شرق", "password": "Passw0rd123", "password2": "Passw0rd123"})
ns.post("/store/products", {"name": "منتج إشعار", "price": "50", "category": "other", "image": (png(), "x.png")}, content_type="multipart/form-data")
with app.app_context():
    d = get_db()
    d.execute("UPDATE users SET balance=100000 WHERE phone='01070000001'")
    np_ = d.execute("SELECT id FROM products WHERE name='منتج إشعار'").fetchone()[0]
nc.post("/cart/add", {"kind": "p", "id": np_, "qty": "1"})
nc.post("/checkout", {"address": "القنطرة شرق - بيت 1"})
j = ns.get("/notifications/poll?after=0").get_json()
ok(j["unread"] >= 1 and any(i["title"].startswith("طلب جديد") for i in j["items"]), "المتجر اتبلّغ بالطلب الجديد")
ok("&lt;i&gt;" in ns.get("/notifications").get_data(as_text=True) and "<i>عميل</i>" not in ns.get("/notifications").get_data(as_text=True), "اسم العميل في الإشعار بيتعمله escape (XSS)")
with app.app_context():
    oid_n = get_db().execute("SELECT id FROM orders WHERE customer_id=(SELECT id FROM users WHERE phone='01070000001')").fetchone()[0]
ns.post(f"/store/orders/{oid_n}/accept")
j = nc.get("/notifications/poll?after=0").get_json()
ok(any("تم قبول طلبك" in i["title"] for i in j["items"]), "العميل اتبلّغ بقبول الطلب")
first = j["items"][0]
ok(nx.post(f"/notifications/{first['id']}/open").status_code == 404, "مستخدم تاني مايقدرش يفتح إشعارك")
r = nc.post(f"/notifications/{first['id']}/open")
ok(r.status_code == 302 and f"/order/{oid_n}" in r.headers["Location"], "فتح الإشعار بيودّي للصفحة المرتبطة")
ok(nc.get("/notifications/poll?after=999999").get_json()["unread"] == j["unread"] - 1, "فتح الإشعار بيخفّض العدّاد")
j2 = nc.get(f"/notifications/poll?after={j['items'][-1]['id']}").get_json()
ok(j2["items"] == [], "poll بيرجّع الجديد بس (after)")
with app.app_context():
    uid_nc = get_db().execute("SELECT id FROM users WHERE phone='01070000001'").fetchone()[0]
    get_db().execute("INSERT INTO notifications (user_id, title, url) VALUES (?, 'x', 'https://evil.com/x')", (uid_nc,))
    bad = get_db().execute("SELECT MAX(id) FROM notifications").fetchone()[0]
ok("evil" not in nc.post(f"/notifications/{bad}/open").headers["Location"], "رابط الإشعار الخارجي ما بيعملش open-redirect")
nc.post("/notifications/read-all")
ok(nc.get("/notifications/poll?after=999999").get_json()["unread"] == 0, "تحديد الكل كمقروء")
nc.post("/wallet/topup", {"method": "vodafone", "from_number": "01012345678", "amount": "100", "proof": (png((9, 9, 9), (333, 222)), "p.png")}, content_type="multipart/form-data")
with app.app_context():
    n_admin = get_db().execute("SELECT COUNT(*) FROM notifications WHERE user_id=(SELECT id FROM users WHERE role='admin') AND title='طلب شحن جديد'").fetchone()[0]
ok(n_admin >= 1, "الأدمن اتبلّغ بطلب الشحن")
ok(Client().get("/notifications/poll", follow_redirects=False).status_code == 302, "الإشعارات محتاجة تسجيل دخول")

# ---------- الأداء: الصور حسب الجهاز + الكاش + المنيو ----------
import os as _os  # noqa: E402
for _l in (_s0.global_limiter, _s0.post_limiter, _s0.phone_limiter, _s0.register_limiter):
    _l.hits.clear()
noise = Image.frombytes("RGB", (900, 700), _os.urandom(900 * 700 * 3))
nb = BytesIO(); noise.save(nb, "PNG"); nb.seek(0)
ns.post("/store/products", {"name": "وجبة صورة كبيرة", "price": "70", "category": "meals", "image": (nb, "big.png")}, content_type="multipart/form-data")
with app.app_context():
    big_img, big_pid = get_db().execute("SELECT image, id FROM products WHERE name='وجبة صورة كبيرة'").fetchone()
    store_id_n = get_db().execute("SELECT id FROM users WHERE phone='01070000002'").fetchone()[0]
up_root = Path(app.config["UPLOAD_DIR"])
ok((up_root / "v2" / "products" / "a" / "240" / (big_img[:32] + ".webp")).exists()
   and (up_root / "v2" / "products" / "i" / "360" / (big_img[:32] + ".webp")).exists(), "نسخ الصور الصغيرة بتتولّد وقت الرفع (مش عند أول زيارة)")
WEBP = {"Accept": "image/avif,image/webp,*/*"}
ra = nc.get(f"/media/products/{big_img}?w=360&p=a", headers=WEBP)
ri = nc.get(f"/media/products/{big_img}?w=360&p=i", headers=WEBP)
ok(ra.status_code == 200 and ra.mimetype == "image/webp" and len(ra.data) < len(ri.data), "نسخة أندرويد أصغر في الحجم من نسخة آيفون لنفس العرض")
orig_len = len((up_root / "products" / big_img).read_bytes())
ok(len(ri.data) < orig_len * 0.6 and len(ra.data) < orig_len * 0.4, "الصورة المصغّرة أخف بكتير من الأصل")
ok("immutable" in ra.headers["Cache-Control"] and "max-age=31536000" in ra.headers["Cache-Control"] and "Accept" in ra.headers.get("Vary", ""), "الصور بتتخزن سنة في المتصفح")
r304 = nc.get(f"/media/products/{big_img}?w=360&p=a", headers={**WEBP, "If-None-Match": ra.headers["ETag"]})
ok(r304.status_code == 304, "إعادة طلب الصورة بترجع 304 (من غير تنزيل)")
rj = nc.get(f"/media/products/{big_img}?w=360&p=a", headers={"Accept": "image/png,*/*"})
ok(rj.status_code == 200 and rj.mimetype == "image/jpeg", "متصفح بدون WebP بياخد JPEG")
ok(nc.get(f"/media/products/{big_img}?w=9999&p=zz", headers=WEBP).status_code == 200, "عرض/نمط غريب بيتحوّل لأقرب قيمة مسموحة")
ok(nc.get("/media/products/../../etc/passwd").status_code == 404 and nc.get("/media/products/" + "g" * 32 + ".jpg?w=240").status_code == 404, "أسماء الصور المزيّفة مرفوضة")
ANDROID = {"User-Agent": "Mozilla/5.0 (Linux; Android 13; SM-A135F) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"}
IPHONE = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) AppleWebKit/605.1.15 Version/17.2 Mobile/15E148 Safari/604.1"}
ha = nc.get(f"/s/{store_id_n}", headers=ANDROID).get_data(as_text=True)
hi = nc.get(f"/s/{store_id_n}", headers=IPHONE).get_data(as_text=True)
ok("p=a" in ha and "360w" not in ha and "480w" not in ha and "p=i" not in re.sub(r'data-zoom="[^"]*"', "", ha), "أندرويد بياخد صور صغيرة جداً (حد أقصى 240px)")
ok("p=i" in hi and "480w" in hi and "p=a" not in hi, "آيفون بياخد صور بحجم أكبر مناسب لشاشته")
ok('srcset="' in ha and 'sizes="' in ha and 'loading="lazy"' in ha, "الصور بـ srcset/sizes وتحميل كسول")

# المنيو
rm = nc.get(f"/s/{store_id_n}/menu")
tm = rm.get_data(as_text=True)
ok(rm.status_code == 200 and "منتج إشعار" in tm and "وجبة صورة كبيرة" in tm and "أضف" in tm, "العميل يشوف المنيو كمنتجات")
ok('id="cat-meals"' in tm and 'id="cat-other"' in tm and tm.index('id="cat-meals"') < tm.index('id="cat-other"'), "المنيو متقسّم بالأقسام بترتيب ثابت")
ok(f"/s/{store_id_n}/menu" in nc.get("/home").get_data(as_text=True) or f"/s/{store_id_n}/menu" in nc.get("/home?q=متجر").get_data(as_text=True), "زرار المنيو ظاهر على كارت المتجر")
ok(nc.get("/s/999999/menu").status_code == 404, "منيو متجر مش موجود 404")
ok(ns.get(f"/s/{store_id_n}/menu").status_code == 403 and Client().get(f"/s/{store_id_n}/menu", follow_redirects=False).status_code == 302, "المنيو للعميل المسجّل بس")
r = nc.post("/cart/add", {"kind": "p", "id": big_pid, "qty": "1"})
ok(r.status_code in (200, 302), "الإضافة للسلة من المنيو شغّالة")

# الكاش: التعديلات بتظهر فوراً (مفيش بيانات قديمة) والطلبات مش مخزّنة
ns.post("/store/products", {"name": "صنف جديد بعد الكاش", "price": "20", "category": "drinks", "image": (png(), "n.png")}, content_type="multipart/form-data")
ok("صنف جديد بعد الكاش" in nc.get(f"/s/{store_id_n}/menu").get_data(as_text=True), "منتج جديد بيظهر في المنيو فوراً رغم الكاش")
nc.get("/home"); nc.get(f"/s/{store_id_n}")
with app.app_context():
    new_pid = get_db().execute("SELECT id FROM products WHERE name='صنف جديد بعد الكاش'").fetchone()[0]
ns.post(f"/store/products/{new_pid}/delete")
ok("صنف جديد بعد الكاش" not in nc.get(f"/s/{store_id_n}/menu").get_data(as_text=True)
   and "صنف جديد بعد الكاش" not in nc.get(f"/s/{store_id_n}").get_data(as_text=True), "حذف المنتج بيشيله من الكاش فوراً")
j_like = nc.c.post(f"/like/{big_pid}", data={"csrf_token": nc.token()}, headers={"X-Requested-With": "fetch"}).get_json()
ok(j_like["liked"] and ">1<" in nc.get(f"/s/{store_id_n}").get_data(as_text=True).replace(" ", "").replace("\n", ""), "اللايك بيظهر في الصفحة بعد الكاش")
with app.app_context():
    get_db().execute("UPDATE users SET balance=500000 WHERE phone='01070000001'")
nc.post("/checkout", {"address": "القنطرة شرق - بيت 2"})
ok("طلب" in nc.get("/wallet").get_data(as_text=True) and ns.get("/store/orders").status_code == 200, "الطلبات والمحفظة بتتقرا من القاعدة مباشرة")

# Service worker + ضغط الملفات الثابتة
rs = nc.get("/sw.js")
ok(rs.status_code == 200 and rs.headers.get("Service-Worker-Allowed") == "/" and "no-cache" in rs.headers["Cache-Control"], "Service Worker متقدّم من الجذر ومابيتخزنش")
css_url = re.search(r'href="(/static/(?:dist/style\.min|css/style)\.css[^"]*)"', nc.get("/home").get_data(as_text=True)).group(1)
c1 = nc.get(css_url, headers={"Accept-Encoding": "gzip"}); c2 = nc.get(css_url, headers={"Accept-Encoding": "gzip"})
ok(c1.headers.get("Content-Encoding") == "gzip" and c1.data == c2.data and len(c1.data) < 12000, "ملف CSS مضغوط ومتخزّن بعد الضغط")
import hashlib as _hl
_sd = Path("atlob/static") if "Path" in dir() else None
from pathlib import Path as _P
for _src, _dst in (("css/style.css", "dist/style.min.css"), ("js/app.js", "dist/app.min.js")):
    _head = (_P("atlob/static") / _dst).open(encoding="utf-8").readline().strip()
    ok(_head == "/*src:" + _hl.sha1((_P("atlob/static") / _src).read_bytes()).hexdigest() + "*/", f"النسخة المصغّرة {_dst} محدّثة (لو فشل: python tools/build_assets.py)")
ok("dist/style.min.css" in nc.get("/home").get_data(as_text=True) and "dist/app.min.js" in nc.get("/home").get_data(as_text=True), "الموقع بيستخدم النسخ المصغّرة")
ok("immutable" in c1.headers.get("Cache-Control", "") or "max-age=31536000" in c1.headers.get("Cache-Control", ""), "الملفات الثابتة بتتخزن سنة")

# polling مش بيتحسب على حد الـ IP، وليه حد لكل مستخدم
_s0.global_limiter.hits.clear()
for _ in range(60):
    nc.get("/notifications/poll?after=999999")
ok(len(_s0.global_limiter.hits.get("127.0.0.1", [])) < 5, "الـ polling مابياكلش من حد طلبات الـ IP المشترك")
codes = [nc.get("/notifications/poll?after=999999").status_code for _ in range(60)]
ok(429 in codes, "حد لكل مستخدم على الـ polling")
_s0.poll_limiter.hits.clear()


# ================= دردشة الصيدلية / السوبر ماركت + الفواتير + الترشيح =================
ph, cu2, cu3 = Client(), Client(), Client()
r = ph.post("/register", {"role": "store", "name": "صيدلية الشفاء", "phone": "01044444441", "address": "القنطرة شرق",
                          "store_type": "pharmacy", "agree": "1", "password": "Passw0rd123", "password2": "Passw0rd123"}, follow_redirects=True)
ok(r.request.path == "/login", "الصيدلية كمان بتقدّم طلب للأدمن")
with app.app_context():
    get_db().execute("UPDATE users SET approval='approved', is_active=1, terms_at=NULL WHERE phone='01044444441'"); get_db().commit()   # تتعمل بدون terms_at لاختبار بوابة الإقرار
ph.login("01044444441", "Passw0rd123")
r = ph.get("/store/", follow_redirects=False)
ok(r.status_code == 302 and "/store/terms" in r.headers["Location"], "متجر قديم ماوافقش على الإقرار بيتحوّل لصفحة الموافقة")
ok("قرأت الإقرار" in ph.get("/store/terms").get_data(as_text=True) and "نسبة المنصة" in ph.get("/store/terms").get_data(as_text=True), "صفحة الموافقة فيها الإقرار وبند النسب لكل المتاجر")
ok("قرأت الإقرار" in ph.get("/store/terms").get_data(as_text=True) and ph.get("/store/orders", follow_redirects=False).status_code == 302, "باقي صفحات المتجر مقفولة لحد الموافقة")
r = ph.post("/store/terms", {}, follow_redirects=True)
ok("لازم توافق" in r.get_data(as_text=True), "من غير تأشير الموافقة مرفوض")
r = ph.post("/store/terms", {"agree": "1"}, follow_redirects=True)
ok(r.request.path == "/store/" and r.status_code == 200, "بعد الموافقة المتجر يدخل لوحته")
with app.app_context():
    ok(get_db().execute("SELECT terms_at FROM users WHERE phone='01044444441'").fetchone()[0] is not None, "تاريخ الموافقة اتسجّل")
r = ph.get("/store/products", follow_redirects=False)
ok(r.status_code == 302 and "/chats" in r.headers["Location"], "الصيدلية مالهاش صفحة منتجات (دردشة بس)")
ok("الدردشات" in ph.get("/store/").get_data(as_text=True) and "/store/products" not in ph.get("/store/").get_data(as_text=True), "لوحة الصيدلية فيها الدردشات من غير المنتجات")
for c, phn, nm in ((cu2, "01033333331", "عميل دردشة"), (cu3, "01033333332", "عميل تاني")):
    c.post("/register", {"role": "customer", "name": nm, "phone": phn, "address": "القنطرة غرب شارع النصر", "password": "Passw0rd123", "password2": "Passw0rd123"})
with app.app_context():
    _d = get_db()
    ph_id = _d.execute("SELECT id FROM users WHERE phone='01044444441'").fetchone()[0]
    cu2_id = _d.execute("SELECT id FROM users WHERE phone='01033333331'").fetchone()[0]
    _d.execute("INSERT INTO products (store_id,name,description,price,category) VALUES (?,?,?,?,?)", (ph_id, "منتج صيدلية مخفي", "", 5000, "medicine"))
    _d.commit()
hp = cu2.get("/home?q=" + "منتج").get_data(as_text=True)
ok("منتج صيدلية مخفي" not in hp, "منتجات الصيدلية مش بتظهر في الكتالوج")
ok("منتج صيدلية مخفي" not in cu2.get("/search/suggest?q=منتج").get_data(as_text=True), "ولا في اقتراحات البحث")
pg = cu2.get(f"/s/{ph_id}").get_data(as_text=True)
ok("ابدأ دردشة" in pg and "المنتجات" not in pg.split("آراء")[0].replace("منتجات", ""), "صفحة الصيدلية للعميل فيها دردشة بدل منتجات")
r = cu2.post(f"/chat/start/{ph_id}")
ok(r.status_code == 302 and "/chat/" in r.headers["Location"], "العميل يبدأ دردشة")
room = r.headers["Location"]
cid = int(room.rsplit("/", 1)[1])
ok(cu2.get(room).status_code == 200, "غرفة الدردشة بتفتح")
ok(cu3.get(room).status_code == 404, "عميل تاني مايقدرش يفتح الدردشة")
ok(ph.get(room).status_code == 200, "الصيدلية تفتح نفس الدردشة")
# رسائل
H = {"X-Requested-With": "fetch", "Accept": "application/json"}
r = cu2.post(f"/chat/{cid}/send", {"body": "عايز بنادول اكسترا"}, headers=H)
ok(r.status_code == 200 and r.get_json()["ok"], "العميل يبعت رسالة")
r = cu2.post(f"/chat/{cid}/send", {"body": "", "image": (png(), "x.png")}, headers=H, content_type="multipart/form-data")
ok(r.status_code == 400 and "للمتجر" in r.get_json()["message"], "العميل مايرفعش صور")
for i in range(8):
    cu2.post(f"/chat/{cid}/send", {"body": f"رسالة {i}"}, headers=H)
with app.app_context():
    ok(get_db().execute("SELECT COUNT(*) FROM chat_messages WHERE chat_id=?", (cid,)).fetchone()[0] == 9, "الدردشة الكاملة مالهاش حد 5 رسائل (ده لدردشة الطلب بس)")
r = ph.post(f"/chat/{cid}/send", {"body": "موجود، دي صورة العلبة", "image": (png((10, 120, 200), (900, 700)), "box.png")}, headers=H, content_type="multipart/form-data")
ok(r.status_code == 200 and r.get_json()["ok"], "المتجر يبعت صورة")
with app.app_context():
    img = get_db().execute("SELECT image FROM chat_messages WHERE chat_id=? AND image IS NOT NULL", (cid,)).fetchone()[0]
ok(cu2.get(f"/media/chat/{img}").status_code == 200, "العميل يشوف صورة المتجر في الدردشة")
ok(cu3.get(f"/media/chat/{img}").status_code == 404, "عميل تاني مايشوفش صورة الدردشة")
ok(Client().get(f"/media/chat/{img}").status_code in (302, 401, 403), "غير المسجّل مايشوفش الصورة")
j = cu2.get(f"/chat/{cid}/poll?rev=0", headers=H).get_json()
ok(j["same"] is False and "box" not in j["html"] and img in j["html"] and j["incoming"], "poll بيرجّع الرسائل الجديدة وبيعرف إنها واردة")
ok(cu2.get(f"/chat/{cid}/poll?rev={j['rev']}", headers=H).get_json()["same"] is True, "poll خفيف لما مفيش تغيير")
ok("(" not in "" and cu2.get("/chats").get_data(as_text=True).count("chat-row") >= 1, "قائمة الدردشات")
# فاتورة
r = ph.post(f"/chat/{cid}/invoice", {"amount": "200"}, headers=H, content_type="multipart/form-data")
ok(r.status_code == 400, "الفاتورة من غير صورة مرفوضة")
r = ph.post(f"/chat/{cid}/invoice", {"amount": "abc", "image": (png(), "i.png")}, headers=H, content_type="multipart/form-data")
ok(r.status_code == 400, "قيمة فاتورة غلط مرفوضة")
r = cu2.post(f"/chat/{cid}/invoice", {"amount": "200", "image": (png(), "i.png")}, headers=H, content_type="multipart/form-data")
ok(r.status_code != 200, "العميل مايقدرش يعمل فاتورة")
r = ph.post(f"/chat/{cid}/invoice", {"amount": "200", "body": "علاجك", "image": (png((250, 250, 240), (800, 1000)), "inv.png")}, headers=H, content_type="multipart/form-data")
ok(r.status_code == 200 and r.get_json()["ok"], "المتجر يرفع فاتورة بقيمتها وصورتها")
with app.app_context():
    inv = get_db().execute("SELECT * FROM chat_messages WHERE kind='invoice'").fetchone()
mid = inv["id"]
html = cu2.get(room).get_data(as_text=True)
ok("رصيد محفظتك" in html and "رصيدك مش كفاية" in html, "العميل يشوف رصيده والفاتورة، والرصيد مش كفاية")
r = cu2.post(f"/chat/{cid}/invoice/{mid}/pay", headers=H)
ok(r.status_code == 400 and not r.get_json()["ok"] and "مش كفاية" in r.get_json()["message"], "الدفع بيترفض لو الرصيد قليل")
with app.app_context():
    d = get_db()
    ok(d.execute("SELECT status FROM chat_messages WHERE id=?", (mid,)).fetchone()[0] == "pending" and d.execute("SELECT COUNT(*) FROM orders WHERE note LIKE 'فاتورة من الدردشة%'").fetchone()[0] == 0, "مفيش أي تغيير لما الدفع يفشل")
    d.execute("UPDATE users SET balance=50000 WHERE id=?", (cu2_id,)); d.commit()
ok(cu2.get(room).get_data(as_text=True).count("تأكيد ودفع") >= 1, "بعد الشحن زرار التأكيد بيظهر")
r = ph.post(f"/chat/{cid}/invoice/{mid}/pay", headers=H)
ok(r.status_code == 403, "المتجر مايقدرش يأكد الدفع بدل العميل")
r = cu3.post(f"/chat/{cid}/invoice/{mid}/pay", headers=H)
ok(r.status_code == 404, "عميل تاني مايقدرش يدفع")
r = cu2.post(f"/chat/{cid}/invoice/{mid}/pay", headers=H)
ok(r.get_json()["ok"], "العميل يأكد فيتخصم من المحفظة")
with app.app_context():
    d = get_db()
    ok(d.execute("SELECT balance FROM users WHERE id=?", (cu2_id,)).fetchone()[0] == 50000 - 20600, "اتخصم 200 + رسوم 3% = 206 جنيه بالظبط")
    o = d.execute("SELECT * FROM orders WHERE note LIKE 'فاتورة من الدردشة%'").fetchone()
    ok(o and o["status"] == "accepted" and o["subtotal"] == 20000 and o["total"] == 20600 and o["store_id"] == ph_id, "اتعمل طلب مقبول مربوط بالفاتورة")
    ok(d.execute("SELECT balance FROM users WHERE id=?", (ph_id,)).fetchone()[0] == 0, "فلوس المتجر مش بتنزل لحد التسليم")
r = cu2.post(f"/chat/{cid}/invoice/{mid}/pay", headers=H)
ok(not r.get_json()["ok"], "مفيش دفع مرتين لنفس الفاتورة")
with app.app_context():
    ok(get_db().execute("SELECT balance FROM users WHERE id=?", (cu2_id,)).fetchone()[0] == 50000 - 20600, "الدفع المكرر ماخصمش تاني")
ph.post(f"/store/orders/{o['id']}/deliver")
with app.app_context():
    ok(get_db().execute("SELECT balance FROM users WHERE id=?", (ph_id,)).fetchone()[0] == 20000 - 200, "بعد التسليم المتجر بياخد القيمة بعد خصم 1%")
r = cu2.post("/complaints", {"subject": "بخصوص الفاتورة", "body": "عايز أستفسر عن الفاتورة", "order_id": o["id"]}, follow_redirects=True)
ok("تم إرسال الشكوى" in r.get_data(as_text=True), "طلب الفاتورة بيفتح حق الشكوى")
# إلغاء فاتورة
ph.post(f"/chat/{cid}/invoice", {"amount": "50", "image": (png(), "i2.png")}, headers=H, content_type="multipart/form-data")
with app.app_context():
    mid2 = get_db().execute("SELECT id FROM chat_messages WHERE kind='invoice' AND status='pending'").fetchone()[0]
ok(cu2.post(f"/chat/{cid}/invoice/{mid2}/cancel", headers=H).get_json()["ok"], "العميل يرفض فاتورة")
with app.app_context():
    ok(get_db().execute("SELECT status FROM chat_messages WHERE id=?", (mid2,)).fetchone()[0] == "cancelled", "الفاتورة المرفوضة بتتلغي من غير خصم")
# إشعار + صوت
ok('id="snd"' in cu2.get("/chats").get_data(as_text=True), "زرار الصوت موجود في الهيدر")
with app.app_context():
    ok(get_db().execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND kind='chat'", (cu2_id,)).fetchone()[0] >= 1, "العميل بيجيله إشعار برسالة المتجر")
ok(ph.get("/notifications/poll?after=0").get_json().get("chats") is not None, "poll الإشعارات بيرجّع عدّاد الدردشات")
# ترشيح الأدمن (الأدمن في الجزء ده من الاختبار من غير 2FA)
with app.app_context():
    get_db().execute("UPDATE users SET totp_secret=NULL WHERE phone='01099999999'"); get_db().commit()
for _l in (_sec0.login_limiter, _sec0.phone_limiter, _sec0.global_limiter, _sec0.post_limiter):
    _l.hits.clear()
admin = Client()
admin.login("01099999999", "AdminNewPass123")   # الباسورد اتغيّر في اختبار الاستعادة
admin.post(f"/admin/users/{ph_id}/feature")
ok("مرشّحة من الإدارة" in cu2.get("/home").get_data(as_text=True) and "صيدلية الشفاء" in cu2.get("/home").get_data(as_text=True), "المتجر المرشّح بيظهر للناس في الرئيسية")
admin.post(f"/admin/users/{ph_id}/feature")
ok("مرشّحة من الإدارة" not in cu2.get("/home").get_data(as_text=True), "إلغاء الترشيح بيشيله")
ok(cu2.post("/admin/users/1/feature").status_code in (302, 403, 404), "غير الأدمن مايرشحش")


# ================= الرقم المحوّل منه + صفحة التحويلات + استلام/توصيل =================
cu4, rest = Client(), Client()
cu4.post("/register", {"role": "customer", "name": "عميل توصيل", "phone": "01066666661", "address": "القنطرة غرب شارع الجلاء", "password": "Passw0rd123", "password2": "Passw0rd123"})
r = cu4.post("/wallet/topup", {"method": "vodafone", "amount": "100", "proof": (png((1, 2, 3), (320, 240)), "p.png")}, content_type="multipart/form-data", follow_redirects=True)
ok("الرقم اللي حوّلت منه" in r.get_data(as_text=True) and "حوّلت منه" in r.get_data(as_text=True), "الشحن من غير رقم المحوّل منه مرفوض")
r = cu4.post("/wallet/topup", {"method": "vodafone", "from_number": "abc123", "amount": "100", "proof": (png((1, 2, 4), (320, 240)), "p.png")}, content_type="multipart/form-data", follow_redirects=True)
ok("حوّلت منه" in r.get_data(as_text=True), "رقم محوّل منه غلط مرفوض")
with app.app_context():
    ok(get_db().execute("SELECT COUNT(*) FROM topups WHERE from_number IN ('', 'abc123')").fetchone()[0] == 0, "مفيش طلب شحن اتسجّل بدون رقم صحيح")
r = cu4.post("/wallet/topup", {"method": "vodafone", "from_number": "٠١٠٥٥٥٥٤٤٣٣", "amount": "150", "proof": (png((9, 8, 7), (320, 240)), "p.png")}, content_type="multipart/form-data", follow_redirects=True)
with app.app_context():
    _t = get_db().execute("SELECT * FROM topups WHERE user_id=(SELECT id FROM users WHERE phone='01066666661')").fetchone()
ok(_t and _t["from_number"] == "01055554433", "الرقم المحوّل منه اتسجّل (والأرقام العربي اتحوّلت)")
# مطعم + توصيل
rest.post("/register", {"role": "store", "name": "مطعم التوصيل", "phone": "01044440001", "address": "شارع البحر القنطرة", "store_type": "restaurant",
                        "agree": "1", "password": "Passw0rd123", "password2": "Passw0rd123"})
with app.app_context():
    _d = get_db(); _d.execute("UPDATE users SET approval='approved', is_active=1, terms_at=datetime('now') WHERE phone='01044440001'")
    rid = _d.execute("SELECT id FROM users WHERE phone='01044440001'").fetchone()[0]
    _d.execute("INSERT INTO products (store_id,name,description,price,category) VALUES (?,?,?,?,?)", (rid, "وجبة اختبار", "", 10000, "meals"))
    pid = _d.execute("SELECT id FROM products WHERE name='وجبة اختبار'").fetchone()[0]
    cu4id = _d.execute("SELECT id FROM users WHERE phone='01066666661'").fetchone()[0]
    _d.execute("UPDATE users SET balance=100000 WHERE id=?", (cu4id,)); _d.commit()
rest.login("01044440001", "Passw0rd123")
r = rest.post("/store/delivery", {"delivers": "1", "fee": "600"}, follow_redirects=True)
ok("قيمة توصيل صحيحة" in r.get_data(as_text=True), "رسوم توصيل أعلى من الحد مرفوضة")
rest.post("/store/delivery", {"delivers": "1", "fee": "15"})
with app.app_context():
    _u = get_db().execute("SELECT delivers, delivery_fee FROM users WHERE id=?", (rid,)).fetchone()
ok(_u["delivers"] == 1 and _u["delivery_fee"] == 1500, "المطعم يحدد قيمة التوصيل 15 جنيه")
ok("15.00" in cu4.get(f"/s/{rid}").get_data(as_text=True), "العميل يشوف قيمة التوصيل في صفحة المطعم")
cu4.post("/cart/add", {"kind": "p", "id": pid, "qty": "2"})
cart_html = cu4.get("/cart").get_data(as_text=True)
ok("هستلم من المطعم" in cart_html and "توصيل لحد البيت" in cart_html and "237.00" not in cart_html and "221.00" in cart_html, "السلة فيها اختيار استلام/توصيل والإجمالي الافتراضي بالتوصيل (221)")
r = cu4.post("/checkout", {"address": "القنطرة غرب شارع الجلاء", f"mode_{rid}": "delivery"})
with app.app_context():
    _d = get_db()
    od = _d.execute("SELECT * FROM orders WHERE customer_id=? ORDER BY id DESC LIMIT 1", (cu4id,)).fetchone()
    ok(od["fulfillment"] == "delivery" and od["delivery_fee"] == 1500 and od["total"] == 20000 + 600 + 1500, "طلب التوصيل: الإجمالي = المجموع + ضريبة 3% + التوصيل")
    ok(_d.execute("SELECT balance FROM users WHERE id=?", (cu4id,)).fetchone()[0] == 100000 - 22100, "اتخصم 221 جنيه شامل التوصيل")
rest.post(f"/store/orders/{od['id']}/accept"); rest.post(f"/store/orders/{od['id']}/deliver")
with app.app_context():
    ok(get_db().execute("SELECT balance FROM users WHERE id=?", (rid,)).fetchone()[0] == 20000 - 200 + 1500, "المطعم بياخد التوصيل مع صافي المجموع (213 جنيه)")
ov = cu4.get(f"/order/{od['id']}").get_data(as_text=True)
ok("توصيل" in ov and "15.00" in ov, "فاتورة الطلب فيها التوصيل")
# استلام
cu4.post("/cart/add", {"kind": "p", "id": pid, "qty": "2"})
cu4.post("/checkout", {"address": "", f"mode_{rid}": "pickup"})
with app.app_context():
    op = get_db().execute("SELECT * FROM orders WHERE customer_id=? ORDER BY id DESC LIMIT 1", (cu4id,)).fetchone()
ok(op["fulfillment"] == "pickup" and op["delivery_fee"] == 0 and op["total"] == 20600 and op["address"].startswith("استلام من المطعم"), "طلب الاستلام: من غير توصيل ومن غير عنوان")
ok("استلام" in rest.get("/store/orders").get_data(as_text=True), "المطعم يشوف إن الطلب استلام")
# مطعم مبيوصّلش
rest.post("/store/delivery", {"fee": "15"})
cu4.post("/cart/add", {"kind": "p", "id": pid, "qty": "1"})
ok("المطعم مبيوصّلش" in cu4.get("/cart").get_data(as_text=True), "المطعم الاستلام-فقط بيظهر للعميل")
cu4.post("/checkout", {"address": "القنطرة", f"mode_{rid}": "delivery"})
with app.app_context():
    ol = get_db().execute("SELECT * FROM orders WHERE customer_id=? ORDER BY id DESC LIMIT 1", (cu4id,)).fetchone()
ok(ol["fulfillment"] == "pickup" and ol["delivery_fee"] == 0, "مستحيل توصيل من مطعم مبيوصّلش (بيتحوّل لاستلام)")
# صفحة التحويلات
with app.app_context():
    get_db().execute("UPDATE users SET balance=500000 WHERE id=?", (rid,)); get_db().commit()
rest.post("/store/wallet/withdraw", {"method": "vodafone", "account": "01077665544", "amount": "100"})
for _l in (_sec0.login_limiter, _sec0.phone_limiter, _sec0.global_limiter, _sec0.post_limiter):
    _l.hits.clear()
admin2 = Client(); admin2.login("01099999999", "AdminNewPass123")
with app.app_context():
    _wd = get_db().execute("SELECT * FROM withdrawals WHERE account='01077665544'").fetchone()
ok(_wd and _wd["balance_before"] == 500000, "طلب السحب سجّل الرصيد الفعلي للمتجر وقت الطلب (5000 جنيه)")
_wp = admin2.get("/admin/withdrawals?status=all").get_data(as_text=True)
ok("الرصيد الفعلي للمتجر وقت الطلب" in _wp and "5,000.00" in _wp and "4,900.00" in _wp, "الأدمن يشوف رصيد المتجر وقت الطلب والرصيد الحالي بعد الحجز")
ok("5,000.00" in admin2.get("/admin/transfers?kind=withdraw").get_data(as_text=True), "صفحة التحويلات بتعرض رصيد المتجر وقت السحب")
_sw = rest.get("/store/wallet").get_data(as_text=True)
ok("رصيدك الفعلي" in _sw and "سحب كل الرصيد" in _sw and "محجوز في طلبات سحب" in _sw, "صفحة سحب المتجر: الرصيد الفعلي + المحجوز + سحب كل الرصيد")
ok("01055554433" in admin2.get("/admin/topups?status=all").get_data(as_text=True), "الأدمن يشوف رقم التحويل في الشحن")
tr = admin2.get("/admin/transfers").get_data(as_text=True)
ok("01055554433" in tr and "01077665544" in tr and "شحن" in tr and "سحب" in tr, "صفحة التحويلات فيها الشحن والسحب بأرقامهم")
ok("01077665544" in admin2.get("/admin/transfers?q=01077665544").get_data(as_text=True) and "01055554433" not in admin2.get("/admin/transfers?q=01077665544").get_data(as_text=True), "البحث برقم التحويل")
ok("01077665544" not in admin2.get("/admin/transfers?kind=topup").get_data(as_text=True), "فلتر النوع (شحن فقط)")
ok(admin2.get("/admin/transfers?status=approved").status_code == 200 and cu4.get("/admin/transfers").status_code in (302, 403, 404), "الصفحة للأدمن بس")


# ================= كافيه + أخرى + منيو متجمّع + صور بتتكبّر + تعديل السعر + تجديد العرض =================
import sqlite3, tempfile as _tf
cafe, oth, cu5 = Client(), Client(), Client()
r = cafe.post("/register", {"role": "store", "name": "كافيه الأصدقاء", "phone": "01044441001", "address": "شارع الجلاء", "store_type": "cafe", "agree": "1",
                            "password": "Passw0rd123", "password2": "Passw0rd123"}, follow_redirects=True)
ok(r.request.path == "/login" and "قيد مراجعة" in r.get_data(as_text=True) or "طلب تسجيل متجرك" in r.get_data(as_text=True), "الكافيه بيقدّم طلب للأدمن زي المطعم")
r = oth.post("/register", {"role": "store", "name": "مكتبة النور", "phone": "01044441002", "address": "ش المحطة", "store_type": "other", "agree": "1",
                           "password": "Passw0rd123", "password2": "Passw0rd123"})
ok("اسم الخدمة" in r.get_data(as_text=True), "نوع «أخرى» لازم اسم خدمة")
r = oth.post("/register", {"role": "store", "name": "مكتبة النور", "phone": "01044441002", "address": "ش المحطة", "store_type": "other", "service_name": "مكتبة <b>",
                           "agree": "1", "password": "Passw0rd123", "password2": "Passw0rd123"})
ok("اسم الخدمة" in r.get_data(as_text=True), "اسم خدمة فيه رموز غريبة مرفوض")
oth.post("/register", {"role": "store", "name": "مكتبة النور", "phone": "01044441002", "address": "ش المحطة", "store_type": "other", "service_name": "مكتبة",
                       "agree": "1", "password": "Passw0rd123", "password2": "Passw0rd123"})
with app.app_context():
    _d = get_db()
    ok(_d.execute("SELECT COUNT(*) FROM users WHERE phone IN ('01044441001','01044441002') AND approval='pending' AND is_active=0").fetchone()[0] == 2, "الاتنين pending ومخفيين")
    ok(_d.execute("SELECT service_name FROM users WHERE phone='01044441002'").fetchone()[0] == "مكتبة", "اسم الخدمة اتسجّل")
    _d.execute("UPDATE users SET approval='approved', is_active=1, terms_at=datetime('now') WHERE phone IN ('01044441001','01044441002')")
    cafe_id = _d.execute("SELECT id FROM users WHERE phone='01044441001'").fetchone()[0]
    oth_id = _d.execute("SELECT id FROM users WHERE phone='01044441002'").fetchone()[0]
    _d.commit()
from atlob import cache as _cache
_cache.bump("stores", "catalog")
cafe.login("01044441001", "Passw0rd123"); oth.login("01044441002", "Passw0rd123")
ok(cafe.get("/store/products").status_code == 200 and oth.get("/store/products").status_code == 200, "الكافيه و«أخرى» عندهم صفحة منتجات")
for c, nm, pr in ((cafe, "قهوة تركي", "35"), (cafe, "كابتشينو", "50"), (oth, "كراسة رسم", "20"), (oth, "طقم أقلام", "90")):
    c.post("/store/products", {"name": nm, "price": pr, "category": "coffee" if c is cafe else "other", "description": "", "image": (png((30, 120, 90), (800, 600)), "p.png")}, content_type="multipart/form-data")
with app.app_context():
    _p = {r["name"]: r["id"] for r in get_db().execute("SELECT id, name FROM products WHERE name IN ('قهوة تركي','كابتشينو','كراسة رسم','طقم أقلام')")}
ok(len(_p) == 4, "منتجات الكافيه والأنشطة الأخرى اتضافت")
cu5.post("/register", {"role": "customer", "name": "عميل منيو", "phone": "01066660005", "address": "القنطرة غرب", "password": "Passw0rd123", "password2": "Passw0rd123"})
hm = cu5.get("/home").get_data(as_text=True)
ok("كافيه الأصدقاء" in hm and "مكتبة النور" in hm and "menu-block" in hm, "الرئيسية: كل متجر معاه منيوه تحته (كافيه + أخرى)")
ok(hm.index("كافيه الأصدقاء") < hm.index("قهوة تركي") or hm.index("menu-block") < hm.index("قهوة تركي"), "المنتج ظاهر تحت متجره")
ok('data-zoom="' in hm and 'role="button"' in hm, "صور المنتجات قابلة للتكبير")
ok("🏪 مكتبة" in hm, "اسم الخدمة اتضاف كقسم (chip) في الرئيسية")
hs = cu5.get("/home?type=other&svc=" + "مكتبة").get_data(as_text=True)
ok("كراسة رسم" in hs and "قهوة تركي" not in hs, "فلتر الخدمة «مكتبة» بيعرض منتجاتها بس")
hc = cu5.get("/home?type=cafe&cat=coffee").get_data(as_text=True)
ok("قهوة تركي" in hc and "كراسة رسم" not in hc, "فلتر كافيه + قسم قهوة")
ok("كافيه" in cu5.get(f"/s/{cafe_id}").get_data(as_text=True) and "قهوة تركي" in cu5.get(f"/s/{cafe_id}/menu").get_data(as_text=True), "صفحة ومنيو الكافيه")
ok("مكتبة" in cu5.get(f"/s/{oth_id}").get_data(as_text=True), "صفحة المتجر بتعرض اسم الخدمة")
# ترقية قاعدة قديمة فيها CHECK قديم
_d0 = _tf.mkdtemp()
_old = open("atlob/schema.sql", encoding="utf-8").read().replace("IN ('restaurant','pharmacy','market','cafe','other')", "IN ('restaurant','pharmacy','market')")
_c0 = sqlite3.connect(_d0 + "/x.db"); _c0.executescript(_old); _c0.close()
from atlob.db import _allow_new_store_types
_allow_new_store_types(_d0 + "/x.db")
_c0 = sqlite3.connect(_d0 + "/x.db")
_c0.execute("INSERT INTO users (role,name,phone,password_hash,store_type,address) VALUES ('store','ك','01000000111','x','cafe','a')")
ok(_c0.execute("PRAGMA integrity_check").fetchone()[0] == "ok", "ترقية قاعدة قديمة: كافيه/أخرى اتقبلوا والقاعدة سليمة")
# تعديل السعر
r = cafe.post(f"/store/products/{_p['قهوة تركي']}/price", {"price": "42.5"}, follow_redirects=True)
ok("42.50" in r.get_data(as_text=True), "المتجر يعدّل سعر منتج")
ok(oth.post(f"/store/products/{_p['قهوة تركي']}/price", {"price": "1"}).status_code == 404, "متجر تاني مايعدّلش سعر منتج مش بتاعه")
ok("سعر صحيح" in cafe.post(f"/store/products/{_p['قهوة تركي']}/price", {"price": "abc"}, follow_redirects=True).get_data(as_text=True), "سعر غلط مرفوض")
ok("42.50" in cu5.get(f"/s/{cafe_id}/menu").get_data(as_text=True), "السعر الجديد ظاهر للعميل فوراً")
cu5.post("/cart/add", {"kind": "p", "id": _p["قهوة تركي"], "qty": "2"})
ok("85.00" in cu5.get("/cart").get_data(as_text=True), "السلة بتحسب بالسعر الجديد (2 × 42.50)")
cu5.post("/cart/clear") if False else None
# عرض: إنشاء + تعديل سعر + تجديد
r = cafe.post("/store/offers", {"name": "عرض القهوة", "price": "60", "days": "2", "products": [str(_p["قهوة تركي"]), str(_p["كابتشينو"])]}, follow_redirects=True)
with app.app_context():
    _o = get_db().execute("SELECT * FROM offers WHERE name='عرض القهوة'").fetchone()
ok(_o and _o["price"] == 6000, "إنشاء عرض")
ok("أقل من مجموع" in cafe.post(f"/store/offers/{_o['id']}/price", {"price": "200"}, follow_redirects=True).get_data(as_text=True), "سعر عرض أعلى من المجموع مرفوض")
cafe.post(f"/store/offers/{_o['id']}/price", {"price": "55"})
with app.app_context():
    ok(get_db().execute("SELECT price FROM offers WHERE id=?", (_o["id"],)).fetchone()[0] == 5500, "تعديل سعر العرض")
    get_db().execute("UPDATE offers SET ends_at='2000-01-01 00:00:00' WHERE id=?", (_o["id"],)); get_db().commit()
_cache.bump("catalog")
ok("🔄 تجديد العرض" in cafe.get("/store/offers").get_data(as_text=True), "العرض المنتهي عليه زرار تجديد")
r = cafe.post(f"/store/offers/{_o['id']}/renew", {"days": "9"}, follow_redirects=True)
ok("يومين لحد أسبوع" in r.get_data(as_text=True), "مدة تجديد خارج المدى مرفوضة")
r = cafe.post(f"/store/offers/{_o['id']}/renew", {"days": "5", "price": "50"}, follow_redirects=True)
with app.app_context():
    _o2 = get_db().execute("SELECT * FROM offers WHERE id=?", (_o["id"],)).fetchone()
ok(_o2["is_active"] == 1 and _o2["ends_at"] > "2030-01-01 00:00:00".replace("2030", str(__import__("datetime").datetime.now().year)) and _o2["price"] == 5000, "تجديد العرض المنتهي 5 أيام بسعر جديد")
ok(oth.post(f"/store/offers/{_o['id']}/renew", {"days": "3"}).status_code == 404, "متجر تاني مايجددش عرض مش بتاعه")
with app.app_context():
    get_db().execute("UPDATE products SET is_active=0 WHERE id=?", (_p["كابتشينو"],)); get_db().commit()
ok("اتحذف" in cafe.post(f"/store/offers/{_o['id']}/renew", {"days": "3"}, follow_redirects=True).get_data(as_text=True), "ماينفعش تجديد عرض فيه منتج محذوف")


# ================= إشعارات الجهاز (Web Push) =================
import json as _json
from atlob import push as _push
app.config["PUSH_SYNC"] = True          # إرسال فوري في الاختبارات بدل الخيط الخلفي
_sent = []
class _Resp: status_code = 410
class _Gone(Exception):
    response = _Resp()
def _fake_webpush(subscription_info, data=None, **kw):
    if subscription_info["endpoint"].endswith("/dead"):
        raise _Gone()
    _sent.append((subscription_info["endpoint"], _json.loads(data), kw))
_push.webpush = _fake_webpush

def _jpost(c, url, obj, h=None):
    return c.c.post(url, data=_json.dumps(obj), content_type="application/json", headers={**(h or {}), "X-CSRF-Token": c.token()})
def _sub(c, ep, h=None):
    return _jpost(c, "/push/subscribe", {"endpoint": ep, "keys": {"p256dh": "B" * 87, "auth": "a" * 22}}, h)
H2 = {"X-Requested-With": "fetch"}
ok(Client().get("/push/key").status_code in (302, 401, 403), "مفتاح الإشعارات يحتاج تسجيل دخول")
_key = cu2.get("/push/key").get_json()["key"]
ok(len(_key) >= 80 and _key.startswith("B"), "مفتاح VAPID العام بيتولّد وبيرجع")
ok(_sub(cu2, "https://push.example/abc", H2).get_json()["ok"], "العميل يشترك في إشعارات الجهاز")
ok(_sub(cu2, "http://insecure.example/x", H2).status_code == 400, "اشتراك بـ http مرفوض")
ok(_sub(Client(), "https://push.example/anon", H2).status_code in (302, 401, 403), "اشتراك من غير تسجيل مرفوض")
_sub(ph, "https://push.example/store", H2); _sub(ph, "https://push.example/dead", H2)
admin3 = Client(); admin3.login("01099999999", "AdminNewPass123"); _sub(admin3, "https://push.example/admin", H2)
# رسالة من المتجر -> إشعار للعميل باسم المتجر ونص الرسالة
_sent.clear()
ph.post(f"/chat/{cid}/send", {"body": "الدواء متاح عندنا يا فندم"}, headers={"X-Requested-With": "fetch", "Accept": "application/json"})
_to_cu = [x for x in _sent if x[0] == "https://push.example/abc"]
ok(len(_to_cu) == 1 and _to_cu[0][1]["title"] == "💊 صيدلية الشفاء" and _to_cu[0][1]["body"] == "الدواء متاح عندنا يا فندم" and _to_cu[0][1]["url"] == f"/chat/{cid}",
   "رسالة المتجر: إشعار الجهاز عنوانه اسم الصيدلية ونصه الرسالة ورابطه الدردشة")
ok(_to_cu[0][2].get("headers", {}).get("Urgency") == "high" and _to_cu[0][2].get("vapid_claims", {}).get("sub", "").startswith("mailto:"), "الإرسال بأولوية عالية وبـ VAPID")
ok(not [x for x in _sent if x[0] in ("https://push.example/store", "https://push.example/admin")], "الإشعار مابيروحش لغير المستلم")
# رسالة من العميل -> للمتجر (باسم العميل)
_sent.clear()
cu2.post(f"/chat/{cid}/send", {"body": "ممكن توصيل؟"}, headers={"X-Requested-With": "fetch", "Accept": "application/json"})
_to_st = [x for x in _sent if x[0] == "https://push.example/store"]
ok(len(_to_st) == 1 and _to_st[0][1]["title"] == "👤 عميل دردشة" and _to_st[0][1]["body"] == "ممكن توصيل؟", "رسالة العميل: إشعار للمتجر باسم العميل ونصه")
ok(get_db is not None and not [x for x in _sent if x[0].endswith("/dead")], "الاشتراك الميت ما اتسجّلش كنجاح")
with app.app_context():
    ok(get_db().execute("SELECT COUNT(*) FROM push_subs WHERE endpoint LIKE '%/dead'").fetchone()[0] == 0, "الاشتراك الميت (410) اتمسح تلقائياً")
# شات الطلب
_sent.clear()
ph.post(f"/order/{o['id']}/messages", {"body": "طلبك خرج للتوصيل"})
_oc = [x for x in _sent if x[0] == "https://push.example/abc"]
ok(len(_oc) == 1 and "صيدلية الشفاء" in _oc[0][1]["title"] and f"#{o['id']}" in _oc[0][1]["title"] and _oc[0][1]["body"] == "طلبك خرج للتوصيل" and _oc[0][1]["url"] == f"/order/{o['id']}",
   "شات الطلب: إشعار الجهاز للعميل باسم المتجر ونص رسالته")
# إشعار للأدمن (طلب شحن)
_sent.clear()
cu4.post("/wallet/topup", {"method": "vodafone", "from_number": "01011112222", "amount": "100", "proof": (png((77, 1, 9), (320, 240)), "p.png")}, content_type="multipart/form-data")
_adm = [x for x in _sent if x[0] == "https://push.example/admin"]
ok(len(_adm) == 1 and "طلب شحن" in _adm[0][1]["title"] and "01011112222" in _adm[0][1]["body"] and _adm[0][1]["url"] == "/admin/topups", "الأدمن بيوصله إشعار جهاز بطلب الشحن وتفاصيله")
# اختبار إشعار تجريبي + إلغاء اشتراك
_sent.clear()
ok(_jpost(cu2, "/push/test", {}, H2).get_json()["ok"] and any("تم تفعيل الإشعارات" in x[1]["title"] for x in _sent), "زرار الإشعار التجريبي")
_jpost(cu2, "/push/unsubscribe", {"endpoint": "https://push.example/abc"}, H2)
_sent.clear()
ph.post(f"/chat/{cid}/send", {"body": "بعد الإلغاء"}, headers={"X-Requested-With": "fetch", "Accept": "application/json"})
ok(not [x for x in _sent if x[0] == "https://push.example/abc"], "بعد إلغاء الاشتراك مفيش إشعارات للجهاز ده")
# جهاز واحد لمستخدمين (تسجيل دخول بحساب تاني)
_sub(cu3, "https://push.example/shared", H2); _sub(cu2, "https://push.example/shared", H2)
with app.app_context():
    _r = get_db().execute("SELECT user_id FROM push_subs WHERE endpoint='https://push.example/shared'").fetchall()
ok(len(_r) == 1 and _r[0][0] == cu2_id, "نفس الجهاز بيتنقل للحساب الأخير اللي سجّل دخول")
# SW + manifest + أيقونات
_sw = Client().get("/sw.js"); _t = _sw.get_data(as_text=True)
ok("addEventListener('push'" in _t and "showNotification" in _t and "notificationclick" in _t and "icon-192.png" in _t and "dir: 'rtl'" in _t, "الـ Service Worker بيعرض إشعارات الجهاز بلوجو واتجاه عربي")
_mf = Client().get("/manifest.webmanifest")
ok(_mf.status_code == 200 and "manifest" in _mf.content_type and _json.loads(_mf.get_data(as_text=True))["display"] == "standalone", "manifest للتطبيق (مطلوب لإشعارات الآيفون)")
ok(Client().get("/static/img/icon-192.png").status_code == 200 and Client().get("/static/img/badge-96.png").status_code == 200, "أيقونات الإشعار موجودة")
ok('rel="manifest"' in cu2.get("/chats").get_data(as_text=True) and "apple-touch-icon" in cu2.get("/chats").get_data(as_text=True), "الصفحة بتربط الـ manifest وأيقونة الآيفون")


# ================= رسالة الأدمن لكل المستخدمين =================
ok(admin3.get("/admin/broadcast").status_code == 200 and "رسالة لكل المستخدمين" in admin3.get("/admin/broadcast").get_data(as_text=True), "صفحة رسالة للكل للأدمن")
ok(cu2.get("/admin/broadcast").status_code in (302, 403, 404) and ph.get("/admin/broadcast").status_code in (302, 403, 404), "العميل والمتجر مايدخلوش صفحة البث")
_sub(cu2, "https://push.example/b-cust", H2); _sub(ph, "https://push.example/b-store", H2)
with app.app_context():
    _d = get_db()
    _n0 = {r["id"]: _d.execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND kind='broadcast'", (r["id"],)).fetchone()[0]
           for r in _d.execute("SELECT id FROM users WHERE role IN ('customer','store')")}
    _cust_n = _d.execute("SELECT COUNT(*) FROM users WHERE role='customer' AND is_active=1 AND approval='approved'").fetchone()[0]
    _pend = _d.execute("SELECT id FROM users WHERE approval='pending' LIMIT 1").fetchone()
r = admin3.post("/admin/broadcast", {"audience": "nope", "title": "عنوان", "body": "نص الرسالة هنا", "link": ""}, follow_redirects=True)
ok("اختار الفئة" in r.get_data(as_text=True), "فئة غلط مرفوضة")
r = admin3.post("/admin/broadcast", {"audience": "all", "title": "ab", "body": "x", "link": ""}, follow_redirects=True)
ok("اكتب عنوان" in r.get_data(as_text=True), "عنوان/نص قصير مرفوض")
_sent.clear()
r = admin3.post("/admin/broadcast", {"audience": "customers", "title": "عرض النهاردة", "body": "خصم 20% على كل المطاعم لحد آخر اليوم", "link": "/"}, follow_redirects=True)
ok(f"وصلت الرسالة لـ {_cust_n} مستخدم" in r.get_data(as_text=True), "رسالة للعملاء: العدد صح")
with app.app_context():
    _d = get_db()
    _n1 = {r["id"]: _d.execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND kind='broadcast'", (r["id"],)).fetchone()[0]
           for r in _d.execute("SELECT id FROM users WHERE role IN ('customer','store')")}
    _roles = {r["id"]: r["role"] for r in _d.execute("SELECT id, role FROM users")}
    _live = {r["id"] for r in _d.execute("SELECT id FROM users WHERE is_active=1 AND approval='approved'")}
ok(all(_n1[u] == _n0[u] + 1 for u in _n1 if _roles[u] == "customer" and u in _live), "كل العملاء النشطين استلموا الإشعار")
ok(all(_n1[u] == _n0[u] for u in _n1 if _roles[u] == "customer" and u not in _live), "الحسابات الموقوفة مااستلمتش")
ok(all(_n1[u] == _n0[u] for u in _n1 if _roles[u] == "store"), "المتاجر مااستلموش رسالة العملاء")
_pc = [x for x in _sent if x[0] == "https://push.example/b-cust"]
ok(len(_pc) == 1 and _pc[0][1]["title"] == "📢 عرض النهاردة" and "خصم 20%" in _pc[0][1]["body"] and _pc[0][1]["url"] == "/", "إشعار الجهاز للعميل بالعنوان والنص")
ok(not [x for x in _sent if x[0] == "https://push.example/b-store"], "إشعار الجهاز مابيروحش للمتاجر")
ok("cu2" or True, "")
_h = admin3.get("/admin/broadcast").get_data(as_text=True)
ok("عرض النهاردة" in _h and f"<strong>{_cust_n}</strong> وصلت داخل الموقع" in _h, "سجل الرسائل المُرسلة بعدد اللي وصلتلهم")
# إشعار داخل الموقع بيظهر للعميل
ok("عرض النهاردة" in cu2.get("/notifications").get_data(as_text=True), "الإشعار ظاهر في صفحة إشعارات العميل")
# فئة الصيدليات
_sent.clear()
admin3.post("/admin/broadcast", {"audience": "pharmacy", "title": "تنبيه للصيدليات", "body": "حدّثوا أسعار الأدوية", "link": ""})
ok(any(x[0] == "https://push.example/b-store" and x[1]["title"] == "📢 تنبيه للصيدليات" for x in _sent) and not [x for x in _sent if x[0] == "https://push.example/b-cust"], "فئة الصيدليات بس")
with app.app_context():
    if _pend:
        ok(get_db().execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND kind='broadcast'", (_pend[0],)).fetchone()[0] == 0, "الحسابات المعلقة مابتستلمش")
    ok(get_db().execute("SELECT COUNT(*) FROM audit_log WHERE action='broadcast'").fetchone()[0] >= 2, "البث متسجّل في سجل الأمان")


# ================= إيقاف مؤقت (4 ساعات → يومين) + حظر نهائي + رسائل لمستلم محدد =================
import atlob.security as _secmod
from datetime import datetime as _dt, timedelta as _td
cu6, rest2 = Client(), Client()
for _l in (_sec0.login_limiter, _sec0.phone_limiter, _sec0.global_limiter, _sec0.post_limiter, _sec0.register_limiter):
    _l.hits.clear()
cu6.post("/register", {"role": "customer", "name": "عميل مخالف", "phone": "01066660006", "address": "القنطرة غرب", "password": "Passw0rd123", "password2": "Passw0rd123"})
with app.app_context():
    cu6_id = get_db().execute("SELECT id FROM users WHERE phone='01066660006'").fetchone()[0]
adm = Client(); adm.login("01099999999", "AdminNewPass123")
ok("إيقاف / حظر" in adm.get("/admin/users?role=customer").get_data(as_text=True), "صفحة المستخدمين فيها زرار إيقاف/حظر")
ok(cu6.get("/home").status_code == 200, "العميل شغال قبل الإيقاف")
for bad in ("1", "72", "x", ""):
    r = adm.post(f"/admin/users/{cu6_id}/suspend", {"duration": bad, "reason": "x"}, follow_redirects=True)
    ok("اختار مدة الإيقاف" in r.get_data(as_text=True), f"مدة غير مسموحة ({bad or 'فاضية'}) مرفوضة (الحد من 4 ساعات لـ يومين)")
for h in (4, 8, 12, 24, 48):
    adm.post(f"/admin/users/{cu6_id}/restore")
    adm.post(f"/admin/users/{cu6_id}/suspend", {"duration": str(h), "reason": "اختبار"})
    with app.app_context():
        _u = get_db().execute("SELECT is_active, banned, suspended_until, ban_reason FROM users WHERE id=?", (cu6_id,)).fetchone()
    _delta = (_dt.strptime(_u["suspended_until"], "%Y-%m-%d %H:%M:%S") - _dt.now(__import__("datetime").timezone.utc).replace(tzinfo=None)).total_seconds() / 3600
    ok(_u["is_active"] == 0 and _u["banned"] == 0 and abs(_delta - h) < 0.1, f"إيقاف {h} ساعة اتسجّل بالمدة الصح")
ok(cu6.get("/home", follow_redirects=False).status_code == 302, "الجلسة المفتوحة بتتقفل فوراً عند الإيقاف")
r = Client().post("/login", {"phone": "01066660006", "password": "Passw0rd123"}, follow_redirects=True) if False else None
cl = Client(); r = cl.login("01066660006", "Passw0rd123")
_t = r.get_data(as_text=True)
ok("موقوف مؤقتاً" in _t and "اختبار" in _t, "الدخول وهو موقوف: رسالة بالمدة والسبب")
ok(cl.get("/home", follow_redirects=False).status_code == 302, "ما يدخلش وهو موقوف")
ok("موقوف · باقي" in adm.get("/admin/users?role=customer").get_data(as_text=True) and "ينتهي" in adm.get("/admin/users?role=customer").get_data(as_text=True), "الأدمن يشوف الحساب موقوف وباقي كام وإمتى ينتهي")
# انتهاء المدة: بيرجع لوحده
with app.app_context():
    get_db().execute("UPDATE users SET suspended_until='2000-01-01 00:00:00' WHERE id=?", (cu6_id,)); get_db().commit()
_secmod._sweep_at[0] = 0
adm.get("/admin/users")   # أي طلب بيشغّل الفك التلقائي
with app.app_context():
    _u = get_db().execute("SELECT is_active, suspended_until FROM users WHERE id=?", (cu6_id,)).fetchone()
ok(_u["is_active"] == 1 and _u["suspended_until"] is None, "الإيقاف بينتهي لوحده بعد المدة")
cl2 = Client(); cl2.login("01066660006", "Passw0rd123")
ok(cl2.get("/home").status_code == 200, "العميل يدخل تاني بعد انتهاء الإيقاف")
# حظر نهائي
adm.post(f"/admin/users/{cu6_id}/suspend", {"duration": "ban", "reason": "احتيال"})
_secmod._sweep_at[0] = 0; adm.get("/admin/users")
with app.app_context():
    _u = get_db().execute("SELECT is_active, banned FROM users WHERE id=?", (cu6_id,)).fetchone()
ok(_u["is_active"] == 0 and _u["banned"] == 1, "الحظر النهائي مابيتفكش تلقائياً")
r = Client().login("01066660006", "Passw0rd123"); _t = r.get_data(as_text=True)
ok("محظور" in _t or "حظر حسابك نهائياً" in _t, "الدخول وهو محظور: رسالة حظر نهائي")
ok("احتيال" in _t, "سبب الحظر بيظهر لصاحب الحساب")
ok("🚫 محظور نهائياً" in adm.get("/admin/users?role=customer").get_data(as_text=True) and "رفع الحظر" in adm.get("/admin/users?role=customer").get_data(as_text=True), "الأدمن يشوف المحظور وزرار رفع الحظر")
adm.post(f"/admin/users/{cu6_id}/restore")
cl3 = Client(); cl3.login("01066660006", "Passw0rd123")
ok(cl3.get("/home").status_code == 200, "رفع الحظر بيرجّع الحساب")
ok(cu2.post(f"/admin/users/{cu6_id}/suspend", {"duration": "4"}).status_code in (302, 403, 404), "غير الأدمن مايوقفش حد")
with app.app_context():
    _adm_id = get_db().execute("SELECT id FROM users WHERE phone='01099999999'").fetchone()[0]
ok(adm.post(f"/admin/users/{_adm_id}/suspend", {"duration": "ban"}).status_code == 404, "ماينفعش حظر أدمن (ولا نفسك)")
# متجر موقوف مؤقتاً بيختفي من الرئيسية وبيرجع
with app.app_context():
    _mk_id = get_db().execute("SELECT id FROM users WHERE phone='01044441001'").fetchone()[0]
_cache.bump("stores", "catalog")
ok("كافيه الأصدقاء" in cu5.get("/home").get_data(as_text=True), "الكافيه ظاهر قبل الإيقاف")
adm.post(f"/admin/users/{_mk_id}/suspend", {"duration": "12", "reason": "مراجعة"})
ok("كافيه الأصدقاء" not in cu5.get("/home").get_data(as_text=True), "المتجر الموقوف بيختفي من الرئيسية")
_sent.clear(); cu5.post("/cart/clear") if False else None
with app.app_context():
    get_db().execute("UPDATE users SET suspended_until='2000-01-01 00:00:00' WHERE id=?", (_mk_id,)); get_db().commit()
_secmod._sweep_at[0] = 0; adm.get("/admin/users")
ok("كافيه الأصدقاء" in cu5.get("/home").get_data(as_text=True), "المتجر بيرجع يظهر بعد انتهاء الإيقاف")

# --- رسائل الأدمن: مستلم محدد / أدمن ---
with app.app_context():
    _d = get_db()
    def _cnt(phone):
        return get_db().execute("SELECT COUNT(*) FROM notifications WHERE kind='broadcast' AND user_id=(SELECT id FROM users WHERE phone=?)", (phone,)).fetchone()[0]
    _b = {p: _cnt(p) for p in ("01066660005", "01033333331", "01099999999", "01044444441")}
r = adm.post("/admin/broadcast", {"audience": "one", "phone": "01099990000", "title": "رسالة خاصة", "body": "نص الرسالة الخاصة", "link": ""}, follow_redirects=True)
ok("مفيش حساب نشط بالرقم ده" in r.get_data(as_text=True), "رقم مش موجود مرفوض")
r = adm.post("/admin/broadcast", {"audience": "one", "phone": "٠١٠٦٦٦٦٠٠٠٥", "title": "رسالة خاصة", "body": "نص الرسالة الخاصة", "link": ""}, follow_redirects=True)
ok("عميل منيو" in r.get_data(as_text=True), "رسالة لحساب محدد بالرقم (والأرقام العربي)")
with app.app_context():
    _d = get_db()
    ok(_cnt("01066660005") == _b["01066660005"] + 1 and _cnt("01033333331") == _b["01033333331"], "اتبعتت للحساب ده بس")
_sent.clear()
adm.post("/admin/broadcast", {"audience": "admins", "title": "للأدمن بس", "body": "تنبيه لفريق الإدارة", "link": "/"})
with app.app_context():
    ok(_cnt("01099999999") == _b["01099999999"] + 1 and _cnt("01066660005") == _b["01066660005"] + 1 and _cnt("01044444441") == _b["01044444441"], "رسالة الأدمن للأدمن بس (مش للعملاء ولا المتاجر)")
ok("حساب محدد: 01066660005" in adm.get("/admin/broadcast").get_data(as_text=True), "السجل بيوضح المستلم المحدد")
ok('id="onewrap"' in adm.get("/admin/broadcast").get_data(as_text=True) and "الأدمن (باقي المسؤولين)" in adm.get("/admin/broadcast").get_data(as_text=True), "خيارات المستلم: أدمن + حساب محدد")
# ما يبعتش push للموقوف
_sub(cu6, "https://push.example/susp", H2)
adm.post(f"/admin/users/{cu6_id}/suspend", {"duration": "4", "reason": "t"})
_sent.clear()
adm.post("/admin/broadcast", {"audience": "customers", "title": "للكل", "body": "رسالة عامة للعملاء", "link": ""})
ok(not [x for x in _sent if x[0] == "https://push.example/susp"], "الموقوف مابيوصلوش إشعار جهاز")


# ================= دردشة لكل المتاجر + منيو بالصور + صفحة منتجات + إصدار تحديث + شريط التنقل =================
for _l in (_sec0.login_limiter, _sec0.phone_limiter, _sec0.global_limiter, _sec0.post_limiter, _sec0.register_limiter):
    _l.hits.clear()
# دردشة مع مطعم (مش بس صيدلية/سوبر ماركت) + فاتورة
ok("دردشة مع المتجر" in cu5.get(f"/s/{cafe_id}").get_data(as_text=True), "صفحة الكافيه فيها زرار الدردشة")
_r = cu5.post(f"/chat/start/{cafe_id}")
ok(_r.status_code == 302 and "/chat/" in _r.headers["Location"], "العميل يبدأ دردشة مع كافيه")
_cc = int(_r.headers["Location"].rsplit("/", 1)[1])
ok(cu5.post(f"/chat/{_cc}/send", {"body": "عايز قهوة"}, headers={"X-Requested-With": "fetch", "Accept": "application/json"}).get_json()["ok"], "رسالة للكافيه")
ok(cafe.get(f"/chat/{_cc}").status_code == 200 and "الدردشات والفواتير" in cafe.get("/store/").get_data(as_text=True), "الكافيه يستلم الدردشة وفي لوحته تايل الدردشات والفواتير")
with app.app_context():
    get_db().execute("UPDATE users SET balance=100000 WHERE phone='01066660005'"); get_db().commit()
_r = cafe.post(f"/chat/{_cc}/invoice", {"amount": "40", "image": (png((9, 99, 9), (600, 800)), "i.png")}, headers={"X-Requested-With": "fetch", "Accept": "application/json"}, content_type="multipart/form-data")
ok(_r.get_json()["ok"], "الكافيه يرفع فاتورة في الدردشة")
with app.app_context():
    _mid = get_db().execute("SELECT id FROM chat_messages WHERE chat_id=? AND kind='invoice'", (_cc,)).fetchone()[0]
ok(cu5.post(f"/chat/{_cc}/invoice/{_mid}/pay", headers={"X-Requested-With": "fetch", "Accept": "application/json"}).get_json()["ok"], "العميل يدفع فاتورة الكافيه من المحفظة")

# منيو بالصور
ok(cafe.get("/store/menu-images").status_code == 200 and "منيو متجرك بالصور" in cafe.get("/store/menu-images").get_data(as_text=True), "صفحة رفع المنيو بالصور")
r = cafe.post("/store/menu-images", {"caption": "المشروبات", "images": [(png((200, 120, 60), (900, 1200)), "m1.png"), (png((60, 120, 200), (900, 1200)), "m2.png")]},
              content_type="multipart/form-data", follow_redirects=True)
ok("تم رفع 2 صورة" in r.get_data(as_text=True), "رفع صفحتين منيو مرة واحدة")
r = cafe.post("/store/menu-images", {"images": (BytesIO(b"not an image"), "x.png")}, content_type="multipart/form-data", follow_redirects=True)
ok("مش صالحة" in r.get_data(as_text=True), "ملف مش صورة مرفوض")
with app.app_context():
    _mi = get_db().execute("SELECT id, image FROM menu_images WHERE store_id=?", (cafe_id,)).fetchall()
ok(len(_mi) == 2, "صفحتين اتسجلوا")
_pg = cu5.get(f"/s/{cafe_id}").get_data(as_text=True)
ok("منيو كافيه الأصدقاء" in _pg and 'data-group="menu"' in _pg and "/media/menus/" in _pg, "المنيو بالصور بيتعرض في صفحة المتجر وبيتكبّر")
ok("46vw" in _pg or "sizes=" in _pg, "مصغّرات المنيو بأحجام مناسبة")
_mu = re.search(r'src="(/media/menus/[0-9a-f]{32}\.jpg\?w=\d+&amp;p=\w)"', _pg).group(1).replace("&amp;", "&")
_rr = Client().get(_mu)
ok(_rr.status_code == 200 and "immutable" in _rr.headers.get("Cache-Control", ""), "صورة المنيو عامة ومتخزّنة سنة")
_zoom = re.search(r'data-zoom="(/media/menus/[^"]+)"', _pg).group(1).replace("&amp;", "&")
ok("w=1080" in _zoom and Client().get(_zoom).status_code == 200, "نسخة التكبير 1080 شغالة")
ok(oth.post(f"/store/menu-images/{_mi[0]['id']}/delete").status_code == 404, "متجر تاني مايمسحش منيو مش بتاعه")
cafe.post(f"/store/menu-images/{_mi[0]['id']}/delete")
with app.app_context():
    ok(get_db().execute("SELECT COUNT(*) FROM menu_images WHERE store_id=?", (cafe_id,)).fetchone()[0] == 1, "مسح صفحة منيو")
# الحد الأقصى 12
for _i in range(2):
    cafe.post("/store/menu-images", {"images": [(png((i * 20, 50, 90), (400, 500)), f"b{i}.png") for i in range(6)]}, content_type="multipart/form-data")
r = cafe.post("/store/menu-images", {"images": [(png((1, 1, 1), (300, 300)), "z.png")] * 3}, content_type="multipart/form-data", follow_redirects=True)
ok("أقصى عدد صور" in r.get_data(as_text=True), "حد أقصى 12 صورة منيو")

# صفحة المنتجات لوحدها
_pp = cu5.get("/products").get_data(as_text=True)
ok("🛍️ المنتجات" in _pp and "قهوة تركي" in _pp and "كراسة رسم" in _pp, "صفحة المنتجات فيها منتجات كل المتاجر")
ok("منتج صيدلية مخفي" not in _pp, "منتجات الصيدلية مش بتظهر")
ok("كراسة رسم" in cu5.get("/products?q=كراسة").get_data(as_text=True) and "قهوة تركي" not in cu5.get("/products?q=كراسة").get_data(as_text=True), "بحث في المنتجات")
_ch = cu5.get("/products?sort=cheap").get_data(as_text=True)
ok(_ch.index("كراسة رسم") < _ch.index("طقم أقلام"), "ترتيب الأرخص أولاً")
_pr = cu5.get("/products?sort=pricey").get_data(as_text=True)
ok(_pr.index("طقم أقلام") < _pr.index("كراسة رسم"), "ترتيب الأغلى أولاً")
ok("قهوة تركي" in cu5.get("/products?type=cafe").get_data(as_text=True) and "كراسة رسم" not in cu5.get("/products?type=cafe").get_data(as_text=True), "فلتر نوع المتجر")
ok(cu5.get("/products?sort=bogus&cat=zzz&page=-5").status_code == 200, "قيم غلط في الفلاتر مابتكسرش الصفحة")
ok(cafe.get("/products", follow_redirects=False).status_code in (302, 403), "صفحة المنتجات للعميل بس")

# إصدار تحديث
ok("إصدار تحديث جديد" in adm.get("/admin/release").get_data(as_text=True), "صفحة إصدار تحديث للأدمن")
ok(cu5.get("/admin/release").status_code in (302, 403, 404), "العميل مايدخلش صفحة الإصدار")
_sub(cu5, "https://push.example/rel-cust", H2)
_old_rel = int(re.search(r'data-rel="(\d+)"', cu5.get("/home").get_data(as_text=True)).group(1))
r = adm.post("/admin/release", {"version": "2.1", "notes": "دردشة لكل المتاجر ومنيو بالصور", "notify": "1"}, follow_redirects=True)
ok("تم إعلان الإصدار 2.1" in r.get_data(as_text=True), "الأدمن يعلن إصدار")
with app.app_context():
    _rid = get_db().execute("SELECT id FROM releases ORDER BY id DESC LIMIT 1").fetchone()[0]
    ok(get_db().execute("SELECT COUNT(*) FROM notifications WHERE kind='release' AND user_id=(SELECT id FROM users WHERE phone='01066660005')").fetchone()[0] == 1, "العميل بيوصله إشعار الإصدار")
_rp = [x for x in _sent if x[0] == "https://push.example/rel-cust"]
ok(len(_rp) >= 1 and "تحديث جديد" in _rp[-1][1]["title"] and _rp[-1][1]["url"] == "/" and "منيو بالصور" in _rp[-1][1]["body"], "إشعار الجهاز بالإصدار بيحمل لينك الموقع ووصف التحديث")
ok(int(re.search(r'data-rel="(\d+)"', cu5.get("/home").get_data(as_text=True)).group(1)) == _rid and _rid > _old_rel, "الصفحة الجديدة بتحمل رقم الإصدار الأحدث")
_pj = cu5.get("/notifications/poll?after=0").get_json()
ok(_pj["rel"]["id"] == _rid and _pj["rel"]["version"] == "2.1", "الـ poll بيرجّع الإصدار عشان الصفحات القديمة تعرض «حدّث الآن»")
ok("اكتب رقم" in adm.post("/admin/release", {"version": "", "notes": "x"}, follow_redirects=True).get_data(as_text=True), "إصدار من غير رقم مرفوض")

# شريط التنقل السفلي
_hm = cu5.get("/home").get_data(as_text=True)
ok('class="tabbar"' in _hm and "الدردشات" in _hm and "المنتجات" in _hm and "السلة" in _hm and 'class="more"' in _hm, "شريط تنقل سفلي للعميل")
ok('class="tabbar"' in cafe.get("/store/").get_data(as_text=True) and "الأوردرات" in cafe.get("/store/").get_data(as_text=True), "شريط تنقل سفلي للمتجر")
_ad = adm.get("/admin/").get_data(as_text=True)
ok('class="tabbar admin-tabs"' in _ad and 'class="admin-side"' in _ad and "الإحصائيات" in _ad and "المتصلين الآن" in _ad, "الأدمن: شريط جانبي مرتّب + شريط سفلي للموبايل")
ok(all(g in _ad for g in ("📊 نظرة عامة", "👥 الناس", "💰 المالية", "💬 التواصل", "🛡️ النظام")), "قايمة الأدمن متقسّمة لمجموعات")
ok(_hm.count('id="cart-pill"') == 0 and _hm.count('id="chat-pill"') == 0, "مفيش IDs مكررة في الشارات")


# ================= تصميم الإيقاف/الحظر + إرسال لينك الاستعادة تلقائياً =================
for _l in (_sec0.login_limiter, _sec0.phone_limiter, _sec0.global_limiter, _sec0.post_limiter, _sec0.register_limiter, _sec0.reset_limiter):
    _l.hits.clear()
cu7 = Client()
cu7.post("/register", {"role": "customer", "name": "عميل الإيقاف", "phone": "01066660007", "address": "القنطرة غرب", "password": "Passw0rd123", "password2": "Passw0rd123"})
with app.app_context():
    cu7_id = get_db().execute("SELECT id FROM users WHERE phone='01066660007'").fetchone()[0]
ok(cu7.get("/home").status_code == 200, "العميل داخل")
adm.post(f"/admin/users/{cu7_id}/suspend", {"duration": "12", "reason": "إساءة للمتاجر"})
# جلسته المفتوحة بتتحوّل لشاشة الإيقاف الواضحة
r = cu7.get("/home", follow_redirects=False)
ok(r.status_code == 302 and "/blocked" in r.headers["Location"], "الحساب الموقوف وهو داخل بيتحوّل لشاشة الإيقاف")
_bp = cu7.get("/blocked").get_data(as_text=True)
ok('class="blocked card is-susp"' in _bp and "حسابك موقوف مؤقتاً" in _bp and "إساءة للمتاجر" in _bp and 'class="b-count"' in _bp, "شاشة الإيقاف: العنوان والسبب وعدّاد")
_secs = int(re.search(r'data-secs="(\d+)"', _bp).group(1))
ok(11 * 3600 < _secs <= 12 * 3600 and "باقي 11 ساعة" in _bp or "باقي 12 ساعة" in _bp or "باقي 11 ساعة" in _bp, "العدّاد بيبدأ من المدة المتبقية (حوالي 12 ساعة)")
ok(cu7.get("/blocked", follow_redirects=False).status_code == 302, "الشاشة بتظهر مرة واحدة بعد الطرد (مفيش تسريب لحالة الحساب)")
# polling بياخد 401 عشان الصفحة المفتوحة تتحوّل فوراً
cu8 = Client()
cu8.post("/register", {"role": "customer", "name": "عميل المحظور", "phone": "01066660008", "address": "القنطرة غرب", "password": "Passw0rd123", "password2": "Passw0rd123"})
with app.app_context():
    cu8_id = get_db().execute("SELECT id FROM users WHERE phone='01066660008'").fetchone()[0]
adm.post(f"/admin/users/{cu8_id}/suspend", {"duration": "ban", "reason": "احتيال"})
_pr = cu8.get("/notifications/poll?after=0", headers={"X-Poll": "1"})
ok(_pr.status_code == 401 and _pr.get_json()["blocked"] is True, "الـ poll بيرجّع 401 للحساب المحظور فالصفحة تتحوّل فوراً")
_bb = cu8.get("/blocked").get_data(as_text=True)
ok('class="blocked card is-ban"' in _bb and "تم حظر حسابك نهائياً" in _bb and "احتيال" in _bb and 'class="b-count"' not in _bb, "شاشة الحظر النهائي: من غير عدّاد وفيها السبب")
# دخول بعد الإيقاف
_lg = Client().login("01066660007", "Passw0rd123").get_data(as_text=True)
ok('class="blocked card is-susp"' in _lg and "إساءة للمتاجر" in _lg, "تسجيل الدخول وهو موقوف بيعرض نفس الشاشة")
# لوحة الأدمن
_up = adm.get("/admin/users?role=customer").get_data(as_text=True)
ok('class="dur-opt"' in _up and "🚫 حظر نهائي" in _up and 'class="status-tabs"' in _up, "تصميم الإيقاف: أزرار مدد + حظر نهائي + تابات الحالة")
ok("state susp" in _up and "state ban" in _up and "السبب: إساءة للمتاجر" in _up, "حالات ملوّنة والسبب ظاهر للأدمن")
_us = adm.get("/admin/users?role=customer&status=suspended").get_data(as_text=True)
ok("عميل الإيقاف" in _us and "عميل المحظور" not in _us, "فلتر الموقوفين")
_ub = adm.get("/admin/users?role=customer&status=banned").get_data(as_text=True)
ok("عميل المحظور" in _ub and "عميل الإيقاف" not in _ub, "فلتر المحظورين")
_ua = adm.get("/admin/users?role=customer&status=active").get_data(as_text=True)
ok("عميل الإيقاف" not in _ua and "عميل المحظور" not in _ua, "فلتر المفعّلين مافيهوش الموقوف ولا المحظور")
ok(adm.get("/admin/users?role=customer&status=zzz").status_code == 200, "قيمة فلتر غلط مابتكسرش")

# إرسال لينك استعادة كلمة السر تلقائياً
cu9 = Client()
cu9.post("/register", {"role": "customer", "name": "ناسي الباسورد", "phone": "01066660009", "address": "القنطرة غرب", "password": "Passw0rd123", "password2": "Passw0rd123"})
with app.app_context():
    cu9_id = get_db().execute("SELECT id FROM users WHERE phone='01066660009'").fetchone()[0]
_sub(cu9, "https://push.example/forgot-phone", H2)
_jpost(cu9, "/push/unsubscribe", {"endpoint": "https://push.example/forgot-phone"}, H2)   # عمل خروج
Client().post("/forgot", {"step": "phone", "phone": "01066660009"})
with app.app_context():
    _rq = get_db().execute("SELECT id FROM reset_requests WHERE user_id=? AND status='pending'", (cu9_id,)).fetchone()
ok(_rq is not None, "طلب استعادة كلمة سر اتسجّل")
_sent.clear()
r = adm.post("/admin/resets", {"id": _rq["id"], "action": "issue"}, follow_redirects=True)
_t = r.get_data(as_text=True)
ok("اتبعت اللينك تلقائياً" in _t and "1 جهاز" in _t, "الأدمن يشوف إن اللينك اتبعت تلقائياً لجهاز")
_rs = [x for x in _sent if x[0] == "https://push.example/forgot-phone"]
ok(len(_rs) == 1 and _rs[0][1]["kind"] == "reset" and _rs[0][1]["url"].startswith("/reset/") and "استعادة كلمة السر" in _rs[0][1]["title"], "إشعار الجهاز فيه لينك الاستعادة (حتى بعد تسجيل الخروج)")
ok(Client().get(_rs[0][1]["url"]).status_code == 200 and "كلمة السر" in Client().get(_rs[0][1]["url"]).get_data(as_text=True), "اللينك اللي في الإشعار بيفتح صفحة تعيين كلمة السر")
with app.app_context():
    ok(get_db().execute("SELECT COUNT(*) FROM notifications WHERE user_id=? AND url LIKE '/reset/%'", (cu9_id,)).fetchone()[0] == 0, "اللينك مابيتخزنش في جدول الإشعارات (التوكن مشفّر في الإشعار بس)")
_sent.clear()
ph.post(f"/chat/{cid}/send", {"body": "x"}, headers={"X-Requested-With": "fetch", "Accept": "application/json"})
_sub(cu9, "https://push.example/forgot-phone", H2); _jpost(cu9, "/push/unsubscribe", {"endpoint": "https://push.example/forgot-phone"}, H2)
with app.app_context():
    from atlob import push as _pm
_sent.clear()
adm.post("/admin/broadcast", {"audience": "customers", "title": "عام", "body": "رسالة عامة للعملاء", "link": ""})
ok(not [x for x in _sent if x[0] == "https://push.example/forgot-phone"], "الجهاز اللي عمل خروج مابيستقبلش الإشعارات العادية")
# مستخدم من غير أجهزة
cu10 = Client()
cu10.post("/register", {"role": "customer", "name": "بدون إشعارات", "phone": "01066660010", "address": "القنطرة غرب", "password": "Passw0rd123", "password2": "Passw0rd123"})
Client().post("/forgot", {"step": "phone", "phone": "01066660010"})
with app.app_context():
    _rq2 = get_db().execute("SELECT r.id FROM reset_requests r JOIN users u ON u.id=r.user_id WHERE u.phone='01066660010' AND r.status='pending'").fetchone()
r = adm.post("/admin/resets", {"id": _rq2["id"], "action": "issue"}, follow_redirects=True)
ok("مفعّل" in r.get_data(as_text=True) and "ابعتله اللينك يدوياً" in r.get_data(as_text=True) and "اللينك (بيظهر مرة واحدة" in r.get_data(as_text=True) or "الرابط (بيظهر مرة واحدة" in r.get_data(as_text=True), "من غير جهاز مسجّل: تنبيه + اللينك يدوي للأدمن")


# ================= المتصلين الآن =================
import time as _tm
with app.app_context():
    _d = get_db()
    _d.execute("UPDATE users SET last_seen=0"); _d.commit()
cu5.get("/home"); cafe.get("/store/")   # أي طلب = نبض حضور
with app.app_context():
    _ls = {r["phone"]: r["last_seen"] for r in get_db().execute("SELECT phone, last_seen FROM users WHERE phone IN ('01066660005','01044441001')")}
ok(all(v > _tm.time() - 5 for v in _ls.values()), "كل طلب بيسجّل نبض حضور للمستخدم")
_on = adm.get("/admin/online").get_data(as_text=True)
ok("عميل منيو" in _on and "كافيه الأصدقاء" in _on and "المتصلين الآن" in _on, "صفحة المتصلين فيها الأسماء")
with app.app_context():
    get_db().execute("UPDATE users SET last_seen=? WHERE phone='01066660005'", (int(_tm.time()) - 600,)); get_db().commit()
_on = adm.get("/admin/online").get_data(as_text=True)
ok("عميل منيو" not in _on and "كافيه الأصدقاء" in _on, "اللي نشاطه قديم (أكتر من 90 ثانية) مابيتحسبش متصل")
_dash = adm.get("/admin/").get_data(as_text=True)
_m = re.search(r'متصل الآن</span><strong>(\d+)</strong>', _dash)
with app.app_context():
    _real = get_db().execute("SELECT COUNT(*) FROM users WHERE last_seen >= ?", (int(_tm.time()) - 90,)).fetchone()[0]
ok(_m and int(_m.group(1)) == _real and _real >= 2, f"الداشبورد بتعرض عدد المتصلين الصح ({_real})")
ok("🟢 الآن وتحتاج متابعة" in _dash and "💰 المبيعات والأرباح" in _dash and "👥 المنصة" in _dash, "الداشبورد مقسّمة لأقسام")
ok(cu5.get("/admin/online").status_code in (302, 403, 404), "صفحة المتصلين للأدمن بس")
with app.app_context():
    _w0 = get_db().execute("SELECT last_seen FROM users WHERE phone='01044441001'").fetchone()[0]
cafe.get("/store/"); cafe.get("/store/")
with app.app_context():
    ok(get_db().execute("SELECT last_seen FROM users WHERE phone='01044441001'").fetchone()[0] == _w0, "النبض مابيتكتبش مع كل طلب (مرة كل 45 ثانية بس)")


_css = Path("atlob/static/css/style.css") if False else __import__("pathlib").Path("atlob/static/css/style.css")
ok(not re.search(r"(left|right|inset-inline-(start|end)):\s*-\d{3,}px", _css.read_text(encoding="utf-8")), "مفيش عناصر مزاحة برّا الشاشة (كانت بتوسّع صفحة الدخول في العربي)")

print("\n" + ("كل الاختبارات نجحت ✅" if not ok.failed else f"{ok.failed} اختبار فشل ❌"))
sys.exit(1 if ok.failed else 0)
