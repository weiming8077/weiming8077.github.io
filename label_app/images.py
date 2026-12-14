"""标签图片：私有存储、缩略图、按权限读取。"""
from __future__ import annotations

import io
import json
import uuid
from pathlib import Path

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps
from pydantic import BaseModel, Field, ValidationError

from admin.db import db

from . import schema
from .api import LabelBody, _account, _label_row, _order_row, _require_editor

router = APIRouter(prefix='/api/labels')

IMAGE_ROOT = Path(__file__).resolve().parent.parent / 'admin' / 'data' / 'label_images'
MAX_BYTES = 12 * 1024 * 1024
THUMB_SIZE = 400


class CommitOrderBody(BaseModel):
    id: int
    quantity: int = Field(ge=1)
    printer_id: int
    order_date: str = ''
    arrived: bool = False
    arrived_at: str | None = None
    note: str = ''


class CommitBody(BaseModel):
    code: str
    name: str = ''
    plate_date: str = ''
    note: str = ''
    orders: list[CommitOrderBody] = Field(default_factory=list)
    delete_order_ids: list[int] = Field(default_factory=list)
    delete_image_ids: list[int] = Field(default_factory=list)


def _parse_payload(payload: str, model):
    try:
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise ValueError('payload 必须是对象')
        return model(**data)
    except (ValueError, TypeError, ValidationError) as error:
        raise HTTPException(status_code=422, detail='payload 格式不正确') from error


def _prepare_image(raw: bytes) -> dict:
    try:
        image = Image.open(io.BytesIO(raw))
        image.load()
    except Exception as error:  # noqa: BLE001
        raise HTTPException(status_code=422, detail='无法识别的图片格式') from error
    image = ImageOps.exif_transpose(image)
    if image.mode not in ('RGB', 'L'):
        image = image.convert('RGB')
    width, height = image.size
    original = io.BytesIO()
    image.save(original, format='JPEG', quality=92)
    thumb = image.copy()
    thumb.thumbnail((THUMB_SIZE, THUMB_SIZE))
    thumbnail = io.BytesIO()
    thumb.save(thumbnail, format='JPEG', quality=85)
    return {
        'original': original.getvalue(),
        'thumbnail': thumbnail.getvalue(),
        'width': width,
        'height': height,
    }


async def _prepare_uploads(files: list[UploadFile] | None) -> list[dict]:
    prepared = []
    for upload in files or []:
        raw = await upload.read()
        if not raw:
            raise HTTPException(status_code=422, detail='空文件')
        if len(raw) > MAX_BYTES:
            raise HTTPException(status_code=413, detail='图片过大，请压缩后重试')
        prepared.append(_prepare_image(raw))
    return prepared


def _remove_files(paths) -> None:
    for path in paths:
        try:
            Path(path).unlink()
        except OSError:
            pass


def _insert_prepared_image(conn, label_id: int, prepared: dict, kind: str = 'front') -> tuple[dict, list[Path]]:
    folder = IMAGE_ROOT / str(label_id)
    name = uuid.uuid4().hex
    original_path = folder / f'{name}.jpg'
    thumb_path = folder / f'{name}_thumb.jpg'
    paths = [original_path, thumb_path]
    try:
        folder.mkdir(parents=True, exist_ok=True)
        original_path.write_bytes(prepared['original'])
        thumb_path.write_bytes(prepared['thumbnail'])
        cursor = conn.execute(
            'INSERT INTO lc_label_image (label_id, path, thumb_path, kind, width, height) VALUES (?, ?, ?, ?, ?, ?)',
            (
                label_id,
                str(original_path),
                str(thumb_path),
                kind,
                prepared['width'],
                prepared['height'],
            ),
        )
        row = conn.execute('SELECT * FROM lc_label_image WHERE id = ?', (cursor.lastrowid,)).fetchone()
    except Exception:
        _remove_files(paths)
        raise
    return dict(row), paths


def _write_audit(conn, account: str, action: str, label_id: int, before: dict | str, after: dict | str) -> None:
    before_text = before if isinstance(before, str) else json.dumps(before, ensure_ascii=False)
    after_text = after if isinstance(after, str) else json.dumps(after, ensure_ascii=False)
    conn.execute(
        'INSERT INTO lc_audit (account, action, target_type, target_id, before, after) VALUES (?, ?, ?, ?, ?, ?)',
        (account, action, 'label', label_id, before_text, after_text),
    )


def _commit_snapshot(label, orders, images) -> dict:
    return {
        'label': _label_row(label),
        'orders': [_order_row(order) for order in orders],
        'images': [dict(image) for image in images],
    }


