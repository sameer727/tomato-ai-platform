from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timezone


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().isoformat()


def current_period() -> str:
    now = utc_now()
    return f"{now.year:04d}-{now.month:02d}"


def generate_api_key(prefix: str = "tmt") -> tuple[str, str, str]:
    """Return (plaintext_key, lookup_id, masked_prefix)."""
    lookup_id = secrets.token_hex(6)
    secret = secrets.token_urlsafe(24)
    plaintext = f"{prefix}_{lookup_id}_{secret}"
    masked = f"{prefix}_{lookup_id}_****"
    return plaintext, lookup_id, masked


def hash_api_key(plaintext: str, pepper: str) -> str:
    return hmac.new(pepper.encode("utf-8"), plaintext.encode("utf-8"), hashlib.sha256).hexdigest()


def verify_api_key_digest(plaintext: str, stored_digest: str, pepper: str) -> bool:
    computed = hash_api_key(plaintext, pepper)
    return hmac.compare_digest(computed, stored_digest)


def create_session_token(subject: str, role: str, secret: str) -> str:
    ts = str(int(utc_now().timestamp()))
    payload = f"{subject}|{role}|{ts}"
    sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}|{sig}"


def verify_session_token(token: str, secret: str, max_age_seconds: int = 86400) -> dict[str, str] | None:
    try:
        subject, role, ts_str, sig = token.split("|", 3)
        ts = int(ts_str)
    except Exception:
        return None
    payload = f"{subject}|{role}|{ts_str}"
    expected = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(sig, expected):
        return None
    if int(utc_now().timestamp()) - ts > max_age_seconds:
        return None
    return {"subject": subject, "role": role}


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
