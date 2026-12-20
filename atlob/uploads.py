"""رفع الصور بأمان: التحقق من المحتوى الحقيقي، إعادة ترميز، اسم عشوائي، حفظ خارج static."""
import hashlib
import secrets
from io import BytesIO
from pathlib import Path

from flask import current_app
from PIL import Image, UnidentifiedImageError

from . import images

Image.MAX_IMAGE_PIXELS = 25_000_000
ALLOWED = {"JPEG", "PNG", "WEBP"}


class UploadError(Exception):
    pass


def save_image(file_storage, kind: str, max_side: int = 720, quality: int = 76):
    """يرجّع (اسم_الملف, sha256 للبايتات الأصلية). kind: products | proofs | stores | chat | menus"""
    if not file_storage or not file_storage.filename:
        raise UploadError("لازم ترفع صورة.")
    raw = file_storage.stream.read(6 * 1024 * 1024 + 1)
    if not raw or len(raw) > 6 * 1024 * 1024:
        raise UploadError("حجم الصورة لازم يكون أقل من 6 ميجا.")
    try:
        probe = Image.open(BytesIO(raw))
        probe.verify()
        img = Image.open(BytesIO(raw))
        if img.format not in ALLOWED:
            raise UploadError("نوع الصورة غير مدعوم (المسموح JPG أو PNG أو WEBP).")
        img.load()
    except UploadError:
        raise
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError, ValueError, SyntaxError):
        raise UploadError("الملف ده مش صورة صالحة.")
    # إعادة الترميز بتشيل أي بيانات مدفونة (EXIF/سكربتات)
    if img.mode not in ("RGB", "L"):
        bg = Image.new("RGB", img.size, (255, 255, 255))
        rgba = img.convert("RGBA")
        bg.paste(rgba, mask=rgba.split()[-1])
        img = bg
    else:
        img = img.convert("RGB")
    img.thumbnail((max_side, max_side))
    name = secrets.token_hex(16) + ".jpg"
    folder = Path(current_app.config["UPLOAD_DIR"]) / kind
    folder.mkdir(parents=True, exist_ok=True)
    img.save(folder / name, "JPEG", quality=quality, optimize=True, progressive=True)
    if kind in ("products", "stores", "menus"):  # نسخ الموبايل جاهزة من أول زيارة
        images.pregenerate(current_app.config["UPLOAD_DIR"], kind, name)
    return name, hashlib.sha256(raw).hexdigest()


def delete_image(kind: str, name: str):
    if not name or "/" in name or "\\" in name:
        return
    root = Path(current_app.config["UPLOAD_DIR"])
    try:
        (root / kind / name).unlink(missing_ok=True)
        if kind in ("products", "stores", "menus"):  # النسخ المصغّرة
            images.delete_variants(root, kind, name)
    except OSError:
        pass
