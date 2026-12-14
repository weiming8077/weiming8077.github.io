"""版号管理（分支 labels）：账号、权限、版号基础能力的接口测试。"""
from __future__ import annotations

import time
import uuid
from pathlib import Path

import unittest

from fastapi.testclient import TestClient

from admin.main import app
from label_app import auth as label_auth
from label_app import schema as label_schema

ROOT = Path(__file__).resolve().parents[1]
label_schema.init_tables()
client = TestClient(app)


def _account(role: str, printer_id: int | None = None) -> dict:
    """创建临时账号并返回登录信息。"""
    tag = uuid.uuid4().hex[:8]
    username = f'test_{role}_{tag}'
    password = 'Passw0rd!'
    label_schema.create_account(username, password, role, printer_id)
    return {'username': username, 'password': password}


def _printer(name: str | None = None) -> int:
    return label_schema.create_printer(name or f'厂_{uuid.uuid4().hex[:6]}')


def _login(session_client: TestClient, account: dict) -> None:
    response = session_client.post('/api/labels/login', json=account)
    assert response.status_code == 200, response.text


def _short_code() -> str:
    return f'ZT{uuid.uuid4().hex[:8].upper()}'


class LabelAuthTests(unittest.TestCase):
    def test_anonymous_cannot_read_labels(self):
        response = client.get('/api/labels', params={'short_code': _short_code()})
        assert response.status_code == 401

    def test_login_with_wrong_password_is_rejected(self):
        account = _account('editor')
        response = client.post(
            '/api/labels/login',
            json={'username': account['username'], 'password': 'wrong-pass'},
        )
        assert response.status_code == 401

    def test_session_lasts_seven_days(self):
        assert label_auth.SESSION_SECONDS == 7 * 24 * 3600
        account = _account('editor')
        token = label_auth.issue_token(account['username'])
        assert label_auth.read_token(token) == account['username']
        expired = label_auth.issue_token(account['username'], now=time.time() - label_auth.SESSION_SECONDS - 5)
        assert label_auth.read_token(expired) is None

    def test_five_wrong_passwords_lock_the_account(self):
        account = _account('editor')
        for _ in range(5):
            client.post('/api/labels/login', json={'username': account['username'], 'password': 'bad'})
        response = client.post('/api/labels/login', json=account)
        assert response.status_code == 423
        assert label_schema.is_locked(account['username'])


class LabelPermissionTests(unittest.TestCase):
    def test_editor_can_create_label(self):
        account = _account('editor')
        with TestClient(app) as session_client:
            _login(session_client, account)
            code = f'BZ-{uuid.uuid4().hex[:6].upper()}'
            response = session_client.post(
                '/api/labels',
                json={'code': code, 'name': 'AAA 400mAh 欧标标签', 'short_code': _short_code()},
            )
            assert response.status_code == 201, response.text
            created = response.json()
            assert created['code'] == code
            assert created['status'] == 'active'

    def test_duplicate_code_is_rejected_ignoring_case_and_spaces(self):
        account = _account('editor')
        code = f'BZ-{uuid.uuid4().hex[:6].upper()}'
        with TestClient(app) as session_client:
            _login(session_client, account)
            first = session_client.post('/api/labels', json={'code': code, 'name': '标签A', 'short_code': _short_code()})
            assert first.status_code == 201
            second = session_client.post(
                '/api/labels',
                json={'code': f'  {code.lower()} ', 'name': '标签B', 'short_code': _short_code()},
            )
            assert second.status_code == 409

    def test_printer_role_cannot_create_or_edit_labels(self):
        printer_id = _printer()
        account = _account('printer', printer_id)
        with TestClient(app) as session_client:
            _login(session_client, account)
            created = session_client.post(
                '/api/labels',
                json={'code': f'BZ-{uuid.uuid4().hex[:6].upper()}', 'name': '标签', 'short_code': _short_code()},
            )
            assert created.status_code == 403
            edited = session_client.patch('/api/labels/1', json={'name': '改名'})
            assert edited.status_code == 403

    def test_printer_only_sees_labels_ordered_from_itself(self):
        mine = _printer()
        other = _printer()
        editor = _account('editor')
        short_code = _short_code()
        with TestClient(app) as session_client:
            _login(session_client, editor)
            label_a = session_client.post(
                '/api/labels', json={'code': f'BZ-{uuid.uuid4().hex[:6].upper()}', 'name': 'A标签', 'short_code': short_code}
            ).json()
            label_b = session_client.post(
                '/api/labels', json={'code': f'BZ-{uuid.uuid4().hex[:6].upper()}', 'name': 'B标签', 'short_code': short_code}
            ).json()
            session_client.post(
                '/api/labels/orders',
                json={'label_id': label_a['id'], 'quantity': 50000, 'printer_id': mine},
            )
            session_client.post(
                '/api/labels/orders',
                json={'label_id': label_b['id'], 'quantity': 30000, 'printer_id': other},
            )

        printer_account = _account('printer', mine)
        with TestClient(app) as printer_client:
            _login(printer_client, printer_account)
            listing = printer_client.get('/api/labels', params={'short_code': short_code})
            assert listing.status_code == 200
            codes = [item['code'] for item in listing.json()['items']]
            assert label_a['code'] in codes
            assert label_b['code'] not in codes
            detail = printer_client.get(f"/api/labels/{label_b['id']}")
            assert detail.status_code == 404


