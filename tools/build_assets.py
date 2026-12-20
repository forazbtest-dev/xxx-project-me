"""بيبني نسخ مصغّرة (minified) من CSS وJS: أخف في التحميل وأسرع في التحليل على الموبايل.

التشغيل بعد أي تعديل في atlob/static/css/style.css أو atlob/static/js/app.js:
    pip install rjsmin rcssmin
    python tools/build_assets.py

لو نسيت تبني، الموقع بيكتشف إن النسخة المصغّرة قديمة (بصمة المصدر مش مطابقة) ويستخدم الأصل تلقائياً، فمفيش خطر.
"""
import hashlib
from pathlib import Path

import rcssmin
import rjsmin

ROOT = Path(__file__).resolve().parent.parent / "atlob" / "static"
JOBS = {"css/style.css": ("dist/style.min.css", rcssmin.cssmin), "js/app.js": ("dist/app.min.js", rjsmin.jsmin)}

for src, (dst, fn) in JOBS.items():
    raw = (ROOT / src).read_bytes()
    digest = hashlib.sha1(raw).hexdigest()
    out = (ROOT / dst)
    out.parent.mkdir(exist_ok=True)
    out.write_text(f"/*src:{digest}*/\n" + fn(raw.decode("utf-8")), encoding="utf-8")
    print(f"{src}: {len(raw) // 1024} KB -> {out.stat().st_size // 1024} KB")
