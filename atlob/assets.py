"""بيختار النسخة المصغّرة (dist/) لو بصمتها مطابقة للمصدر، وإلا بيرجع للأصل (فمفيش خطر لو نسيت تبني)."""
import hashlib
from pathlib import Path

_MAP = {"css/style.css": "dist/style.min.css", "js/app.js": "dist/app.min.js"}
_cache = {}


def asset(static_dir, rel):
    if rel in _cache:
        return _cache[rel]
    out = rel
    mini = _MAP.get(rel)
    try:
        if mini and (Path(static_dir) / mini).exists():
            head = (Path(static_dir) / mini).open(encoding="utf-8").readline().strip()
            if head == f"/*src:{hashlib.sha1((Path(static_dir) / rel).read_bytes()).hexdigest()}*/":
                out = mini
    except OSError:
        pass
    _cache[rel] = out
    return out