def _store(label_id: int, raw: bytes, kind: str) -> dict:
    try:
        image = Image.open(io.BytesIO(raw))
        image.load()
    except Exception as error:  # noqa: BLE001
        raise HTTPException(status_code=422, detail='无法识别的图片格式') from error
    image = ImageOps.exif_transpose(image)
    if image.mode not in ('RGB', 'L'):
        image = image.convert('RGB')

    folder = IMAGE_ROOT / str(label_id)
    folder.mkdir(parents=True, exist_ok=True)
    name = uuid.uuid4().hex
    original_path = folder / f'{name}.jpg'
    thumb_path = folder / f'{name}_thumb.jpg'
    image.save(original_path, format='JPEG', quality=92)
    thumb = image.copy()
    thumb.thumbnail((THUMB_SIZE, THUMB_SIZE))
    thumb.save(thumb_path, format='JPEG', quality=85)

    width, height = image.size
    with db() as conn:
        cursor = conn.execute(
            'INSERT INTO lc_label_image (label_id, path, thumb_path, kind, width, height) VALUES (?, ?, ?, ?, ?, ?)',
            (label_id, str(original_path), str(thumb_path), kind, width, height),
        )
        image_id = int(cursor.lastrowid)
        row = conn.execute('SELECT * FROM lc_label_image WHERE id = ?', (image_id,)).fetchone()
    return dict(row)


@router.post('/{label_id}/images', status_code=201)
async def upload_image(label_id: int, request: Request, file: UploadFile = File(...), kind: str = 'front'):
    account = _require_editor(request)
    with db() as conn:
        label = conn.execute('SELECT id FROM lc_label WHERE id = ?', (label_id,)).fetchone()
    if not label:
        raise HTTPException(status_code=404, detail='版号不存在')
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=422, detail='空文件')
    if len(raw) > MAX_BYTES:
        raise HTTPException(status_code=413, detail='图片过大，请压缩后重试')
    row = _store(label_id, raw, kind)
    from . import schema

    schema.audit(account['username'], 'image.upload', 'label', label_id, '', row['path'])
    return {
        'id': row['id'],
        'label_id': row['label_id'],
        'kind': row['kind'],
        'width': row['width'],
        'height': row['height'],
        'url': f"/api/labels/images/{row['id']}",
        'thumb': f"/api/labels/images/{row['id']}/thumb",
    }


@router.post('/bundle', status_code=201)
async def create_label_bundle(
    request: Request,
    payload: str = Form(...),
    files: list[UploadFile] = File(...),
):
    account = _require_editor(request)
    body = _parse_payload(payload, LabelBody)
    normalized = schema.normalize_code(body.code)
    if not normalized:
        raise HTTPException(status_code=422, detail='版号不能为空')
    prepared_images = await _prepare_uploads(files)
    if not prepared_images:
        raise HTTPException(status_code=422, detail='至少需要一张有效图片')

    new_files: list[Path] = []
    try:
        with db() as conn:
            exists = conn.execute('SELECT 1 FROM lc_label WHERE code_norm = ?', (normalized,)).fetchone()
            if exists:
                raise HTTPException(status_code=409, detail='版号已存在')
            cursor = conn.execute(
                'INSERT INTO lc_label (code, code_norm, name, plate_date, short_code, note, created_by)'
                ' VALUES (?, ?, ?, ?, ?, ?, ?)',
                (
                    body.code.strip(),
                    normalized,
                    body.name.strip(),
                    body.plate_date,
                    body.short_code.strip(),
                    body.note,
                    account['username'],
                ),
            )
            label_id = int(cursor.lastrowid)
            image_rows = []
            for prepared in prepared_images:
                image_row, paths = _insert_prepared_image(conn, label_id, prepared)
                image_rows.append(image_row)
                new_files.extend(paths)
            row = conn.execute('SELECT * FROM lc_label WHERE id = ?', (label_id,)).fetchone()
            _write_audit(
                conn,
                account['username'],
                'label.bundle',
                label_id,
                '',
                {'label': _label_row(row), 'images': image_rows},
            )
    except Exception:
        _remove_files(new_files)
        raise
    return _label_row(row)


