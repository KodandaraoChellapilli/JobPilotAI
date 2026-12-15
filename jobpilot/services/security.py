"""Password hashing (PBKDF2) and signed expiring bearer tokens - standard library only."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import time


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 200_000)
    return f"pbkdf2${base64.b64encode(salt).decode()}${base64.b64encode(dk).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt_b, dk_b = stored.split("$")
        dk = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt_b), 200_000)
        return hmac.compare_digest(dk, base64.b64decode(dk_b))
    except Exception:
        return False


def make_token(user_id: int, secret: str, ttl: int) -> str:
    payload = f"{user_id}.{int(time.time()) + ttl}"
    sig = hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def read_token(token: str, secret: str) -> int | None:
    """Return user_id for a valid, unexpired token; otherwise None (expired sessions are rejected)."""
    try:
        uid, exp, sig = token.split(".")
        good = hmac.new(secret.encode(), f"{uid}.{exp}".encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, good) or int(exp) < time.time():
            return None
        return int(uid)
    except Exception:
        return None
