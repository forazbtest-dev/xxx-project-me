class InsufficientFunds(Exception):
    pass


def apply(db, user_id: int, delta: int, kind: str, ref=None, note: str = "") -> int:
    """يغيّر رصيد مستخدم ويسجّل الحركة. لازم تتنادى جوه tx(). الرصيد مش ممكن ينزل تحت صفر."""
    cur = db.execute(
        "UPDATE users SET balance = balance + ? WHERE id = ? AND balance + ? >= 0",
        (delta, user_id, delta),
    )
    if cur.rowcount != 1:
        raise InsufficientFunds()
    bal = db.execute("SELECT balance FROM users WHERE id = ?", (user_id,)).fetchone()[0]
    db.execute(
        "INSERT INTO wallet_tx (user_id, kind, amount, balance_after, ref, note) VALUES (?,?,?,?,?,?)",
        (user_id, kind, delta, bal, None if ref is None else str(ref), note),
    )
    return bal
