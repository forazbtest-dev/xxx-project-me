import sqlite3
from contextlib import contextmanager
from pathlib import Path

from flask import current_app, g


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        con = sqlite3.connect(current_app.config["DATABASE"], timeout=15, isolation_level=None)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA busy_timeout=15000")
        con.execute("PRAGMA synchronous=NORMAL")
        con.execute("PRAGMA cache_size=-16000")      # 16MB كاش للصفحات
        con.execute("PRAGMA temp_store=MEMORY")
        con.execute("PRAGMA mmap_size=134217728")    # قراءة أسرع من الملف
        g.db = con
    return g.db


def close_db(_exc=None):
    con = g.pop("db", None)
    if con is not None:
        con.close()


@contextmanager
def tx(db):
    """معاملة ذرّية: يا كل العمليات تتنفذ يا ولا واحدة."""
    db.execute("BEGIN IMMEDIATE")
    try:
        yield db
    except BaseException:
        db.execute("ROLLBACK")
        raise
    else:
        db.execute("COMMIT")


def _allow_new_store_types(path):
    """قواعد البيانات القديمة فيها CHECK على أنواع المتجر؛ SQLite مابيعدّلهوش بـ ALTER فبنعدّل نص التعريف نفسه
    (توسيع القيم المسموحة بس، من غير ما نلمس أي بيانات) بالطريقة الرسمية writable_schema."""
    con = sqlite3.connect(path)
    try:
        row = con.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
        if not row or "'other'" in row[0]:
            return
        new = row[0].replace("IN ('restaurant','pharmacy','market')", "IN ('restaurant','pharmacy','market','cafe','other')")
        if new == row[0]:
            return
        ver = con.execute("PRAGMA schema_version").fetchone()[0]
        con.execute("PRAGMA writable_schema=ON")
        con.execute("UPDATE sqlite_master SET sql=? WHERE type='table' AND name='users'", (new,))
        con.execute(f"PRAGMA schema_version={ver + 1}")
        con.execute("PRAGMA writable_schema=OFF")
        con.commit()
        if con.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("integrity_check failed after relaxing users.store_type CHECK")
    finally:
        con.close()


def init_db(app):
    schema = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")
    con = sqlite3.connect(app.config["DATABASE"])
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(schema)
    con.commit()
    con.close()
    _allow_new_store_types(app.config["DATABASE"])
    con = sqlite3.connect(app.config["DATABASE"])
    cols = {r[1] for r in con.execute("PRAGMA table_info(users)")}
    for col, ddl in (("totp_secret", "TEXT"), ("totp_last", "INTEGER NOT NULL DEFAULT 0"), ("profile_image", "TEXT")):
        if col not in cols:  # ترقية قواعد البيانات القديمة
            con.execute(f"ALTER TABLE users ADD COLUMN {col} {ddl}")
    # المتجر الجديد بيقدّم طلب للأدمن (pending) ولا يدخل إلا بعد الموافقة؛ الحسابات القديمة تفضل approved
    for col, ddl in (("approval", "TEXT NOT NULL DEFAULT 'approved'"), ("terms_at", "TEXT"), ("featured", "INTEGER NOT NULL DEFAULT 0"), ("service_name", "TEXT NOT NULL DEFAULT ''"),
                     ("suspended_until", "TEXT"), ("ban_reason", "TEXT NOT NULL DEFAULT ''"), ("banned", "INTEGER NOT NULL DEFAULT 0"),
                     ("last_seen", "INTEGER NOT NULL DEFAULT 0"), ("sess_ver", "INTEGER NOT NULL DEFAULT 0")):
        if col not in cols:
            con.execute(f"ALTER TABLE users ADD COLUMN {col} {ddl}")
    # التوصيل: المطعم بيحدد هل بيوصّل وقيمة التوصيل، والعميل بيختار استلام أو توصيل لكل طلب
    for col, ddl in (("delivers", "INTEGER NOT NULL DEFAULT 1"), ("delivery_fee", "INTEGER NOT NULL DEFAULT 0")):
        if col not in cols:
            con.execute(f"ALTER TABLE users ADD COLUMN {col} {ddl}")
    ocols = {r[1] for r in con.execute("PRAGMA table_info(orders)")}
    for col, ddl in (("fulfillment", "TEXT NOT NULL DEFAULT 'delivery'"), ("delivery_fee", "INTEGER NOT NULL DEFAULT 0")):
        if col not in ocols:
            con.execute(f"ALTER TABLE orders ADD COLUMN {col} {ddl}")
    pcols = {r[1] for r in con.execute("PRAGMA table_info(push_subs)")}
    if pcols and "logged_out" not in pcols:   # جهاز عمل تسجيل خروج: مابيستقبلش إشعارات عادية (لكن لينك استعادة كلمة السر بيوصله)
        con.execute("ALTER TABLE push_subs ADD COLUMN logged_out INTEGER NOT NULL DEFAULT 0")
    wcols = {r[1] for r in con.execute("PRAGMA table_info(withdrawals)")}
    if "balance_before" not in wcols:   # رصيد المتجر لحظة طلب السحب (قبل حجز المبلغ)
        con.execute("ALTER TABLE withdrawals ADD COLUMN balance_before INTEGER")
    tcols = {r[1] for r in con.execute("PRAGMA table_info(topups)")}
    if "from_number" not in tcols:   # الرقم/الحساب اللي اتحوّل منه
        con.execute("ALTER TABLE topups ADD COLUMN from_number TEXT NOT NULL DEFAULT ''")
    ccols = {r[1] for r in con.execute("PRAGMA table_info(complaints)")}
    if "order_id" not in ccols:  # الشكوى مربوطة بطلب
        con.execute("ALTER TABLE complaints ADD COLUMN order_id INTEGER REFERENCES orders(id)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_users_approval ON users(role, approval)")
    # إحصائيات وصول الرسائل: كام جهاز استلم فعلاً، وكام اتفتحت
    for tbl in ("broadcasts", "releases"):
        have = {r[1] for r in con.execute(f"PRAGMA table_info({tbl})")}
        for col in ("push_users", "push_ok", "push_fail"):
            if col not in have:
                con.execute(f"ALTER TABLE {tbl} ADD COLUMN {col} INTEGER NOT NULL DEFAULT 0")
    if "ref" not in {r[1] for r in con.execute("PRAGMA table_info(notifications)")}:
        con.execute("ALTER TABLE notifications ADD COLUMN ref INTEGER")
    con.execute("CREATE INDEX IF NOT EXISTS idx_notif_ref ON notifications(kind, ref) WHERE ref IS NOT NULL")
    con.execute("CREATE INDEX IF NOT EXISTS idx_users_seen ON users(last_seen) WHERE last_seen > 0")
    con.execute("CREATE INDEX IF NOT EXISTS idx_users_susp ON users(suspended_until) WHERE suspended_until IS NOT NULL")
    con.execute("CREATE INDEX IF NOT EXISTS idx_topups_from ON topups(from_number)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_wd_account ON withdrawals(account)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_users_featured ON users(featured, role, is_active)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_order_msgs_sender ON order_messages(order_id, sender_id)")
    con.commit()
    con.execute("PRAGMA optimize")  # يحدّث إحصائيات الفهارس
    con.close()
