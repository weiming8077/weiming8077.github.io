"""版号管理数据表（独立于现有业务表，仅新增，不修改任何既有表）。"""
from __future__ import annotations

import sqlite3
import unicodedata
from pathlib import Path

from admin.db import db

SCHEMA = """
CREATE TABLE IF NOT EXISTS printer (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS lc_account (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin','editor','printer','sales')),
    printer_id INTEGER REFERENCES printer(id),
    active INTEGER NOT NULL DEFAULT 1,
    failed_count INTEGER NOT NULL DEFAULT 0,
    locked_until REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS lc_label (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    code_norm TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL DEFAULT '',
    plate_date TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','void')),
    note TEXT NOT NULL DEFAULT '',
    short_code TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS lc_label_image (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label_id INTEGER NOT NULL REFERENCES lc_label(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    thumb_path TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'front',
    width INTEGER NOT NULL DEFAULT 0,
    height INTEGER NOT NULL DEFAULT 0,
    ocr_status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS lc_order (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    label_id INTEGER NOT NULL REFERENCES lc_label(id) ON DELETE CASCADE,
    order_date TEXT NOT NULL DEFAULT '',
    quantity INTEGER NOT NULL DEFAULT 0,
    printer_id INTEGER NOT NULL REFERENCES printer(id),
    arrived INTEGER NOT NULL DEFAULT 0,
    arrived_at TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

CREATE TABLE IF NOT EXISTS lc_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    target_type TEXT NOT NULL,
    target_id INTEGER NOT NULL DEFAULT 0,
    before TEXT NOT NULL DEFAULT '',
    after TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
"""

INDEXES = """
CREATE INDEX IF NOT EXISTS idx_lc_label_short ON lc_label(short_code);
CREATE INDEX IF NOT EXISTS idx_lc_order_label ON lc_order(label_id);
CREATE INDEX IF NOT EXISTS idx_lc_order_printer ON lc_order(printer_id);
"""


def _migrate_account_roles(conn: sqlite3.Connection) -> None:
    """旧库通过整表复制扩展角色约束，保留账号 ID、密码和锁定状态。"""
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'lc_account'"
    ).fetchone()
    if not row or "'sales'" in row['sql']:
        return
    conn.execute('BEGIN IMMEDIATE')
    conn.execute("""
        CREATE TABLE lc_account_sales_migration (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('admin','editor','printer','sales')),
            printer_id INTEGER REFERENCES printer(id),
            active INTEGER NOT NULL DEFAULT 1,
            failed_count INTEGER NOT NULL DEFAULT 0,
            locked_until REAL NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
        )
    """)
    conn.execute("""
        INSERT INTO lc_account_sales_migration
            (id, username, password_hash, role, printer_id, active, failed_count, locked_until, created_at)
        SELECT id, username, password_hash, role, printer_id, active, failed_count, locked_until, created_at
        FROM lc_account
    """)
    conn.execute('DROP TABLE lc_account')
    conn.execute('ALTER TABLE lc_account_sales_migration RENAME TO lc_account')


def init_tables() -> None:
    with db() as conn:
        conn.executescript(SCHEMA)
        conn.executescript(INDEXES)
        _migrate_account_roles(conn)


def normalize_code(code: str) -> str:
    """版号规范化：全角转半角、去首尾空白、压缩中间空白、统一大写。"""
    text = unicodedata.normalize('NFKC', str(code or ''))
    return ' '.join(text.split()).upper()


def create_printer(name: str, note: str = '') -> int:
    with db() as conn:
        cursor = conn.execute('INSERT INTO printer (name, note) VALUES (?, ?)', (name.strip(), note))
        return int(cursor.lastrowid)


def find_printer_by_name(name: str) -> dict | None:
    with db() as conn:
        row = conn.execute('SELECT * FROM printer WHERE name = ?', (name.strip(),)).fetchone()
    return dict(row) if row else None


def list_printers() -> list[dict]:
    with db() as conn:
        rows = conn.execute('SELECT * FROM printer ORDER BY name').fetchall()
    return [dict(row) for row in rows]


def create_account(username: str, password: str, role: str, printer_id: int | None = None) -> int:
    from .auth import hash_password

    with db() as conn:
        cursor = conn.execute(
            'INSERT INTO lc_account (username, password_hash, role, printer_id) VALUES (?, ?, ?, ?)',
            (username.strip(), hash_password(password), role, printer_id),
        )
        return int(cursor.lastrowid)


def get_account(username: str) -> dict | None:
    with db() as conn:
        row = conn.execute('SELECT * FROM lc_account WHERE username = ?', (username.strip(),)).fetchone()
    return dict(row) if row else None


def is_locked(username: str) -> bool:
    account = get_account(username)
    if not account:
        return False
    return float(account['locked_until'] or 0) > __import__('time').time()


def register_failure(username: str) -> None:
    import time

    account = get_account(username)
    if not account:
        return
    failed = int(account['failed_count'] or 0) + 1
    locked_until = time.time() + 600 if failed >= 5 else float(account['locked_until'] or 0)
    with db() as conn:
        conn.execute(
            'UPDATE lc_account SET failed_count = ?, locked_until = ? WHERE username = ?',
            (0 if failed >= 5 else failed, locked_until, username),
        )


def clear_failures(username: str) -> None:
    with db() as conn:
        conn.execute(
            'UPDATE lc_account SET failed_count = 0, locked_until = 0 WHERE username = ?', (username,)
        )


def audit(account: str, action: str, target_type: str, target_id: int, before: str = '', after: str = '') -> None:
    with db() as conn:
        conn.execute(
            'INSERT INTO lc_audit (account, action, target_type, target_id, before, after) VALUES (?, ?, ?, ?, ?, ?)',
            (account, action, target_type, target_id, before, after),
        )


def ensure_demo_admin(password: str = 'labels123') -> None:
    """首次使用时若无任何版号账号，创建默认管理员（可用 --password 修改）。"""
    with db() as conn:
        row = conn.execute('SELECT COUNT(*) AS n FROM lc_account').fetchone()
        if row['n'] == 0:
            conn.execute(
                'INSERT INTO lc_account (username, password_hash, role) VALUES (?, ?, ?)',
                ('admin', __import__('label_app.auth', fromlist=['hash_password']).hash_password(password), 'admin'),
            )
