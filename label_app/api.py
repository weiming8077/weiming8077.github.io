"""版号管理 API：登录、版号、订单，全部按角色在服务端过滤。"""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import auth, schema

router = APIRouter(prefix='/api/labels')

EDITOR_ROLES = ('admin', 'editor')


class LoginBody(BaseModel):
    username: str
    password: str


class LabelBody(BaseModel):
    code: str
    name: str = ''
    plate_date: str = ''
    short_code: str = ''
    note: str = ''


class LabelPatch(BaseModel):
    code: str | None = None
    name: str | None = None
    plate_date: str | None = None
    status: str | None = None
    note: str | None = None


class OrderBody(BaseModel):
    label_id: int
    quantity: int = Field(default=0, ge=0)
    printer_id: int
    order_date: str = ''
    note: str = ''


class OrderPatch(BaseModel):
    arrived: bool | None = None
    arrived_at: str | None = None
    quantity: int | None = Field(default=None, ge=0)
    order_date: str | None = None
    printer_id: int | None = None
    note: str | None = None


class PrinterBody(BaseModel):
    name: str
    note: str = ''


class AccountBody(BaseModel):
    username: str
    password: str
    role: str
    printer_id: int | None = None


def _account(request: Request) -> dict:
    token = request.cookies.get(auth.COOKIE_NAME, '')
    username = auth.read_token(token) if token else None
    if not username:
        raise HTTPException(status_code=401, detail='需要登录')
    account = schema.get_account(username)
    if not account:
        raise HTTPException(status_code=401, detail='账号不存在')
    return account


def _require_editor(request: Request) -> dict:
    account = _account(request)
    if account['role'] not in EDITOR_ROLES:
        raise HTTPException(status_code=403, detail='无权限')
    return account


def _require_admin(request: Request) -> dict:
    account = _account(request)
    if account['role'] != 'admin':
        raise HTTPException(status_code=403, detail='无权限')
    return account


@router.post('/login')
def login(body: LoginBody, response: Response):
    if schema.is_locked(body.username):
        raise HTTPException(status_code=423, detail='账号已锁定，请稍后再试')
    account = schema.get_account(body.username)
    if not account or not int(account['active']) or not auth.verify_password(body.password, account['password_hash']):
        schema.register_failure(body.username)
        raise HTTPException(status_code=401, detail='账号或密码错误')
    schema.clear_failures(body.username)
    token = auth.issue_token(account['username'])
    response.set_cookie(
        auth.COOKIE_NAME,
        token,
        max_age=auth.SESSION_SECONDS,
        httponly=True,
        samesite='lax',
    )
    return {'username': account['username'], 'role': account['role'], 'printer_id': account['printer_id']}


@router.post('/logout')
def logout(response: Response):
    response.delete_cookie(auth.COOKIE_NAME)
    return {'ok': True}


@router.get('/me')
def me(request: Request):
    account = _account(request)
    return {'username': account['username'], 'role': account['role'], 'printer_id': account['printer_id']}


def _label_row(row) -> dict:
    return {
        'id': row['id'],
        'code': row['code'],
        'name': row['name'],
        'plate_date': row['plate_date'],
        'status': row['status'],
        'note': row['note'],
        'short_code': row['short_code'],
        'created_by': row['created_by'],
        'created_at': row['created_at'],
    }


@router.get('')
def list_labels(request: Request, short_code: str = ''):
    account = _account(request)
    from admin.db import db

    query = 'SELECT * FROM lc_label WHERE 1=1'
    params: list = []
    if short_code:
        query += ' AND short_code = ?'
        params.append(short_code)
    if account['role'] == 'printer':
        query += ' AND id IN (SELECT label_id FROM lc_order WHERE printer_id = ?)'
        params.append(account['printer_id'])
    query += ' ORDER BY id DESC'
    with db() as conn:
        rows = conn.execute(query, params).fetchall()
    return {'items': [_label_row(row) for row in rows]}


