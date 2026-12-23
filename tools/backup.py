"""نسخة احتياطية كاملة وآمنة للموقع بأمر واحد (والموقع شغال):

    python tools/backup.py                 # بيعمل ملف atlob-backup-<تاريخ>.tgz جوه instance/backups
    python tools/backup.py --keep 14       # يحتفظ بآخر 14 نسخة (الافتراضي 7)
    python tools/backup.py --out /tmp      # يحطها في مكان تاني

اللي بيتحفظ: قاعدة البيانات (لقطة متّسقة بـ SQLite backup API وبيتأكد من سلامتها) + مجلد الصور uploads
+ ملفات المفاتيح (secret_key و vapid_private.pem). المسار بيتحدد بنفس متغير ATLOB_INSTANCE اللي بيستخدمه الموقع.
الملف بيحتوي بيانات حساسة (كلمات سر مشفّرة ومفاتيح): احتفظ بيه في مكان خاص ومتبعتوش لحد.
"""
import argparse
import os
import sqlite3
import sys
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
INSTANCE = Path(os.environ.get("ATLOB_INSTANCE", BASE / "instance"))


def main():
    ap = argparse.ArgumentParser(description="نسخة احتياطية لبيانات اطلب القنطرة")
    ap.add_argument("--out", type=Path, default=INSTANCE / "backups", help="مجلد حفظ النسخة")
    ap.add_argument("--keep", type=int, default=7, help="عدد النسخ اللي يحتفظ بيها")
    a = ap.parse_args()

    db = INSTANCE / "atlob.db"
    if not db.exists():
        sys.exit(f"✘ مش لاقي قاعدة البيانات في {db} (لو بياناتك على Disk اضبط ATLOB_INSTANCE على مساره).")
    a.out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = a.out / f"atlob-backup-{stamp}.tgz"

    with tempfile.TemporaryDirectory() as tmp:
        snap = Path(tmp) / "atlob.db"
        src = sqlite3.connect(db, timeout=30)
        dst = sqlite3.connect(snap)
        with dst:
            src.backup(dst)          # لقطة متّسقة حتى لو الموقع بيكتب دلوقتي (WAL)
        src.close()
        check = dst.execute("PRAGMA integrity_check").fetchone()[0]
        users = dst.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        orders = dst.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        dst.close()
        if check != "ok":
            sys.exit(f"✘ فحص سلامة القاعدة فشل: {check}. النسخة ماتعملتش.")
        with tarfile.open(target, "w:gz") as tar:
            tar.add(snap, arcname="atlob.db")
            for name in ("secret_key", "vapid_private.pem"):
                if (INSTANCE / name).exists():
                    tar.add(INSTANCE / name, arcname=name)
            if (INSTANCE / "uploads").is_dir():
                tar.add(INSTANCE / "uploads", arcname="uploads")
    os.chmod(target, 0o600)

    # التحقق إن الملف بيتفتح وفيه القاعدة
    with tarfile.open(target) as tar:
        names = tar.getnames()
    if "atlob.db" not in names:
        sys.exit("✘ النسخة تالفة (مفيش atlob.db جواها).")

    old = sorted(a.out.glob("atlob-backup-*.tgz"))[:-a.keep] if a.keep > 0 else []
    for f in old:
        f.unlink()
    print(f"✔ تمت النسخة الاحتياطية: {target}")
    print(f"  الحجم: {target.stat().st_size / 1024:.0f} KB · مستخدمين: {users} · طلبات: {orders} · فحص السلامة: {check}")
    print(f"  ملفات في النسخة: {len(names)} (قاعدة البيانات + المفاتيح + الصور)")
    if old:
        print(f"  اتمسح {len(old)} نسخة قديمة (محتفظ بآخر {a.keep}).")


if __name__ == "__main__":
    main()
