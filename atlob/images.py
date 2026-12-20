"""صور بأحجام مناسبة لكل جهاز.

- أندرويد (أو وضع توفير البيانات): أحجام صغيرة وجودة أقل → أخف بكتير على النت.
- آيفون/باقي الأجهزة: أحجام أكبر وجودة أعلى (الشاشات أوضح).
- النسخ بتتولّد وقت الرفع (مش وقت أول زيارة) وبتتخزن على القرص، والمتصفح بيحتفظ بيها سنة.
- WebP للمتصفحات اللي بتدعمه، وJPEG للقديم.
"""
import os
import secrets
from pathlib import Path
from threading import Lock

from flask import request, url_for
from markupsafe import Markup
from PIL import Image

WIDTHS = (120, 160, 240, 360, 480, 720, 1080)
MENU_WIDTHS = (240, 360)          # مصغّرات صفحات المنيو؛ التكبير بيطلب 1080
PROFILES = {
    "a": {"widths": (160, 240), "q": 48},         # أندرويد / توفير بيانات: صغيرة جداً (~5-8 كيلو للصورة)
    "i": {"widths": (240, 360, 480), "q": 64},    # آيفون/ديسكتوب: أوضح لكن لسه خفيفة
}
STORE_MAX = {"a": 160, "i": 240}   # صور المتاجر دايرية صغيرة، مش محتاجة أكتر
VARIANT_DIR = "v2"                  # نسخ جديدة (الأقدم v بتتجاهل ومش بتتعارض)
# على الموبايل الصورة في كارت أفقي عرضه ~104px فمش محتاجين أكتر من كده
SIZES_GRID = "(max-width:560px) 104px, (max-width:860px) 33vw, 240px"
_locks = [Lock() for _ in range(16)]


def snap(w) -> int:
    """أقرب عرض مسموح (>= المطلوب)، عشان ما يتولدش عدد لا نهائي من الأحجام."""
    for x in WIDTHS:
        if w <= x:
            return x
    return WIDTHS[-1]


def profile_for_request() -> str:
    h = request.headers
    if h.get("Save-Data", "").lower() == "on" or "Android" in h.get("User-Agent", ""):
        return "a"
    return "i"


def variant_path(root, kind, name, w, p, webp=True) -> Path:
    return Path(root) / VARIANT_DIR / kind / p / str(w) / (name[:32] + (".webp" if webp else ".jpg"))


def build_variant(root, kind, name, w, p, webp=True) -> Path:
    out = variant_path(root, kind, name, w, p, webp)
    if out.exists():
        return out
    with _locks[hash(out) % len(_locks)]:  # نفس الصورة ما تتولدش مرتين بالتوازي
        if out.exists():
            return out
        out.parent.mkdir(parents=True, exist_ok=True)
        with Image.open(Path(root) / kind / name) as im:
            im.draft("RGB", (w * 2, w * 2))  # فك JPEG مصغّر = أسرع بكتير
            im = im.convert("RGB")
            im.thumbnail((w, w), reducing_gap=2.0)
            tmp = out.with_name(f"{out.stem}.{os.getpid()}.{secrets.token_hex(4)}.tmp")
            q = PROFILES[p]["q"]
            if webp:
                im.save(tmp, "WEBP", quality=q, method=6)
            else:
                im.save(tmp, "JPEG", quality=q + 8, optimize=True, progressive=True)
        os.replace(tmp, out)
    return out


_ROUTES = {"products": "common.product_image", "stores": "common.store_image", "menus": "common.menu_image"}


def widths_for(kind, p):
    if kind == "menus":
        return MENU_WIDTHS
    ws = PROFILES[p]["widths"]
    return tuple(x for x in ws if x <= STORE_MAX[p]) if kind == "stores" else ws


def pregenerate(root, kind, name, everything=False):
    """بنولّد النسخ المهمة وقت الرفع (والباقي بيتولد عند أول طلب)."""
    if kind == "menus":   # مصغّرات الشبكة للجهازين + نسخة التكبير (واضحة بما يكفي لقراءة المنيو)
        for p, w in (("a", 240), ("a", 360), ("i", 240), ("i", 360), ("i", 1080)):
            try:
                build_variant(root, kind, name, w, p, True)
            except Exception:
                pass
        return
    for p in PROFILES:
        ws = widths_for(kind, p)
        if not everything and kind != "products":
            ws = ws[-1:]
        for w in ws:
            try:
                build_variant(root, kind, name, w, p, True)
            except Exception:  # الصورة الأصلية تفضل شغالة حتى لو التصغير فشل
                pass


def delete_variants(root, kind, name):
    stem = name[:32]
    for f in (Path(root) / VARIANT_DIR / kind).glob(f"*/*/{stem}.*"):
        try:
            f.unlink()
        except OSError:
            pass


def attrs(kind, name, small=False, px=54):
    """src/srcset/sizes جاهزة للـ <img> حسب جهاز الزائر."""
    p = profile_for_request()
    base = url_for(_ROUTES.get(kind, "common.store_image"), name=name)
    if small:
        ws, sizes = (120, 160, 240), f"{px}px"
    else:
        ws, sizes = widths_for(kind, p), ("(max-width:560px) 46vw, 220px" if kind == "menus" else SIZES_GRID)
    mid = 160 if small else ws[0]
    srcset = ", ".join(f"{base}?w={w}&amp;p={p} {w}w" for w in ws)
    return Markup(f'src="{base}?w={mid}&amp;p={p}" srcset="{srcset}" sizes="{sizes}"')


def url_for_width(kind, name, w=480):
    """رابط صورة بعرض أكبر للمعاينة عند الضغط (بيتحمّل وقت الضغط بس). صور unsplash التجريبية بتاخد w في الرابط."""
    if not name:
        return ""
    if str(name).startswith("https://"):
        return f"{name}?auto=format&fit=crop&w={w}&q=70"
    return url_for(_ROUTES.get(kind, "common.store_image"), name=name) + f"?w={snap(w)}&p=i"


def zoom_attrs(kind, name, alt="", w=480, group=""):
    """خصائص تخلّي الصورة تتكبّر لما تتضغط (لايت بوكس). مفيش صورة = مفيش تكبير."""
    from markupsafe import Markup, escape
    if not name:
        return Markup("")
    return Markup(f'data-zoom="{escape(url_for_width(kind, name, w))}" data-alt="{escape(alt)}"{(' data-group="' + str(escape(group)) + '"') if group else ''} role="button" tabindex="0" aria-label="تكبير الصورة: {escape(alt)}"')
