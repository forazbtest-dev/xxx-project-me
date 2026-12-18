"""إشعارات داخل الموقع. كل الدوال بتتنادى بنفس اتصال قاعدة البيانات (جوه نفس المعاملة)."""

KEEP_PER_USER = 100


def notify(db, user_id, title, body="", url="", kind="info"):
    db.execute("INSERT INTO notifications (user_id, kind, title, body, url) VALUES (?,?,?,?,?)",
               (user_id, kind, title[:120], (body or "")[:200], (url or "")[:200]))
    db.execute("""DELETE FROM notifications WHERE user_id=? AND id <=
                  (SELECT id FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 1 OFFSET ?)""",
               (user_id, user_id, KEEP_PER_USER))


def notify_admins(db, title, body="", url="", kind="admin"):
    for r in db.execute("SELECT id FROM users WHERE role='admin' AND is_active=1").fetchall():
        notify(db, r["id"], title, body, url, kind)
