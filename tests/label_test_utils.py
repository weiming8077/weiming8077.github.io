"""版号管理测试的清理工具：删除测试期间产生的账号、印刷厂、版号与图片。"""
from __future__ import annotations

import shutil

from admin.db import db
from label_app.images import IMAGE_ROOT


def cleanup() -> None:
    with db() as conn:
        conn.execute("DELETE FROM lc_audit")
        conn.execute("DELETE FROM lc_order")
        conn.execute("DELETE FROM lc_label_image")
        conn.execute("DELETE FROM lc_label WHERE code LIKE 'BZ-%'")
        conn.execute("DELETE FROM lc_account WHERE username LIKE 'test_%' OR username LIKE 'pu_%' OR username LIKE 'bad_%'")
        conn.execute("DELETE FROM printer")
    if IMAGE_ROOT.exists():
        shutil.rmtree(IMAGE_ROOT, ignore_errors=True)