class LabelOrderTests(unittest.TestCase):
    def test_editor_records_order_as_not_arrived_then_marks_arrival(self):
        account = _account('editor')
        printer_id = _printer()
        with TestClient(app) as session_client:
            _login(session_client, account)
            label = session_client.post(
                '/api/labels',
                json={'code': f'BZ-{uuid.uuid4().hex[:6].upper()}', 'name': '标签', 'short_code': _short_code()},
            ).json()
            order = session_client.post(
                '/api/labels/orders',
                json={'label_id': label['id'], 'quantity': 50000, 'printer_id': printer_id},
            )
            assert order.status_code == 201
            payload = order.json()
            assert payload['arrived'] is False
            assert payload['arrived_at'] is None

            arrived = session_client.patch(
                f"/api/labels/orders/{payload['id']}",
                json={'arrived': True, 'arrived_at': '2026-12-05'},
            )
            assert arrived.status_code == 200
            assert arrived.json()['arrived'] is True
            assert arrived.json()['arrived_at'] == '2026-12-05'

    def test_printer_cannot_mark_arrival(self):
        printer_id = _printer()
        editor = _account('editor')
        with TestClient(app) as session_client:
            _login(session_client, editor)
            label = session_client.post(
                '/api/labels',
                json={'code': f'BZ-{uuid.uuid4().hex[:6].upper()}', 'name': '标签', 'short_code': _short_code()},
            ).json()
            order = session_client.post(
                '/api/labels/orders',
                json={'label_id': label['id'], 'quantity': 1000, 'printer_id': printer_id},
            ).json()

        printer_account = _account('printer', printer_id)
        with TestClient(app) as printer_client:
            _login(printer_client, printer_account)
            response = printer_client.patch(
                f"/api/labels/orders/{order['id']}", json={'arrived': True}
            )
            assert response.status_code == 403


