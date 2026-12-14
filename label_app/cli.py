"""版号管理命令行：初始化账号、维护印刷厂。

用法：
    python -m label_app.cli init-admin --password 你的密码
    python -m label_app.cli add-printer --name "XX 印刷厂"
    python -m label_app.cli add-account --username x --password y --role printer --printer-id 1
    python -m label_app.cli list
    python -m label_app.cli reset-password --username admin --password 新密码
"""
from __future__ import annotations

import argparse

from . import auth, schema


def cmd_init_admin(args) -> int:
    schema.init_tables()
    if schema.get_account('admin'):
        print('管理员账号 admin 已存在，如需改密请用 reset-password')
        return 0
    schema.create_account('admin', args.password, 'admin')
    print('已创建管理员账号：admin')
    return 0


def cmd_add_printer(args) -> int:
    schema.init_tables()
    if schema.find_printer_by_name(args.name):
        print('印刷厂已存在：', args.name)
        return 1
    printer_id = schema.create_printer(args.name, args.note)
    print('已创建印刷厂：', args.name, ' ID =', printer_id)
    return 0


def cmd_add_account(args) -> int:
    schema.init_tables()
    if schema.get_account(args.username):
        print('账号已存在：', args.username)
        return 1
    if args.role == 'printer' and not args.printer_id:
        print('印刷厂账号必须指定 --printer-id')
        return 1
    if args.role == 'sales' and args.printer_id:
        print('业务账号不能指定 --printer-id')
        return 1
    schema.create_account(args.username, args.password, args.role, args.printer_id)
    print('已创建账号：', args.username, '角色：', args.role)
    return 0


def cmd_reset_password(args) -> int:
    schema.init_tables()
    account = schema.get_account(args.username)
    if not account:
        print('账号不存在：', args.username)
        return 1
    from admin.db import db

    with db() as conn:
        conn.execute(
            'UPDATE lc_account SET password_hash = ?, failed_count = 0, locked_until = 0 WHERE username = ?',
            (auth.hash_password(args.password), args.username),
        )
    print('已重置密码：', args.username)
    return 0


def cmd_list(args) -> int:
    schema.init_tables()
    printers = {row['id']: row['name'] for row in schema.list_printers()}
    from admin.db import db

    with db() as conn:
        rows = conn.execute('SELECT * FROM lc_account ORDER BY id').fetchall()
        total = conn.execute('SELECT COUNT(*) AS n FROM lc_label').fetchone()['n']
    print('账号数：', len(rows), ' 版号数：', total)
    for row in rows:
        bound = printers.get(row['printer_id'], '-')
        print(f"  {row['username']:<16} {row['role']:<8} {bound}")
    for printer_id, name in printers.items():
        print(f'  印刷厂 {printer_id}: {name}')
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog='label_app.cli', description='版号管理命令行')
    sub = parser.add_subparsers(dest='command', required=True)

    p = sub.add_parser('init-admin', help='创建默认管理员')
    p.add_argument('--password', required=True)
    p.set_defaults(func=cmd_init_admin)

    p = sub.add_parser('add-printer', help='新增印刷厂')
    p.add_argument('--name', required=True)
    p.add_argument('--note', default='')
    p.set_defaults(func=cmd_add_printer)

    p = sub.add_parser('add-account', help='新增账号')
    p.add_argument('--username', required=True)
    p.add_argument('--password', required=True)
    p.add_argument('--role', choices=['admin', 'editor', 'printer', 'sales'], default='editor')
    p.add_argument('--printer-id', type=int, default=None)
    p.set_defaults(func=cmd_add_account)

    p = sub.add_parser('reset-password', help='重置密码')
    p.add_argument('--username', required=True)
    p.add_argument('--password', required=True)
    p.set_defaults(func=cmd_reset_password)

    p = sub.add_parser('list', help='查看账号与印刷厂')
    p.set_defaults(func=cmd_list)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == '__main__':
    raise SystemExit(main())
