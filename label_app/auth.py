"""版号管理认证：PBKDF2 密码、7 天会话、失败锁定。"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from pathlib import Path

from itsdangerous import BadSignature, URLSafeSerializer

from admin.db import db

SESSION_SECONDS = 7 * 24 * 3600
COOKIE_NAME = 'boyan_labels'
SECRET_FILE = Path(__file__).resolve().parent.parent / 'admin' / 'data' / '.labels_secret'
MAX_FAILURES = 5
LOCK_SECONDS = 600


def _load_secret() -> str:
    if SECRET_FILE.exists():
        return SECRET_FILE.read_text(encoding='utf-8').strip()
    SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
    secret = secrets.token_hex(32)
    SECRET_FILE.write_text(secret, encoding='utf-8')
    return secret


_serializer = URLSafeSerializer(_load_secret(), salt='boyan-labels-session')


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, 200_000)
    return f'pbkdf2_sha256${salt.hex()}${digest.hex()}'


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, salt_hex, digest_hex = stored.split('$')
        if algo != 'pbkdf2_sha256':
            return False
        digest = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), bytes.fromhex(salt_hex), 200_000)
        return hmac.compare_digest(digest.hex(), digest_hex)
    except (ValueError, AttributeError):
        return False


def issue_token(username: str, now: float | None = None) -> str:
    base = time.time() if now is None else now
    return _serializer.dumps({'u': username, 'exp': int(base + SESSION_SECONDS)})


def read_token(token: str, now: float | None = None) -> str | None:
    try:
        data = _serializer.loads(token)
    except (BadSignature, ValueError, TypeError):
        return None
    current = time.time() if now is None else now
    if int(data.get('exp', 0)) <= int(current):
        return None
    username = data.get('u')
    if not username:
        return None
    with db() as conn:
        row = conn.execute('SELECT active FROM lc_account WHERE username = ?', (username,)).fetchone()
    if not row or not int(row['active']):
        return None
    return str(username)