@router.get('/{label_id}')
def get_label(label_id: int, request: Request):
    account = _account(request)
    from admin.db import db

    with db() as conn:
        row = conn.execute('SELECT * FROM lc_label WHERE id = ?', (label_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail='版号不存在')
        if account['role'] == 'printer':
            owned = conn.execute(
                'SELECT 1 FROM lc_order WHERE label_id = ? AND printer_id = ?',
                (label_id, account['printer_id']),
            ).fetchone()
            if not owned:
                raise HTTPException(status_code=404, detail='版号不存在')
    return _label_row(row)


@router.post('', status_code=201)
def create_label(body: LabelBody, request: Request):
    account = _require_editor(request)
    from admin.db import db

    normalized = schema.normalize_code(body.code)
    if not normalized:
        raise HTTPException(status_code=422, detail='版号不能为空')
    with db() as conn:
        exists = conn.execute('SELECT 1 FROM lc_label WHERE code_norm = ?', (normalized,)).fetchone()
        if exists:
            raise HTTPException(status_code=409, detail='版号已存在')
        cursor = conn.execute(
            'INSERT INTO lc_label (code, code_norm, name, plate_date, short_code, note, created_by)'
            ' VALUES (?, ?, ?, ?, ?, ?, ?)',
            (body.code.strip(), normalized, body.name.strip(), body.plate_date, body.short_code.strip(), body.note, account['username']),
        )
        label_id = int(cursor.lastrowid)
        row = conn.execute('SELECT * FROM lc_label WHERE id = ?', (label_id,)).fetchone()
    schema.audit(account['username'], 'label.create', 'label', label_id, '', json.dumps(_label_row(row), ensure_ascii=False))
    return _label_row(row)


@router.patch('/{label_id}')
def patch_label(label_id: int, body: LabelPatch, request: Request):
    account = _require_editor(request)
    from admin.db import db

    with db() as conn:
        row = conn.execute('SELECT * FROM lc_label WHERE id = ?', (label_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail='版号不存在')
        updates = {
            k: v for k, v in body.dict(exclude_none=True).items()
            if k in {'code', 'name', 'plate_date', 'status', 'note'}
        }
        if 'code' in updates:
            normalized = schema.normalize_code(updates['code'])
            if not normalized:
                raise HTTPException(status_code=422, detail='版号不能为空')
            conflict = conn.execute(
                'SELECT 1 FROM lc_label WHERE code_norm = ? AND id <> ?', (normalized, label_id)
            ).fetchone()
            if conflict:
                raise HTTPException(status_code=409, detail='版号已存在')
            updates['code'] = str(updates['code']).strip()
            updates['code_norm'] = normalized
        if updates:
            assignments = ', '.join(f'{key} = ?' for key in updates)
            conn.execute(
                f"UPDATE lc_label SET {assignments}, updated_at = datetime('now','localtime') WHERE id = ?",
                [*updates.values(), label_id],
            )
        updated = conn.execute('SELECT * FROM lc_label WHERE id = ?', (label_id,)).fetchone()
    schema.audit(
        account['username'], 'label.update', 'label', label_id,
        json.dumps(_label_row(row), ensure_ascii=False), json.dumps(_label_row(updated), ensure_ascii=False),
    )
    return _label_row(updated)


@router.delete('/{label_id}', status_code=204)
def delete_label(label_id: int, request: Request):
    """删除版号：订单与图片一并删除（图片文件同时清理），删除前快照写入审计。"""
    account = _require_editor(request)
    from admin.db import db

    from .images import IMAGE_ROOT

    with db() as conn:
        row = conn.execute('SELECT * FROM lc_label WHERE id = ?', (label_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail='版号不存在')
        orders = conn.execute('SELECT * FROM lc_order WHERE label_id = ?', (label_id,)).fetchall()
        conn.execute('DELETE FROM lc_order WHERE label_id = ?', (label_id,))
        conn.execute('DELETE FROM lc_label_image WHERE label_id = ?', (label_id,))
        conn.execute('DELETE FROM lc_label WHERE id = ?', (label_id,))
    folder = IMAGE_ROOT / str(label_id)
    if folder.exists():
        import shutil

        shutil.rmtree(folder, ignore_errors=True)
    before = json.dumps(
        {'label': _label_row(row), 'orders': [_order_row(item) for item in orders]},
        ensure_ascii=False,
    )
    schema.audit(account['username'], 'label.delete', 'label', label_id, before, '')
    return Response(status_code=204)


def _order_row(row) -> dict:
    return {
        'id': row['id'],
        'label_id': row['label_id'],
        'quantity': row['quantity'],
        'printer_id': row['printer_id'],
        'order_date': row['order_date'],
        'arrived': bool(row['arrived']),
        'arrived_at': row['arrived_at'] or None,
        'note': row['note'],
    }


@router.post('/orders', status_code=201)
def create_order(body: OrderBody, request: Request):
    account = _require_editor(request)
    from admin.db import db

    with db() as conn:
        label = conn.execute('SELECT id FROM lc_label WHERE id = ?', (body.label_id,)).fetchone()
        if not label:
            raise HTTPException(status_code=404, detail='版号不存在')
        cursor = conn.execute(
            'INSERT INTO lc_order (label_id, order_date, quantity, printer_id, note, created_by)'
            ' VALUES (?, ?, ?, ?, ?, ?)',
            (body.label_id, body.order_date, body.quantity, body.printer_id, body.note, account['username']),
        )
        order_id = int(cursor.lastrowid)
        row = conn.execute('SELECT * FROM lc_order WHERE id = ?', (order_id,)).fetchone()
    schema.audit(account['username'], 'order.create', 'order', order_id, '', json.dumps(_order_row(row), ensure_ascii=False))
    return _order_row(row)


@router.get('/{label_id}/orders')
def list_orders(label_id: int, request: Request):
    account = _account(request)
    from admin.db import db

    query = 'SELECT * FROM lc_order WHERE label_id = ?'
    params: list = [label_id]
    if account['role'] == 'printer':
        query += ' AND printer_id = ?'
        params.append(account['printer_id'])
    query += ' ORDER BY id DESC'
    with db() as conn:
        rows = conn.execute(query, params).fetchall()
    return {'items': [_order_row(row) for row in rows]}


@router.patch('/orders/{order_id}')
def patch_order(order_id: int, body: OrderPatch, request: Request):
    account = _require_editor(request)
    from admin.db import db

    with db() as conn:
        row = conn.execute(
            'SELECT o.* FROM lc_order o JOIN lc_label l ON l.id = o.label_id WHERE o.id = ?', (order_id,)
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail='订单不存在')
        updates: dict = {}
        if body.arrived is not None:
            updates['arrived'] = 1 if body.arrived else 0
            if body.arrived and not body.arrived_at:
                updates['arrived_at'] = __import__('datetime').date.today().isoformat()
            if not body.arrived:
                updates['arrived_at'] = ''
        if body.arrived_at is not None:
            updates['arrived_at'] = body.arrived_at
        if body.quantity is not None:
            updates['quantity'] = body.quantity
        if body.order_date is not None:
            updates['order_date'] = body.order_date
        if body.printer_id is not None:
            exists = conn.execute('SELECT 1 FROM printer WHERE id = ?', (body.printer_id,)).fetchone()
            if not exists:
                raise HTTPException(status_code=422, detail='印刷厂不存在')
            updates['printer_id'] = body.printer_id
        if body.note is not None:
            updates['note'] = body.note
        if updates:
            assignments = ', '.join(f'{key} = ?' for key in updates)
            conn.execute(f'UPDATE lc_order SET {assignments} WHERE id = ?', [*updates.values(), order_id])
        updated = conn.execute('SELECT * FROM lc_order WHERE id = ?', (order_id,)).fetchone()
    schema.audit(
        account['username'], 'order.update', 'order', order_id,
        json.dumps(_order_row(row), ensure_ascii=False), json.dumps(_order_row(updated), ensure_ascii=False),
    )
    return _order_row(updated)


@router.delete('/orders/{order_id}', status_code=204)
def delete_order(order_id: int, request: Request):
    account = _require_editor(request)
    from admin.db import db

    with db() as conn:
        row = conn.execute('SELECT * FROM lc_order WHERE id = ?', (order_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail='订单不存在')
        conn.execute('DELETE FROM lc_order WHERE id = ?', (order_id,))
    schema.audit(
        account['username'], 'order.delete', 'order', order_id,
        json.dumps(_order_row(row), ensure_ascii=False), '',
    )
    return Response(status_code=204)


@router.get('/printers/list')
def printers(request: Request):
    _account(request)
    return {'items': schema.list_printers()}


@router.post('/printers', status_code=201)
def create_printer(body: PrinterBody, request: Request):
    _require_admin(request)
    if schema.find_printer_by_name(body.name):
        raise HTTPException(status_code=409, detail='印刷厂已存在')
    return {'id': schema.create_printer(body.name, body.note)}


@router.post('/accounts', status_code=201)
def create_account(body: AccountBody, request: Request):
    _require_admin(request)
    if body.role not in ('admin', 'editor', 'printer', 'sales'):
        raise HTTPException(status_code=422, detail='角色不合法')
    if body.role == 'printer' and not body.printer_id:
        raise HTTPException(status_code=422, detail='印刷厂账号必须绑定印刷厂')
    if body.role == 'sales' and body.printer_id:
        raise HTTPException(status_code=422, detail='业务账号不能绑定印刷厂')
    if schema.get_account(body.username):
        raise HTTPException(status_code=409, detail='账号已存在')
    account_id = schema.create_account(body.username, body.password, body.role, body.printer_id)
    return {'id': account_id}
