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
        # 先删账号，否则 lc_account.printer_id 的外键会阻止删除印刷厂
        conn.execute(
            "DELETE FROM lc_account WHERE username LIKE 'test_%' "
            "OR username LIKE 'pu_%' OR username LIKE 'bad_%'"
        )
        # 只删测试自建的印刷厂（厂_xxxx / 固定测试名），且确认已无账号引用，
        # 正式印刷厂（启阳、天亮等）绝不能被测试清理掉。
        conn.execute(
            "DELETE FROM printer WHERE (name GLOB '厂_*' "
            "OR name IN ('查询厂', '待交货厂', '已交货厂')) "
            "AND id NOT IN (SELECT printer_id FROM lc_account WHERE printer_id IS NOT NULL)"
        )
    if IMAGE_ROOT.exists():
        shutil.rmtree(IMAGE_ROOT, ignore_errors=True)
