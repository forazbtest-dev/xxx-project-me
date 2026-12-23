import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
INSTANCE_DIR = Path(os.environ.get("ATLOB_INSTANCE", BASE_DIR / "instance"))

# نسب الضريبة (بالمئة)
CUSTOMER_FEE_PCT = 3   # 0.03 على كل طلب للعميل
STORE_FEE_PCT = 1      # 0.01 على كل طلب للمتجر (تتخصم من إيراده)

MIN_TOPUP = 1000        # 10 جنيه (بالقروش)
MAX_TOPUP = 2_000_000   # 20,000 جنيه
MIN_WITHDRAW = 5000     # 50 جنيه
MAX_WITHDRAW = 5_000_000
MAX_PRICE = 1_000_000   # 10,000 جنيه للمنتج الواحد
MAX_QTY = 50
OWNER_NATIONAL_ID = "30608281601736"   # الرقم القومي لصاحب المنصة (بيظهر في صفحة الإقرار)
ADMIN_IDLE_SECONDS = 30 * 60
USER_IDLE_SECONDS = 2 * 60 * 60
SESSION_MAX_SECONDS = 12 * 60 * 60
# «تذكرني على هذا الجهاز»: الجلسة بتفضل لحد ما المستخدم يفضل بعيد المدة دي (بتتجدد مع كل استخدام)، أو توصل للحد الأقصى
REMEMBER_IDLE_USER = 60 * 24 * 60 * 60        # عميل/متجر: 60 يوم من آخر استخدام
REMEMBER_MAX_USER = 180 * 24 * 60 * 60        # وبحد أقصى 180 يوم (بعدها دخول جديد)
REMEMBER_IDLE_ADMIN = 12 * 60 * 60            # الأدمن أشد: 12 ساعة خمول
REMEMBER_MAX_ADMIN = 7 * 24 * 60 * 60         # وبحد أقصى 7 أيام


def _secret_key() -> str:
    env = os.environ.get("ATLOB_SECRET_KEY")
    if env:
        return env
    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    f = INSTANCE_DIR / "secret_key"
    if not f.exists():
        f.write_text(secrets.token_hex(32))
        try:
            os.chmod(f, 0o600)
        except OSError:
            pass
    return f.read_text().strip()


def make_config(overrides=None) -> dict:
    INSTANCE_DIR.mkdir(parents=True, exist_ok=True)
    secure = os.environ.get("ATLOB_SECURE_COOKIES", "0") == "1"
    hosts = [h.strip() for h in os.environ.get("ATLOB_ALLOWED_HOSTS", "").split(",") if h.strip()]
    cfg = {
        "SECRET_KEY": _secret_key(),
        "DATABASE": str(INSTANCE_DIR / "atlob.db"),
        "UPLOAD_DIR": str(INSTANCE_DIR / "uploads"),
        "MAX_CONTENT_LENGTH": 6 * 1024 * 1024,
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": secure,
        # __Host- يمنع أي نطاق فرعي من زرع/استبدال الكوكي (بيتطلب HTTPS)
        "SESSION_COOKIE_NAME": "__Host-atlob" if secure else "atlob_session",
        "PERMANENT_SESSION_LIFETIME": REMEMBER_MAX_USER,   # عمر الكوكي للجهاز المحفوظ؛ الفحص الفعلي من السيرفر (خمول + حد أقصى + نسخة الجلسة)
        "SESSION_REFRESH_EACH_REQUEST": False,
        "BEHIND_PROXY": os.environ.get("ATLOB_BEHIND_PROXY", "0") == "1",
        "BASE_URL": os.environ.get("ATLOB_BASE_URL", "").rstrip("/"),
        "SECURE_COOKIES": secure,
        "JSON_AS_ASCII": False,
        # إشعارات الجهاز: لازم HTTPS (أو localhost). غيّر البريد لبريدك الحقيقي (بيتبعت لخدمات الإشعارات)
        "PUSH_ENABLED": os.environ.get("ATLOB_PUSH", "1") == "1",
        "VAPID_SUBJECT": os.environ.get("ATLOB_VAPID_SUBJECT", "mailto:support@atlob-elqantara.com"),
    }
    if hosts:
        cfg["TRUSTED_HOSTS"] = hosts  # رفض أي Host غير معروف (host-header injection)
    if overrides:
        cfg.update(overrides)
    return cfg

# الصيدلية والسوبر ماركت شغالين بالدردشة والفاتورة (من غير عرض منتجات)؛ باقي الأنواع بتعرض منتجات
CHAT_STORE_TYPES = ("pharmacy", "market")
INVOICE_MIN = 100          # 1 جنيه (بالقروش)
INVOICE_MAX = 2_000_000    # 20,000 جنيه
MAX_PENDING_INVOICES = 3   # فواتير معلّقة في نفس الدردشة
CHAT_CUSTOMER_IMAGES = False   # True = العميل كمان يقدر يرفع صور في الدردشة (دلوقتي المتجر بس)
CHAT_PAGE_SIZE = 60            # آخر كام رسالة تتحمّل في الدردشة (الأقدم بزرار "رسائل أقدم")
MAX_DELIVERY_FEE = 50_000     # 500 جنيه: أقصى رسوم توصيل يحددها المطعم
APPROVAL_TYPES = ("restaurant", "cafe", "pharmacy", "market", "other")   # كل المتاجر: طلب للأدمن + موافقة على الإقرار قبل التفعيل
SUSPEND_HOURS = (4, 8, 12, 24, 48)   # مدد الإيقاف المؤقت المسموحة (أقصاها يومين)؛ فوق كده حظر نهائي
ONLINE_SECONDS = 90   # المستخدم بيتحسب «متصل الآن» لو آخر نشاط له خلال الفترة دي
