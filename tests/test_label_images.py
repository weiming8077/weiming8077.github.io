"""版号标签图片：上传、缩略图、权限隔离。"""
from __future__ import annotations

import io
import unittest
import uuid

from fastapi.testclient import TestClient
from PIL import Image

from admin.main import app
from label_app import schema as label_schema
from tests.test_label_management import _account, _login, _printer, _short_code

client = TestClient(app)


def _png_bytes(size=(1200, 800), color=(20, 120, 180)) -> bytes:
    buffer = io.BytesIO()
    Image.new('RGB', size, color).save(buffer, format='PNG')
    return buffer.getvalue()


def _create_label(session_client: TestClient) -> dict:
    return session_client.post(
        '/api/labels',
        json={'code': f'BZ-{uuid.uuid4().hex[:6].upper()}', 'name': '标签', 'short_code': _short_code()},
    ).json()


class LabelImageTests(unittest.TestCase):
    def test_upload_creates_thumbnail_and_serves_original(self):
        account = _account('editor')
        with TestClient(app) as session_client:
            _login(session_client, account)
            label = _create_label(session_client)
            response = session_client.post(
                f"/api/labels/{label['id']}/images",
                files={'file': ('label.png', _png_bytes(), 'image/png')},
            )
            assert response.status_code == 201, response.text
            payload = response.json()
            assert payload['kind'] == 'front'
            assert payload['width'] == 1200

            thumb = session_client.get(f"/api/labels/images/{payload['id']}/thumb")
            assert thumb.status_code == 200
            assert thumb.headers['content-type'].startswith('image/')
            thumb_image = Image.open(io.BytesIO(thumb.content))
            assert max(thumb_image.size) <= 400

            original = session_client.get(f"/api/labels/images/{payload['id']}")
            assert original.status_code == 200
            assert Image.open(io.BytesIO(original.content)).size == (1200, 800)

    def test_image_is_not_publicly_readable(self):
        account = _account('editor')
        with TestClient(app) as session_client:
            _login(session_client, account)
            label = _create_label(session_client)
            image = session_client.post(
                f"/api/labels/{label['id']}/images",
                files={'file': ('label.png', _png_bytes((10, 10)), 'image/png')},
            ).json()
        anonymous = TestClient(app).get(f"/api/labels/images/{image['id']}")
        assert anonymous.status_code == 401

    def test_printer_cannot_upload_but_can_view_its_own_label_image(self):
        printer_id = _printer()
        editor = _account('editor')
        with TestClient(app) as session_client:
            _login(session_client, editor)
            label = _create_label(session_client)
            image = session_client.post(
                f"/api/labels/{label['id']}/images",
                files={'file': ('label.png', _png_bytes((10, 10)), 'image/png')},
            ).json()
            session_client.post(
                '/api/labels/orders',
                json={'label_id': label['id'], 'quantity': 100, 'printer_id': printer_id},
            )

        printer_account = _account('printer', printer_id)
        with TestClient(app) as printer_client:
            _login(printer_client, printer_account)
            upload = printer_client.post(
                f"/api/labels/{label['id']}/images",
                files={'file': ('label.png', _png_bytes((10, 10)), 'image/png')},
            )
            assert upload.status_code == 403
            view = printer_client.get(f"/api/labels/images/{image['id']}")
            assert view.status_code == 200

    def test_printer_cannot_view_other_printers_image(self):
        mine = _printer()
        other = _printer()
        editor = _account('editor')
        with TestClient(app) as session_client:
            _login(session_client, editor)
            label = _create_label(session_client)
            image = session_client.post(
                f"/api/labels/{label['id']}/images",
                files={'file': ('label.png', _png_bytes((10, 10)), 'image/png')},
            ).json()
            session_client.post(
                '/api/labels/orders',
                json={'label_id': label['id'], 'quantity': 100, 'printer_id': other},
            )

        printer_account = _account('printer', mine)
        with TestClient(app) as printer_client:
            _login(printer_client, printer_account)
            denied = printer_client.get(f"/api/labels/images/{image['id']}")
            assert denied.status_code == 404

    def test_rejects_non_image_upload(self):
        account = _account('editor')
        with TestClient(app) as session_client:
            _login(session_client, account)
            label = _create_label(session_client)
            response = session_client.post(
                f"/api/labels/{label['id']}/images",
                files={'file': ('note.txt', b'not an image', 'text/plain')},
            )
            assert response.status_code == 422


def tearDownModule():
    from tests.label_test_utils import cleanup

    cleanup()