class LabelMaintenanceTests(unittest.TestCase):
    """版号与订单的修改 / 删除（面板上那两个按钮背后的接口）。"""

    def test_editor_can_change_code_and_name(self):
        account = _account('editor')
        with TestClient(app) as session_client:
            _login(session_client, account)
            label = session_client.post(
                '/api/labels',
                json={'code': f'BZ-{uuid.uuid4().hex[:6].upper()}', 'name': '旧名称', 'short_code': _short_code()},
            ).json()
            other = session_client.post(
                '/api/labels',
                json={'code': f'BZ-{uuid.uuid4().hex[:6].upper()}', 'name': '另一个', 'short_code': _short_code()},
            ).json()

            new_code = f'BZ-{uuid.uuid4().hex[:6].upper()}'
            response = session_client.patch(
                f"/api/labels/{label['id']}", json={'code': f'  {new_code.lower()} ', 'name': '新名称'}
            )
            assert response.status_code == 200, response.text
            updated = response.json()
            # 展示保留录入时的写法（只去首尾空格），查重按规范化后的值
            assert updated['code'] == new_code.lower()
            assert updated['name'] == '新名称'

            conflict = session_client.patch(f"/api/labels/{other['id']}", json={'code': new_code})
            assert conflict.status_code == 409

    def test_editor_can_edit_order_fields(self):
        account = _account('editor')
        printer_id = _printer()
        other_printer = _printer()
        with TestClient(app) as session_client:
            _login(session_client, account)
            label = session_client.post(
                '/api/labels',
                json={'code': f'BZ-{uuid.uuid4().hex[:6].upper()}', 'name': '标签', 'short_code': _short_code()},
            ).json()
            order = session_client.post(
                '/api/labels/orders',
                json={'label_id': label['id'], 'quantity': 1000, 'printer_id': printer_id, 'order_date': '2026-12-01'},
            ).json()
            response = session_client.patch(
                f"/api/labels/orders/{order['id']}",
                json={'quantity': 2000, 'order_date': '2026-12-08', 'printer_id': other_printer},
            )
            assert response.status_code == 200, response.text
            payload = response.json()
            assert payload['quantity'] == 2000
            assert payload['order_date'] == '2026-12-08'
            assert payload['printer_id'] == other_printer

    def test_editor_can_delete_order(self):
        account = _account('editor')
        printer_id = _printer()
        with TestClient(app) as session_client:
            _login(session_client, account)
            label = session_client.post(
                '/api/labels',
                json={'code': f'BZ-{uuid.uuid4().hex[:6].upper()}', 'name': '标签', 'short_code': _short_code()},
            ).json()
            order = session_client.post(
                '/api/labels/orders',
                json={'label_id': label['id'], 'quantity': 500, 'printer_id': printer_id},
            ).json()
            removed = session_client.delete(f"/api/labels/orders/{order['id']}")
            assert removed.status_code == 204
            listing = session_client.get(f"/api/labels/{label['id']}/orders").json()['items']
            assert [item['id'] for item in listing] == []

    def test_editor_can_delete_label_with_orders(self):
        account = _account('editor')
        printer_id = _printer()
        with TestClient(app) as session_client:
            _login(session_client, account)
            label = session_client.post(
                '/api/labels',
                json={'code': f'BZ-{uuid.uuid4().hex[:6].upper()}', 'name': '标签', 'short_code': _short_code()},
            ).json()
            session_client.post(
                '/api/labels/orders',
                json={'label_id': label['id'], 'quantity': 700, 'printer_id': printer_id},
            )
            removed = session_client.delete(f"/api/labels/{label['id']}")
            assert removed.status_code == 204
            assert session_client.get(f"/api/labels/{label['id']}").status_code == 404
            assert session_client.get(f"/api/labels/{label['id']}/orders").json()['items'] == []

    def test_printer_cannot_delete_or_edit(self):
        printer_id = _printer()
        editor = _account('editor')
        with TestClient(app) as session_client:
            _login(session_client, editor)
            label = session_client.post(
                '/api/labels',
                json={'code': f'BZ-{uuid.uuid4().hex[:6].upper()}', 'name': '标签', 'short_code': _short_code()},
            ).json()
            order = session_client.post(
                '/api/labels/orders',
                json={'label_id': label['id'], 'quantity': 300, 'printer_id': printer_id},
            ).json()

        printer_account = _account('printer', printer_id)
        with TestClient(app) as printer_client:
            _login(printer_client, printer_account)
            assert printer_client.delete(f"/api/labels/{label['id']}").status_code == 403
            assert printer_client.delete(f"/api/labels/orders/{order['id']}").status_code == 403
            assert printer_client.patch(
                f"/api/labels/orders/{order['id']}", json={'quantity': 1}
            ).status_code == 403


def tearDownModule():
    from tests.label_test_utils import cleanup

    cleanup()
