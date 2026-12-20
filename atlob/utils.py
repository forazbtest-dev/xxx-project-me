"""أدوات مساعدة: فلوس، وقت، تحقق من المدخلات، ثوابت."""
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

try:
    from zoneinfo import ZoneInfo
    CAIRO = ZoneInfo("Africa/Cairo")
except Exception:  # pragma: no cover
    CAIRO = timezone(timedelta(hours=2))

CATEGORIES = [
    ("meals", "وجبات"), ("fast", "وجبات سريعة"), ("sweets", "حلويات"),
    ("drinks", "مشروبات"), ("coffee", "قهوة ومشروبات ساخنة"), ("groceries", "بقالة"), ("medicine", "أدوية"),
    ("care", "عناية شخصية"), ("other", "أخرى"),
]
CATEGORY_MAP = dict(CATEGORIES)
STORE_TYPES = [("restaurant", "مطعم"), ("cafe", "كافيه"), ("pharmacy", "صيدلية"), ("market", "سوبر ماركت"), ("other", "أخرى")]
STORE_TYPE_MAP = dict(STORE_TYPES)
PAYMENT_METHODS = [
    ("instapay", "إنستا باي"), ("vodafone", "فودافون كاش"),
    ("orange", "أورنج كاش"), ("etisalat", "اتصالات كاش"),
]
PAYMENT_MAP = dict(PAYMENT_METHODS)

STATUS_AR = {
    "pending": "قيد الانتظار", "accepted": "تم القبول", "delivered": "تم التسليم",
    "rejected": "مرفوض", "cancelled": "ملغي", "approved": "مقبول", "open": "مفتوحة", "closed": "مغلقة",
}
KIND_AR = {
    "topup": "شحن رصيد", "order": "دفع طلب", "refund": "استرداد طلب",
    "sale": "إيراد طلب", "withdraw": "طلب سحب", "withdraw_refund": "استرداد سحب مرفوض",
}

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


def norm_digits(s: str) -> str:
    return (s or "").translate(_AR_DIGITS)


def now_str(dt=None) -> str:
    return (dt or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M:%S")


def parse_utc(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def to_cairo(s: str) -> datetime:
    return parse_utc(s).astimezone(CAIRO)


def cairo_day_bounds(days_ago: int = 0):
    """بداية ونهاية يوم بتوقيت القاهرة، بصيغة UTC للمقارنة في قاعدة البيانات."""
    today = datetime.now(CAIRO).replace(hour=0, minute=0, second=0, microsecond=0)
    start = today - timedelta(days=days_ago)
    end = start + timedelta(days=1)
    return now_str(start.astimezone(timezone.utc)), now_str(end.astimezone(timezone.utc))


# ---------- فلوس (بالقروش كأعداد صحيحة، بدون كسور عشرية عائمة) ----------
def parse_money(text, minimum=1, maximum=10**9):
    """يحوّل نص جنيهات لقروش، أو يرجّع None لو المدخل غلط."""
    t = norm_digits(str(text or "")).strip().replace(",", "").replace("٫", ".")
    if not re.fullmatch(r"\d{1,9}(\.\d{1,2})?", t):
        return None
    try:
        piasters = int((Decimal(t) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        return None
    if piasters < minimum or piasters > maximum:
        return None
    return piasters


def fmt_money(p) -> str:
    p = int(p or 0)
    sign = "-" if p < 0 else ""
    p = abs(p)
    return f"{sign}{p // 100:,}.{p % 100:02d} ج.م"


def pct_fee(amount: int, pct: int) -> int:
    return (amount * pct + 50) // 100


# ---------- تحقق ----------
PHONE_RE = re.compile(r"^01[0125]\d{8}$")


def norm_phone(s: str) -> str:
    return re.sub(r"[\s\-]", "", norm_digits(s or ""))


def valid_password(pw: str):
    if len(pw) < 8:
        return "كلمة السر لازم تكون 8 حروف أو أرقام على الأقل."
    if len(pw) > 128:
        return "كلمة السر طويلة جداً."
    if not re.search(r"[A-Za-z؀-ۿ]", pw) or not re.search(r"\d", pw):
        return "كلمة السر لازم تحتوي على حروف وأرقام."
    return None


def clean_text(s, maxlen):
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", (s or "")).strip()
    return s[:maxlen]


def like_pattern(q: str) -> str:
    q = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{q}%"


def store_label(store_type, service_name=None):
    """اسم نوع المتجر للعرض: لو «أخرى» بنعرض اسم الخدمة اللي كتبها صاحب المتجر (مثلاً: مكتبة)."""
    if store_type == "other" and service_name:
        return service_name
    return STORE_TYPE_MAP.get(store_type, "")


SERVICE_NAME_RE = re.compile(r"^[\u0600-\u06FFa-zA-Z0-9 ]{2,30}$")


def remain_text(secs):
    """مدة متبقية بالعربي: «3 ساعة و20 دقيقة»."""
    secs = int(secs or 0)
    if secs <= 0:
        return "انتهت"
    d, r = divmod(secs, 86400)
    h, r = divmod(r, 3600)
    m = r // 60
    parts = []
    if d:
        parts.append("يوم" if d == 1 else f"{d} أيام")
    if h:
        parts.append(f"{h} ساعة")
    if m and not d:
        parts.append(f"{m} دقيقة")
    return " و".join(parts) or "أقل من دقيقة"
