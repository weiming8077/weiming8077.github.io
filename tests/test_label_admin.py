"""版号管理后台：权限、账号维护、反查与未交货导出。"""
from __future__ import annotations

import io
import unittest
import uuid

from fastapi.testclient import TestClient
from openpyxl import load_workbook

from admin.auth import COOKIE_NAME as ADMIN_COOKIE, create_session
from admin.main import app
from label_app import schema as label_schema
from tests.test_label_management import _account, _login, _printer, _short_code

label_schema.init_tables()


def admin_client() -> TestClient:
    client = TestClient(app)
    client.cookies.set(ADMIN_COOKIE, create_session('admin'))
    return client


class LabelAdminTests(unittest.TestCase):
    def test_admin_page_requires_login(self):
        client = TestClient(app, follow_redirects=False)
        response = client.get('/labels-admin')
        assert response.status_code == 303
        assert response.headers['location'] == '/login'

    def test_admin_can_create_printer_and_account(self):
        client = admin_client()
        name = f'厂_{uuid.uuid4().hex[:6]}'
        created = client.post('/labels-admin/printers', data={'name': name, 'note': '测试'}, follow_redirects=False)
        assert created.status_code == 303
        printer = label_schema.find_printer_by_name(name)
        assert printer

        username = f'pu_{uuid.uuid4().hex[:6]}'
        response = client.post(
            '/labels-admin/accounts',
            data={'username': username, 'password': 'Passw0rd!', 'role': 'printer', 'printer_id': str(printer['id'])},
            follow_redirects=False,
        )
        assert response.status_code == 303
        account = label_schema.get_account(username)
        assert account['role'] == 'printer'
        assert account['printer_id'] == printer['id']

    def test_preview_serves_label_assets(self):
        # 本地预览走根路径白名单；漏掉 labels.js/labels.css 会让暗门在本地失效
        client = admin_client()
        assert client.get('/labels.js').status_code == 200
        assert client.get('/labels.css').status_code == 200

    def test_printer_account_requires_printer_binding(self):
        client = admin_client()
        response = client.post(
            '/labels-admin/accounts',
            data={'username': f'bad_{uuid.uuid4().hex[:6]}', 'password': 'x', 'role': 'printer', 'printer_id': ''},
        )
        assert response.status_code == 422

    def test_query_by_code_returns_qr_and_orders(self):
        editor = _account('editor')
        printer_id = _printer('查询厂')
        short_code = _short_code()
        code = f'BZ-{uuid.uuid4().hex[:6].upper()}'
        with TestClient(app) as session:
            _login(session, editor)
            label = session.post('/api/labels', json={'code': code, 'name': '标签', 'short_code': short_code}).json()
            session.post('/api/labels/orders', json={'label_id': label['id'], 'quantity': 8888, 'printer_id': printer_id})

        page = admin_client().get('/labels-admin/query', params={'code': code.lower()})
        assert page.status_code == 200
        assert short_code in page.text
        assert '8888' in page.text

    def test_backlog_xlsx_lists_only_pending_orders(self):
        editor = _account('editor')
        pending_printer = _printer('待交货厂')
        arrived_printer = _printer('已交货厂')
        with TestClient(app) as session:
            _login(session, editor)
            pending_label = session.post(
                '/api/labels', json={'code': f'BZ-{uuid.uuid4().hex[:6].upper()}', 'name': '待交标签', 'short_code': _short_code()}
            ).json()
            arrived_label = session.post(
                '/api/labels', json={'code': f'BZ-{uuid.uuid4().hex[:6].upper()}', 'name': '已交标签', 'short_code': _short_code()}
            ).json()
            session.post('/api/labels/orders', json={'label_id': pending_label['id'], 'quantity': 1234, 'printer_id': pending_printer})
            arrived = session.post(
                '/api/labels/orders', json={'label_id': arrived_label['id'], 'quantity': 5678, 'printer_id': arrived_printer}
            ).json()
            session.patch(f"/api/labels/orders/{arrived['id']}", json={'arrived': True})

        response = admin_client().get('/labels-admin/backlog.xlsx')
        assert response.status_code == 200
        sheet = load_workbook(io.BytesIO(response.content)).active
        codes = [row[1] for row in sheet.iter_rows(min_row=2, values_only=True)]
        assert pending_label['code'] in codes
        assert arrived_label['code'] not in codes


def tearDownModule():
    from tests.label_test_utils import cleanup

    cleanup()
