"""كاش في الذاكرة للحاجات اللي مش حساسة (قوائم المتاجر والمنتجات والعروض...).

- كل مدخل له مدة صلاحية (TTL) قصيرة.
- `bump("catalog")` بيغيّر رقم النسخة فكل المفاتيح القديمة بتبطل فوراً (يتنادى عند أي تعديل).
- ما بنخزّنش هنا أي حاجة خاصة بالفلوس أو الأوردرات أو الرصيد؛ دي بتتقرا من قاعدة البيانات كل مرة.
- الكاش لكل process؛ لو شغّلت أكتر من worker المدة القصيرة هي اللي بتحدّد أقصى تأخير في ظهور التعديل.
"""
import time
from threading import Lock

_lock = Lock()
_store = {}
_versions = {}
MAX_ITEMS = 3000


def version(name="catalog") -> int:
    return _versions.get(name, 0)


def bump(*names):
    with _lock:
        for n in names or ("catalog",):
            _versions[n] = _versions.get(n, 0) + 1


def cached(key, ttl, fn):
    now = time.monotonic()
    hit = _store.get(key)
    if hit is not None and hit[0] > now:
        return hit[1]
    val = fn()
    with _lock:
        if len(_store) >= MAX_ITEMS:  # تنضيف: نشيل المنتهي، ولو لسه كتير نشيل الأقدم
            for k in [k for k, (exp, _) in _store.items() if exp <= now]:
                _store.pop(k, None)
            while len(_store) >= MAX_ITEMS:
                _store.pop(next(iter(_store)), None)
        _store[key] = (now + ttl, val)
    return val


def clear():
    with _lock:
        _store.clear()


def rows(cursor_rows):
    """يحوّل صفوف sqlite لقواميس عادية (آمنة للتخزين ومشاركتها بين الطلبات)."""
    return [dict(r) for r in cursor_rows]
