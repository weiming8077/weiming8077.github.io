"""标签图片：私有存储、缩略图、按权限读取。"""
from __future__ import annotations

import io
import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps

from admin.db import db

from .api import _account, _require_editor

router = APIRouter(prefix='/api/labels')

IMAGE_ROOT = Path(__file__).resolve().parent.parent / 'admin' / 'data' / 'label_images'
MAX_BYTES = 12 * 1024 * 1024
THUMB_SIZE = 400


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
    _account(request)
    with db() as conn:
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
