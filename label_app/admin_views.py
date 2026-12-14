"""版号管理后台页面：账号/印刷厂维护、版号反查、未交货明细导出。"""
from __future__ import annotations

import io
from html import escape

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse

from admin import auth as admin_auth
from admin.db import db

from . import schema

router = APIRouter(prefix='/labels-admin')

PAGE = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>版号管理 · 后台</title>
<style>
body{{font:14px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;background:#f6f8fa;color:#0f172a}}
header{{background:#0d7e9e;color:#fff;padding:14px 20px;display:flex;gap:16px;align-items:center}}
header a{{color:#fff;text-decoration:none;font-size:13px;opacity:.9}}
main{{max-width:1080px;margin:18px auto;padding:0 16px;display:grid;gap:16px}}
section{{background:#fff;border:1px solid #e6ebef;border-radius:10px;padding:14px 16px}}
h2{{font-size:15px;margin:0 0 10px}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th,td{{text-align:left;padding:6px 8px;border-bottom:1px solid #eef2f6}}
input,select{{padding:6px 8px;border:1px solid #d7dee5;border-radius:6px;font-size:13px}}
button{{padding:7px 14px;border:0;border-radius:999px;background:#f5c451;font-weight:600;cursor:pointer}}
form{{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-top:8px}}
.muted{{color:#64748b;font-size:12px}}
</style></head><body>
<header><strong>版号管理</strong><a href="/dashboard">返回后台</a><a href="/labels-admin">刷新</a>
<a href="/labels-admin/backlog.xlsx">导出未交货明细</a></header>
<main>{content}</main></body></html>"""


def _admin_user(request: Request) -> str:
    token = request.cookies.get(admin_auth.COOKIE_NAME, '')
    user = admin_auth.verify_session(token) if token else None
    if not user:
        raise HTTPException(status_code=303, headers={'Location': '/login'})
    return user


def _page(content: str) -> HTMLResponse:
    return HTMLResponse(PAGE.format(content=content))


@router.get('', response_class=HTMLResponse)
def dashboard(request: Request):
    _admin_user(request)
    with db() as conn:
        labels = conn.execute('SELECT * FROM lc_label ORDER BY id DESC LIMIT 200').fetchall()
        accounts = conn.execute('SELECT * FROM lc_account ORDER BY id').fetchall()
        printers = conn.execute('SELECT * FROM printer ORDER BY name').fetchall()
        pending = conn.execute(
            'SELECT o.*, l.code FROM lc_order o JOIN lc_label l ON l.id = o.label_id '
            'WHERE o.arrived = 0 ORDER BY o.order_date'
        ).fetchall()

    printer_rows = ''.join(
        f'<tr><td>{escape(row["name"])}</td><td class="muted">{escape(row["note"] or "")}</td></tr>'
        for row in printers
    )
    account_rows = ''.join(
        f'<tr><td>{escape(row["username"])}</td><td>{escape(row["role"])}</td>'
        f'<td>{row["printer_id"] or ""}</td><td>{"启用" if row["active"] else "停用"}</td></tr>'
        for row in accounts
    )
    label_rows = ''.join(
        f'<tr><td>{escape(row["code"])}</td><td>{escape(row["name"] or "")}</td>'
        f'<td>{escape(row["short_code"] or "")}</td><td>{escape(row["status"])}</td>'
        f'<td>{escape(row["plate_date"] or "")}</td>'
        f'<td><form method="post" action="/labels-admin/label/{row["id"]}/void">'
        f'<button type="submit">作废</button></form></td></tr>'
        for row in labels
    )
    pending_rows = ''.join(
        f'<tr><td>{escape(row["code"])}</td><td>{row["quantity"]}</td>'
        f'<td>{escape(row["order_date"] or "")}</td><td>{row["printer_id"]}</td></tr>'
        for row in pending
    )
    printer_options = ''.join(
        f'<option value="{row["id"]}">{escape(row["name"])}</option>' for row in printers
    )

    content = f"""
<section><h2>未交货明细（{len(pending)} 条）</h2>
<table><tr><th>版号</th><th>数量</th><th>下单日期</th><th>印刷厂ID</th></tr>{pending_rows or '<tr><td colspan=4 class=muted>无</td></tr>'}</table>
</section>
<section><h2>版号（最近 200 条）</h2>
<table><tr><th>版号</th><th>标签名称</th><th>二维码</th><th>状态</th><th>制版日期</th><th></th></tr>{label_rows or '<tr><td colspan=6 class=muted>暂无</td></tr>'}</table>
<form method="get" action="/labels-admin/query"><input name="code" placeholder="按版号反查二维码" required><button type="submit">查询</button></form>
</section>
<section><h2>印刷厂</h2>
<table><tr><th>名称</th><th>备注</th></tr>{printer_rows or '<tr><td colspan=2 class=muted>暂无</td></tr>'}</table>
<form method="post" action="/labels-admin/printers"><input name="name" placeholder="印刷厂名称" required><input name="note" placeholder="备注"><button type="submit">新增</button></form>
</section>
<section><h2>账号</h2>
<table><tr><th>账号</th><th>角色</th><th>印刷厂ID</th><th>状态</th></tr>{account_rows}</table>
<form method="post" action="/labels-admin/accounts">
<input name="username" placeholder="账号" required><input name="password" type="password" placeholder="初始密码" required>
<select name="role"><option value="editor">公司编辑</option><option value="admin">管理员</option><option value="printer">印刷厂</option><option value="sales">业务</option></select>
<select name="printer_id"><option value="">不绑定</option>{printer_options}</select>
<button type="submit">创建账号</button></form>
<p class="muted">印刷厂账号必须绑定印刷厂；该类账号仅可查看自家订单。</p>
</section>"""
    return _page(content)


@router.post('/printers')
def add_printer(request: Request, name: str = Form(...), note: str = Form('')):
    _admin_user(request)
    if schema.find_printer_by_name(name):
        raise HTTPException(status_code=409, detail='印刷厂已存在')
    schema.create_printer(name, note)
    return RedirectResponse('/labels-admin', status_code=303)


@router.post('/accounts')
def add_account(
    request: Request,
    username: str = Form(...),
    password: str = Form(...),
    role: str = Form('editor'),
    printer_id: str = Form(''),
):
    _admin_user(request)
    if role not in ('admin', 'editor', 'printer', 'sales'):
        raise HTTPException(status_code=422, detail='角色不合法')
    bound = int(printer_id) if printer_id else None
    if role == 'printer' and not bound:
        raise HTTPException(status_code=422, detail='印刷厂账号必须绑定印刷厂')
    if role == 'sales' and bound:
        raise HTTPException(status_code=422, detail='业务账号不能绑定印刷厂')
    if schema.get_account(username):
        raise HTTPException(status_code=409, detail='账号已存在')
    schema.create_account(username, password, role, bound)
    return RedirectResponse('/labels-admin', status_code=303)


@router.post('/label/{label_id}/void')
def void_label(label_id: int, request: Request):
    user = _admin_user(request)
    with db() as conn:
        row = conn.execute('SELECT * FROM lc_label WHERE id = ?', (label_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail='版号不存在')
        conn.execute("UPDATE lc_label SET status = 'void', updated_at = datetime('now','localtime') WHERE id = ?", (label_id,))
    schema.audit(user, 'label.void', 'label', label_id, row['status'], 'void')
    return RedirectResponse('/labels-admin', status_code=303)


@router.get('/query', response_class=HTMLResponse)
def query(request: Request, code: str = ''):
    _admin_user(request)
    normalized = schema.normalize_code(code)
    with db() as conn:
        row = conn.execute('SELECT * FROM lc_label WHERE code_norm = ?', (normalized,)).fetchone()
        orders = []
        if row:
            orders = conn.execute(
                'SELECT o.*, p.name AS printer_name FROM lc_order o JOIN printer p ON p.id = o.printer_id '
                'WHERE o.label_id = ? ORDER BY o.id DESC',
                (row['id'],),
            ).fetchall()
    if not row:
        return _page(f'<section><h2>未找到版号 {escape(code)}</h2><a href="/labels-admin">返回</a></section>')
    order_rows = ''.join(
        f'<tr><td>{escape(o["printer_name"])}</td><td>{o["quantity"]}</td>'
        f'<td>{escape(o["order_date"] or "")}</td><td>{"已到货 " + escape(o["arrived_at"] or "") if o["arrived"] else "未到货"}</td></tr>'
        for o in orders
    )
    content = f"""<section><h2>{escape(row['code'])}</h2>
<p>标签名称：{escape(row['name'] or '—')}</p>
<p>对应二维码：{escape(row['short_code'] or '—')}</p>
<p>状态：{escape(row['status'])} · 制版日期：{escape(row['plate_date'] or '—')}</p>
<table><tr><th>印刷厂</th><th>数量</th><th>下单日期</th><th>状态</th></tr>{order_rows or '<tr><td colspan=4 class=muted>无订单</td></tr>'}</table>
</section>"""
    return _page(content)


@router.get('/backlog.xlsx')
def backlog_xlsx(request: Request):
    _admin_user(request)
    from openpyxl import Workbook

    with db() as conn:
        rows = conn.execute(
            'SELECT l.code, l.name, o.quantity, o.order_date, p.name AS printer_name '
            'FROM lc_order o JOIN lc_label l ON l.id = o.label_id JOIN printer p ON p.id = o.printer_id '
            'WHERE o.arrived = 0 ORDER BY p.name, o.order_date'
        ).fetchall()

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = '未交货明细'
    sheet.append(['印刷厂', '版号', '标签名称', '数量', '下单日期'])
    for row in rows:
        sheet.append([row['printer_name'], row['code'], row['name'], row['quantity'], row['order_date']])
    buffer = io.BytesIO()
    workbook.save(buffer)
    buffer.seek(0)
    return StreamingResponse(
        buffer,
        media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        headers={'Content-Disposition': 'attachment; filename="label-backlog.xlsx"'},
    )
