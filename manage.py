"""أوامر الإدارة:
  python manage.py create-admin      إنشاء حساب الأدمن (بيسأل عن الرقم وكلمة السر)
  python manage.py reset-password   تغيير كلمة سر أي حساب (مثلاً لو الأدمن نسي كلمة سره)
  python manage.py enable-2fa       تفعيل المصادقة الثنائية (Google Authenticator) لحساب الأدمن — موصى به جداً
  python manage.py disable-2fa      إيقاف المصادقة الثنائية لحساب
  python manage.py seed-demo         بيانات تجريبية للتطوير فقط (حسابات بكلمات سر معروفة!)
  python manage.py warm-images       تجهيز نسخ الصور الصغيرة (أندرويد/آيفون) لكل الصور القديمة مرة واحدة بعد التحديث
"""
import getpass
import sys

from werkzeug.security import generate_password_hash

from atlob import create_app
from atlob.db import get_db
from atlob.utils import PHONE_RE, norm_phone, valid_password


def create_admin(app):
    phone = norm_phone(input("رقم موبايل الأدمن: "))
    name = input("الاسم: ").strip() or "المدير"
    if not PHONE_RE.match(phone):
        sys.exit("رقم غير صحيح.")
    pw = getpass.getpass("كلمة السر: ")
    err = valid_password(pw)
    if err or len(pw) < 10:
        sys.exit(err or "للأدمن لازم كلمة السر 10 خانات على الأقل.")
    if pw != getpass.getpass("تأكيد كلمة السر: "):
        sys.exit("غير متطابقتين.")
    with app.app_context():
        db = get_db()
        if db.execute("SELECT 1 FROM users WHERE phone=?", (phone,)).fetchone():
            sys.exit("الرقم موجود بالفعل.")
        db.execute("INSERT INTO users (role,name,phone,password_hash) VALUES ('admin',?,?,?)",
                   (name, phone, generate_password_hash(pw)))
    print("تم إنشاء الأدمن.")


def reset_password(app):
    phone = norm_phone(input("رقم موبايل الحساب: "))
    pw = getpass.getpass("كلمة السر الجديدة: ")
    err = valid_password(pw)
    if err:
        sys.exit(err)
    if pw != getpass.getpass("تأكيد كلمة السر: "):
        sys.exit("غير متطابقتين.")
    with app.app_context():
        db = get_db()
        role = db.execute("SELECT role FROM users WHERE phone=?", (phone,)).fetchone()
        if not role:
            sys.exit("مفيش حساب بالرقم ده.")
        if role["role"] == "admin" and len(pw) < 10:
            sys.exit("للأدمن لازم كلمة السر 10 خانات على الأقل.")
        db.execute("UPDATE users SET password_hash=? WHERE phone=?", (generate_password_hash(pw), phone))
    print("تم تغيير كلمة السر (وكل الجلسات القديمة اتقفلت).")


def enable_2fa(app):
    from atlob import totp
    phone = norm_phone(input("رقم موبايل الحساب: "))
    with app.app_context():
        db = get_db()
        u = db.execute("SELECT id, role FROM users WHERE phone=?", (phone,)).fetchone()
        if not u:
            sys.exit("مفيش حساب بالرقم ده.")
        secret = totp.new_secret()
        db.execute("UPDATE users SET totp_secret=?, totp_last=0 WHERE id=?", (secret, u["id"]))
    print("\nافتح Google Authenticator (أو Microsoft Authenticator / Authy) ← إضافة حساب ← إدخال مفتاح يدوي")
    print("الاسم: اطلب القنطرة   المفتاح:", " ".join(secret[i:i + 4] for i in range(0, len(secret), 4)))
    print("النوع: يعتمد على الوقت (Time based)\nأو افتح الرابط ده في تطبيق يدعمه:", totp.uri(secret, phone))
    print("\nاحتفظ بالمفتاح في مكان آمن. رمز Google Authenticator مطلوب عند استعادة كلمة سر الأدمن فقط، وليس في تسجيل الدخول العادي.")


