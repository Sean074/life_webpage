import os
import secrets
import sqlite3
import warnings
from pathlib import Path
from typing import Optional

import bcrypt
import pyotp
from fastapi import Depends, Form, HTTPException, Request, Response
from itsdangerous import BadSignature, SignatureExpired, TimestampSigner

DB_PATH = Path(__file__).parent.parent / "data" / "app.db"
COOKIE_NAME = "session"
SESSION_MAX_AGE = 60 * 60 * 24 * 7  # 7 days
STAY_MAX_AGE = 60 * 60 * 24 * 90  # 90 days, "Stay logged in on this device"
_STAY_MARK = "stay"


_DEFAULT_SECRET = "dev-secret-change-me"


def _secret_key() -> str:
    # An empty value (e.g. a copied .env.example) counts as unset.
    return os.environ.get("SECRET_KEY") or _DEFAULT_SECRET


def check_secret_key() -> None:
    """Called once at startup. Production (HTTPS_ONLY=true) must never run on the dev secret."""
    if _secret_key() != _DEFAULT_SECRET:
        return
    if os.environ.get("HTTPS_ONLY", "false").lower() == "true":
        raise RuntimeError(
            "SECRET_KEY is unset or still the dev default; refusing to start with HTTPS_ONLY=true. "
            "Set SECRET_KEY in the Dokploy Environment tab."
        )
    warnings.warn("SECRET_KEY is unset — using the insecure dev default", stacklevel=2)


def _signer() -> TimestampSigner:
    return TimestampSigner(_secret_key())


def _connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


def verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode(), hashed.encode())


def create_session(response: Response, user_id: int, session_version: int, stay: bool = False) -> None:
    """Set the session cookie. The signed value says whether it is a long session, so the
    server enforces the right limit whatever the browser does with the cookie's own expiry."""
    value = f"{user_id}:{session_version}" + (f":{_STAY_MARK}" if stay else "")
    token = _signer().sign(value).decode()
    secure = os.environ.get("HTTPS_ONLY", "false").lower() == "true"
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=STAY_MAX_AGE if stay else SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=secure,
    )


def clear_session(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME)


def _read_session(request: Request) -> Optional[tuple]:
    """(user_id, session_version, stay) from a validly signed, unexpired cookie, else None."""
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        return None
    try:
        parts = _signer().unsign(token, max_age=STAY_MAX_AGE).decode().split(":")
        stay = len(parts) == 3 and parts[2] == _STAY_MARK
        if not stay:
            if len(parts) != 2:
                return None
            _signer().unsign(token, max_age=SESSION_MAX_AGE)
        return int(parts[0]), int(parts[1]), stay
    except (BadSignature, SignatureExpired, ValueError):
        return None


def is_stay_session(request: Request) -> bool:
    session = _read_session(request)
    return bool(session and session[2])


def verify_totp(secret: str, code: str) -> bool:
    """Accept the current code and the ones just before and after it (30 seconds each way)."""
    return pyotp.TOTP(secret).verify(code.strip(), valid_window=1)


def get_current_user(request: Request) -> Optional[dict]:
    session = _read_session(request)
    if not session:
        return None
    user_id, session_version, _ = session

    conn = _connect()
    try:
        row = conn.execute(
            "SELECT id, username, role, session_version FROM users WHERE id = ?",
            (user_id,),
        ).fetchone()
    finally:
        conn.close()

    if not row or row["session_version"] != session_version:
        return None
    return {"id": row["id"], "username": row["username"], "role": row["role"]}


def require_auth(request: Request) -> dict:
    user = get_current_user(request)
    if not user:
        raise HTTPException(
            status_code=307,
            detail="Not authenticated",
            headers={"Location": "/login"},
        )
    return user


def require_admin(user: dict = Depends(require_auth)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Admin access required")
    return user


PENDING_2FA_COOKIE = "pending_2fa"
PENDING_2FA_MAX_AGE = 300  # 5 minutes


def create_pending_2fa(response: Response, user_id: int) -> None:
    token = _signer().sign(f"2fa:{user_id}").decode()
    secure = os.environ.get("HTTPS_ONLY", "false").lower() == "true"
    response.set_cookie(
        PENDING_2FA_COOKIE,
        token,
        max_age=PENDING_2FA_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=secure,
    )


def verify_pending_2fa(request: Request) -> Optional[int]:
    token = request.cookies.get(PENDING_2FA_COOKIE)
    if not token:
        return None
    try:
        data = _signer().unsign(token, max_age=PENDING_2FA_MAX_AGE).decode()
        if not data.startswith("2fa:"):
            return None
        return int(data[4:])
    except (BadSignature, SignatureExpired, ValueError):
        return None


CSRF_COOKIE_NAME = "csrf_token"
_CSRF_COOKIE_KWARGS: dict = {"httponly": False, "samesite": "lax"}


def verify_csrf(request: Request, csrf_token: str = Form(...)) -> None:
    cookie_token = request.cookies.get(CSRF_COOKIE_NAME, "")
    if not secrets.compare_digest(csrf_token, cookie_token):
        raise HTTPException(status_code=400, detail="Invalid CSRF token")


BACKUP_CODE_COUNT = 8


def _normalize_backup_code(submitted: str) -> str:
    return submitted.strip().replace("-", "").replace(" ", "").lower()


def generate_backup_codes(count: int = BACKUP_CODE_COUNT) -> list[str]:
    return [f"{secrets.token_hex(5)[:5]}-{secrets.token_hex(5)[:5]}" for _ in range(count)]


def hash_backup_code(code: str) -> str:
    return bcrypt.hashpw(_normalize_backup_code(code).encode(), bcrypt.gensalt()).decode()


def verify_backup_code(submitted: str, hashed: str) -> bool:
    return bcrypt.checkpw(_normalize_backup_code(submitted).encode(), hashed.encode())
