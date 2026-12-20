"""فحص آلي لمشاكل الأبعاد: بيحمّل كل صفحات العميل/المتجر/الأدمن ويدوّر على أسباب شائعة لخروج المحتوى عن الشاشة
(جداول من غير حاوية تمرير، صور من غير أبعاد، style مضمّن، viewport ناقص) + عناصر CSS بعرض ثابت كبير.
مش بديل عن تجربة حقيقية على جهاز، لكنه بيمسك الأخطاء المتكررة بسرعة.   التشغيل:  python tools/audit_responsive.py"""
import os, re, sys, tempfile
os.environ["ATLOB_INSTANCE"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from werkzeug.security import generate_password_hash
from atlob import create_app
from atlob.db import get_db

app = create_app()
h = generate_password_hash("Passw0rd123")
with app.app_context():
    d = get_db()
    d.execute("INSERT INTO users (role,name,phone,password_hash,address) VALUES ('customer','عميل','01011110001',?,'القنطرة غرب')", (h,))
    d.execute("INSERT INTO users (role,name,phone,password_hash,address) VALUES ('admin','أدمن','01011110099',?,'-')", (h,))
    for i, t in enumerate(("restaurant", "cafe", "pharmacy", "market", "other")):
        d.execute("INSERT INTO users (role,name,phone,password_hash,store_type,address,service_name,terms_at) VALUES ('store',?,?,?,?,'القنطرة',?,datetime('now'))",
                  (f"متجر {t}", f"0102000000{i}", h, t, "مكتبة" if t == "other" else ""))
    sid = d.execute("SELECT id FROM users WHERE store_type='restaurant'").fetchone()[0]
    d.execute("INSERT INTO products (store_id,name,description,price,category) VALUES (?,?,?,?,?)", (sid, "وجبة", "وصف", 5000, "meals"))
    d.execute("INSERT INTO topups (user_id,method,amount,proof_file,proof_hash,from_number) VALUES (1,'vodafone',10000,'x.jpg','h','01012345678')")
    d.execute("INSERT INTO withdrawals (user_id,method,account,amount) VALUES (2,'vodafone','01012345678',5000)")
    d.commit()
    rest_id = sid

PAGES = {
    ("01011110001", "عميل"): ["/home", "/products", "/offers", "/cart", "/wallet", "/chats", "/complaints", "/notifications", f"/s/{rest_id}", f"/s/{rest_id}/menu"],
    ("01020000000", "متجر"): ["/store/", "/store/orders", "/store/wallet", "/store/products", "/store/offers", "/store/menu-images", "/chats", "/complaints"],
    ("01011110099", "أدمن"): ["/admin/", "/admin/users?role=store", "/admin/users?role=customer", "/admin/applications", "/admin/topups", "/admin/withdrawals",
                              "/admin/transfers", "/admin/complaints", "/admin/broadcast", "/admin/release", "/admin/online", "/admin/resets", "/admin/audit", "/admin/settings"],
    (None, "زائر"): ["/login", "/register", "/forgot", "/agreement"],
}
issues, count = [], 0
for (phone, role), urls in PAGES.items():
    c = app.test_client()
    if phone:
        tok = re.search(r'name="csrf-token" content="([^"]+)"', c.get("/login").get_data(as_text=True)).group(1)
        c.post("/login", data={"phone": phone, "password": "Passw0rd123", "csrf_token": tok})
    for u in urls:
        r = c.get(u)
        if r.status_code != 200:
            issues.append((role, u, f"status {r.status_code}")); continue
        count += 1
        html = r.get_data(as_text=True)
        if 'name="viewport"' not in html or "width=device-width" not in html: issues.append((role, u, "viewport ناقص"))
        for m in re.finditer(r"<table", html):
            if "table-wrap" not in html[max(0, m.start() - 160):m.start()]: issues.append((role, u, "جدول من غير حاوية table-wrap"))
        noimg = [m for m in re.findall(r"<img\b[^>]*>", html) if "width=" not in m or "height=" not in m]
        noimg = [m for m in noimg if "logo.svg" not in m and "hidden" not in m]   # المعاينات المخفية لحد ما المستخدم يختار ملف
        if noimg: issues.append((role, u, f"{len(noimg)} صورة من غير width/height"))
        if re.search(r"<[a-z][^>]*\sstyle=", html): issues.append((role, u, "style مضمّن (CSP + تأثير على الأبعاد)"))
        if len(re.findall(r'\sid="([^"]+)"', html)) != len(set(re.findall(r'\sid="([^"]+)"', html))):
            dup = [i for i in set(re.findall(r'\sid="([^"]+)"', html)) if html.count(f' id="{i}"') > 1]
            issues.append((role, u, f"IDs مكررة: {dup[:4]}"))

# CSS: عرض ثابت كبير خارج media (بيكسر الموبايل 360px)
css = open("atlob/static/css/style.css", encoding="utf-8").read()
flat = re.sub(r"@media[^{]+\{(?:[^{}]*\{[^}]*\})*[^}]*\}", "", css)   # بدون قواعد @media
for m in re.finditer(r"([^{}]+)\{([^}]*)\}", flat):
    sel, body = m.group(1).strip(), m.group(2)
    for prop, v in re.findall(r"(?<![-\w])(width|min-width)\s*:\s*(\d+)px", body):
        if int(v) > 340 and "max-width" not in prop: issues.append(("CSS", sel[:50], f"{prop}:{v}px أكبر من شاشة موبايل 360px"))

print(f"فحصت {count} صفحة.")
if issues:
    seen = set()
    for it in issues:
        if it not in seen:
            seen.add(it); print("⚠", *it)
else:
    print("✔ مفيش مشاكل أبعاد ظاهرة.")