def disable_2fa(app):
    phone = norm_phone(input("رقم موبايل الحساب: "))
    with app.app_context():
        get_db().execute("UPDATE users SET totp_secret=NULL, totp_last=0 WHERE phone=?", (phone,))
    print("تم.")


def seed_demo(app):
    """بيانات معاينة فقط: 3 متاجر و45 منتجاً بصور Unsplash وعروض تجريبية."""
    from datetime import datetime, timedelta, timezone
    from PIL import Image, ImageDraw
    import secrets
    from pathlib import Path
    from atlob.utils import now_str

    product_dir = Path(app.config["UPLOAD_DIR"]) / "products"
    store_dir = Path(app.config["UPLOAD_DIR"]) / "stores"
    product_dir.mkdir(parents=True, exist_ok=True)
    store_dir.mkdir(parents=True, exist_ok=True)

    def fake_img(color, folder="products"):
        name = secrets.token_hex(16) + ".jpg"
        im = Image.new("RGB", (640, 480), color)
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((150, 90, 490, 390), radius=48, fill=(250, 250, 246))
        d.ellipse((255, 165, 385, 295), fill=color)
        im.save((store_dir if folder == "stores" else product_dir) / name, "JPEG", quality=84)
        return name

    # الروابط الأساسية من Unsplash Images، وتُعرض بأحجام مضبوطة من القالب.
    food = [
        "photo-1546069901-ba9599a7e63c", "photo-1512621776951-a57141f2eefd", "photo-1565299624946-b28f40a0ae38",
        "photo-1568901346375-23c9450c58cd", "photo-1555939594-58d7cb561ad1", "photo-1540189549336-e6e99c3679fe",
        "photo-1569718212165-3a8278d5f624", "photo-1504674900247-0877df9cc836", "photo-1547592180-85f173990554",
        "photo-1515003197210-e0cd7184f7a5", "photo-1559847844-5315695dadae", "photo-1574071318508-1cdbab80d002",
        "photo-1546549032-9571cd6b27df", "photo-1543353071-873f17a7a088", "photo-1473093295043-cdd812d0e601",
    ]
    pharmacy = [
        "photo-1584308666744-24d5c474f2ae", "photo-1571781926291-c477ebfd024b", "photo-1608248543803-ba4f8c70ae0b",
        "photo-1607619056574-7b8d3ee536b2", "photo-1556229010-6c3f2c9ca5f8", "photo-1576091160399-112ba8d25d1d",
        "photo-1587854692152-cbe660dbde88", "photo-1598440947619-2c35fc9aa908", "photo-1556228578-0d85b1a4d571",
        "photo-1611930022073-b7a4ba5fcccd", "photo-1550572017-edd951b55104", "photo-1585435557343-3b092031a831",
        "photo-1576602976047-174e57a47881", "photo-1603398938378-e54eab446dde", "photo-1579684385127-1ef15d508118",
    ]
    grocery = [
        "photo-1542838132-92c53300491e", "photo-1567306226416-28f0efdc88ce", "photo-1568702846914-96b305d2aaeb",
        "photo-1604719312566-8912e9c8a2d8", "photo-1540420773420-3366772f4999", "photo-1550989460-0adf9ea622e2",
        "photo-1518843875459-f738682238a6", "photo-1543168256-418811576931", "photo-1604908176997-125f25cc6f3d",
        "photo-1568584711271-6c929fb49b60", "photo-1546549032-9571cd6b27df", "photo-1498837167922-ddd27525d352",
        "photo-1579113800032-c38bd7635818", "photo-1592924357228-91a4daadcfea", "photo-1580913428735-bd3c269d6a82",
    ]

    restaurant_items = [
        ("كشري مصري كبير", 5500, "meals", "طبق كشري بالصلصة والدقة"), ("وجبة فراخ مشوية", 14500, "meals", "نصف فرخة مع الأرز والسلطة"),
        ("طاجن مكرونة باللحمة", 12500, "meals", "طاجن فرن ساخن"), ("بيتزا مارجريتا", 9500, "fast", "جبنة موتزاريلا وصلصة طماطم"),
        ("برجر كلاسيك", 11000, "fast", "برجر لحم مع البطاطس"), ("شاورما فراخ", 8500, "fast", "عيش سوري وثومية ومخلل"),
        ("ساندوتش كبدة", 6000, "fast", "كبدة إسكندراني"), ("مكرونة وايت صوص", 10500, "meals", "صوص كريمي ومشروم"),
        ("فتة لحمة", 16000, "meals", "أرز وعيش محمص وصلصة"), ("سلطة خضراء", 3500, "meals", "خضار طازج يومياً"),
        ("كنافة بالقشطة", 6500, "sweets", "قطعة كنافة بالقشطة"), ("بسبوسة سادة", 4000, "sweets", "قطعة بسبوسة شرقية"),
        ("عصير مانجو", 4500, "drinks", "عصير فريش 300 مل"), ("عصير فراولة", 4000, "drinks", "عصير فريش 300 مل"),
        ("أرز بلبن", 3500, "sweets", "علبة أرز بلبن 200 جرام"),
    ]
    pharmacy_items = [
        ("فيتامين C", 8500, "medicine", "مكمل غذائي تجريبي، يُراجع الصيدلي قبل الاستخدام"), ("شامبو للعناية بالشعر", 12500, "care", "عبوة عناية شخصية"),
        ("كريم مرطب للبشرة", 9500, "care", "مرطب يومي للبشرة"), ("واقي شمس", 18500, "care", "منتج عناية بالبشرة"),
        ("غسول وجه", 11000, "care", "غسول لطيف للاستخدام اليومي"), ("معقم يدين", 4500, "care", "عبوة 250 مل"),
        ("كمامات طبية", 6000, "other", "عبوة تجريبية"), ("شرائط قياس السكر", 22000, "medicine", "تأكد من توافقها مع جهاز القياس"),
        ("ترمومتر رقمي", 14500, "other", "جهاز قياس حرارة رقمي"), ("شاش طبي", 3000, "other", "عبوة شاش معقم"),
        ("قطن طبي", 2500, "other", "عبوة قطن طبي"), ("معجون أسنان", 5500, "care", "حجم عائلي"),
        ("فرشاة أسنان", 4000, "care", "فرشاة ناعمة"), ("محلول ملحي", 3500, "medicine", "منتج عناية عام، اسأل الصيدلي عن الاستخدام"),
        ("كريم ترطيب اليدين", 7000, "care", "حجم 100 مل"),
    ]
    market_items = [
        ("كيلو طماطم", 1800, "groceries", "طماطم طازجة"), ("كيلو بطاطس", 2200, "groceries", "بطاطس للتسوية"),
        ("كيلو موز", 4500, "groceries", "موز طازج"), ("كيلو تفاح", 7500, "groceries", "تفاح أحمر"),
        ("كيلو برتقال", 3500, "groceries", "برتقال عصير"), ("زيت عباد الشمس 1 لتر", 9500, "groceries", "زجاجة لتر"),
        ("أرز 1 كيلو", 4200, "groceries", "أرز أبيض معبأ"), ("سكر 1 كيلو", 3500, "groceries", "سكر أبيض"),
        ("مكرونة 400 جرام", 1800, "groceries", "كيس مكرونة"), ("لبن 1 لتر", 4200, "groceries", "لبن معبأ"),
        ("بيض 10 قطع", 7800, "groceries", "طبق بيض"), ("جبنة بيضاء 500 جرام", 8500, "groceries", "جبنة طازجة"),
        ("منظف أرضيات", 6500, "other", "عبوة 1 لتر"), ("مناديل ورقية", 3200, "other", "عبوة عائلية"),
        ("مياه معدنية 1.5 لتر", 1500, "groceries", "زجاجة مياه"),
    ]

    with app.app_context():
        db = get_db()
        if db.execute("SELECT 1 FROM users WHERE phone='01000000001'").fetchone():
            sys.exit("البيانات التجريبية موجودة.")
        h = generate_password_hash("Demo12345")
        db.execute("INSERT INTO users (role,name,phone,password_hash,address) VALUES ('admin','المدير','01000000001',?, '')",
                   (generate_password_hash("Admin12345!"),))
        db.execute("INSERT INTO users (role,name,phone,password_hash,address,balance) VALUES ('customer','أحمد العميل','01000000002',?,'القنطرة شرق - شارع الجمهورية',50000)", (h,))
        shops = [
            ("مطعم الأصيل", "restaurant", "01000000003", (197, 112, 65), restaurant_items, food),
            ("صيدلية الشفاء", "pharmacy", "01000000004", (67, 142, 132), pharmacy_items, pharmacy),
            ("سوبر ماركت البركة", "market", "01000000005", (120, 155, 84), market_items, grocery),
        ]
        shop_ids = {}
        for name, store_type, phone, color, items, photos in shops:
            cur = db.execute("INSERT INTO users (role,name,phone,password_hash,store_type,address,profile_image) VALUES ('store',?,?,?,?,'القنطرة شرق',?)",
                             (name, phone, h, store_type, fake_img(color, "stores")))
            sid = cur.lastrowid
            shop_ids[store_type] = sid
            ids = []
            for idx, (title, price, category, description) in enumerate(items):
                photo = "https://images.unsplash.com/" + photos[idx]
                curp = db.execute("INSERT INTO products (store_id,name,description,price,category,image) VALUES (?,?,?,?,?,?)",
                                  (sid, title, description, price, category, photo))
                ids.append(curp.lastrowid)
            # عرض تجريبي لكل متجر، مع نهاية بعد أسبوع.
            now = datetime.now(timezone.utc)
            db.execute("INSERT INTO offers (store_id,name,price,starts_at,ends_at) VALUES (?,?,?,?,?)",
                       (sid, "عرض التوفير", int((items[0][1] + items[1][1]) * 0.88), now_str(now - timedelta(minutes=1)), now_str(now + timedelta(days=7))))
            offer_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
            db.execute("INSERT INTO offer_items (offer_id,product_id) VALUES (?,?)", (offer_id, ids[0]))
            db.execute("INSERT INTO offer_items (offer_id,product_id) VALUES (?,?)", (offer_id, ids[1]))
    print("تم إنشاء بيانات المعاينة: 3 متاجر × 15 منتجاً + عروض تجريبية.")
    print("حسابات التطوير فقط:")
    print("  أدمن: 01000000001 / Admin12345!")
    print("  عميل: 01000000002 / Demo12345")
    print("  مطعم: 01000000003 / Demo12345")
    print("  صيدلية: 01000000004 / Demo12345")
    print("  سوبر ماركت: 01000000005 / Demo12345")
    print("لا تستخدم هذه الحسابات أو كلمات السر على موقع حقيقي.")


def warm_images(app):
    """بيولّد كل نسخ الصور المصغّرة مقدماً، فأول عميل يفتح الموقع مايستناش."""
    from pathlib import Path
    from atlob import images
    root = Path(app.config["UPLOAD_DIR"])
    n = 0
    for kind in ("products", "stores"):
        for f in sorted((root / kind).glob("*.jpg")):
            images.pregenerate(root, kind, f.name, everything=True)
            n += 1
    print(f"تم تجهيز نسخ {n} صورة.")


if __name__ == "__main__":
    cmds = {"create-admin": create_admin, "reset-password": reset_password, "enable-2fa": enable_2fa, "disable-2fa": disable_2fa, "seed-demo": seed_demo, "warm-images": warm_images}
    if len(sys.argv) != 2 or sys.argv[1] not in cmds:
        sys.exit(__doc__)
    cmds[sys.argv[1]](create_app())