@router.post('/{label_id}/commit')
async def commit_label(
    label_id: int,
    request: Request,
    payload: str = Form(...),
    files: list[UploadFile] | None = File(default=None),
):
    account = _require_editor(request)
    body = _parse_payload(payload, CommitBody)
    prepared_images = await _prepare_uploads(files)
    new_files: list[Path] = []
    deleted_files: list[str] = []

    try:
        with db() as conn:
            row = conn.execute('SELECT * FROM lc_label WHERE id = ?', (label_id,)).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail='版号不存在')
            normalized = schema.normalize_code(body.code)
            if not normalized:
                raise HTTPException(status_code=422, detail='版号不能为空')
            conflict = conn.execute(
                'SELECT 1 FROM lc_label WHERE code_norm = ? AND id <> ?', (normalized, label_id)
            ).fetchone()
            if conflict:
                raise HTTPException(status_code=409, detail='版号已存在')

            orders = conn.execute('SELECT * FROM lc_order WHERE label_id = ? ORDER BY id', (label_id,)).fetchall()
            order_by_id = {order['id']: order for order in orders}
            for order in body.orders:
                if order.id not in order_by_id:
                    raise HTTPException(status_code=422, detail='订单不属于该版号')
                printer = conn.execute('SELECT 1 FROM printer WHERE id = ?', (order.printer_id,)).fetchone()
                if not printer:
                    raise HTTPException(status_code=422, detail='印刷厂不存在')
            delete_order_ids = set(body.delete_order_ids)
            for order_id in delete_order_ids:
                if order_id not in order_by_id:
                    raise HTTPException(status_code=422, detail='待删除订单不属于该版号')

            images = conn.execute(
                'SELECT * FROM lc_label_image WHERE label_id = ? ORDER BY id', (label_id,)
            ).fetchall()
            image_by_id = {image['id']: image for image in images}
            delete_image_ids = set(body.delete_image_ids)
            for image_id in delete_image_ids:
                if image_id not in image_by_id:
                    raise HTTPException(status_code=422, detail='待删除图片不属于该版号')
            if len(images) - len(delete_image_ids) + len(prepared_images) < 1:
                raise HTTPException(status_code=422, detail='版号至少需要保留一张图片')

            before = _commit_snapshot(row, orders, images)
            conn.execute(
                "UPDATE lc_label SET code = ?, code_norm = ?, name = ?, plate_date = ?, note = ?, "
                "updated_at = datetime('now','localtime') WHERE id = ?",
                (body.code.strip(), normalized, body.name, body.plate_date, body.note, label_id),
            )
            for order in body.orders:
                arrived_at = order.arrived_at
                if order.arrived and not order.arrived_at:
                    arrived_at = __import__('datetime').date.today().isoformat()
                if not order.arrived:
                    arrived_at = ''
                if order.arrived_at is not None:
                    arrived_at = order.arrived_at
                conn.execute(
                    'UPDATE lc_order SET quantity = ?, printer_id = ?, order_date = ?, arrived = ?, '
                    'arrived_at = ?, note = ? WHERE id = ? AND label_id = ?',
                    (
                        order.quantity,
                        order.printer_id,
                        order.order_date,
                        1 if order.arrived else 0,
                        arrived_at or '',
                        order.note,
                        order.id,
                        label_id,
                    ),
                )
            for order_id in delete_order_ids:
                conn.execute('DELETE FROM lc_order WHERE id = ? AND label_id = ?', (order_id, label_id))
            for image_id in delete_image_ids:
                image = image_by_id[image_id]
                deleted_files.extend(path for path in (image['path'], image['thumb_path']) if path)
                conn.execute('DELETE FROM lc_label_image WHERE id = ? AND label_id = ?', (image_id, label_id))
            for prepared in prepared_images:
                _, paths = _insert_prepared_image(conn, label_id, prepared)
                new_files.extend(paths)

            updated = conn.execute('SELECT * FROM lc_label WHERE id = ?', (label_id,)).fetchone()
            updated_orders = conn.execute(
                'SELECT * FROM lc_order WHERE label_id = ? ORDER BY id', (label_id,)
            ).fetchall()
            updated_images = conn.execute(
                'SELECT * FROM lc_label_image WHERE label_id = ? ORDER BY id', (label_id,)
            ).fetchall()
            after = _commit_snapshot(updated, updated_orders, updated_images)
            _write_audit(conn, account['username'], 'label.commit', label_id, before, after)
    except Exception:
        _remove_files(new_files)
        raise

    _remove_files(deleted_files)
    return _label_row(updated)


def _load_image(image_id: int, request: Request, thumb: bool) -> FileResponse:
    account = _account(request)
    with db() as conn:
        row = conn.execute('SELECT * FROM lc_label_image WHERE id = ?', (image_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail='图片不存在')
        if account['role'] == 'printer':
            owned = conn.execute(
                'SELECT 1 FROM lc_order WHERE label_id = ? AND printer_id = ?',
                (row['label_id'], account['printer_id']),
            ).fetchone()
            if not owned:
                raise HTTPException(status_code=404, detail='图片不存在')
    path = Path(row['thumb_path'] if thumb else row['path'])
    if not path.exists():
        raise HTTPException(status_code=404, detail='图片文件缺失')
    return FileResponse(path, media_type='image/jpeg')


@router.get('/images/{image_id}')
def read_image(image_id: int, request: Request):
    return _load_image(image_id, request, thumb=False)


@router.get('/images/{image_id}/thumb')
def read_thumb(image_id: int, request: Request):
    return _load_image(image_id, request, thumb=True)


@router.get('/{label_id}/images')
def list_images(label_id: int, request: Request):
    account = _account(request)
    with db() as conn:
        if account['role'] == 'printer':
            owned = conn.execute(
                'SELECT 1 FROM lc_order WHERE label_id = ? AND printer_id = ?',
                (label_id, account['printer_id']),
            ).fetchone()
            if not owned:
                raise HTTPException(status_code=404, detail='版号不存在')
        rows = conn.execute(
            'SELECT * FROM lc_label_image WHERE label_id = ? ORDER BY id', (label_id,)
        ).fetchall()
    return {
        'items': [
            {
                'id': row['id'],
                'kind': row['kind'],
                'width': row['width'],
                'height': row['height'],
                'url': f"/api/labels/images/{row['id']}",
                'thumb': f"/api/labels/images/{row['id']}/thumb",
            }
            for row in rows
        ]
    }
