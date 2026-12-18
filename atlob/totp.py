"""مصادقة ثنائية (TOTP / RFC 6238) بالمكتبة القياسية فقط — تشتغل مع Google Authenticator وأي تطبيق مشابه."""
import base64
import hashlib
import hmac
import secrets
import struct
import time


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _code(secret: str, step: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    mac = hmac.new(key, struct.pack(">Q", step), hashlib.sha1).digest()
    o = mac[-1] & 15
    return f"{(struct.unpack('>I', mac[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}"


def verify(secret: str, code: str, last_step: int = 0):
    """يرجّع رقم الـ step لو الكود صح وماتستخدمش قبل كده، غير كده None."""
    code = (code or "").strip().replace(" ", "")
    if not (code.isdigit() and len(code) == 6):
        return None
    now = int(time.time() // 30)
    for step in (now, now - 1, now + 1):
        if step > last_step and hmac.compare_digest(_code(secret, step), code):
            return step
    return None


def uri(secret: str, account: str) -> str:
    return f"otpauth://totp/AtlobElqantara:{account}?secret={secret}&issuer=AtlobElqantara&digits=6&period=30"
