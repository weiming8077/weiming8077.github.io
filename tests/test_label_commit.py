"""版号带图创建、详情统一保存与业务角色的后端测试。"""
from __future__ import annotations

import io
import json
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import contextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from admin.auth import COOKIE_NAME as ADMIN_COOKIE, create_session
from admin.db import db
from admin.main import app
from label_app import cli as label_cli
from label_app import schema as label_schema
from label_app.images import IMAGE_ROOT
from tests.test_label_management import _account, _login, _printer, _short_code

client = TestClient(app)


def _png_bytes(size=(80, 60), color=(20, 120, 180)) -> bytes:
    buffer = io.BytesIO()
    Image.new('RGB', size, color).save(buffer, format='PNG')
    return buffer.getvalue()


def _code() -> str:
    return f'BZ-{uuid.uuid4().hex[:8].upper()}'


def _create_label(session_client: TestClient, **overrides) -> dict:
    body = {'code': _code(), 'name': '统一保存测试标签', 'short_code': _short_code()}
    body.update(overrides)
    response = session_client.post('/api/labels', json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _upload(session_client: TestClient, label_id: int, color=(20, 120, 180)) -> dict:
    response = session_client.post(
        f'/api/labels/{label_id}/images',
        files={'file': ('label.png', _png_bytes(color=color), 'image/png')},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _create_order(session_client: TestClient, label_id: int, printer_id: int, quantity: int = 100) -> dict:
    response = session_client.post(
        '/api/labels/orders',
        json={'label_id': label_id, 'quantity': quantity, 'printer_id': printer_id},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _image_files(label_ids: list[int]) -> set[str]:
    files: set[str] = set()
    for label_id in label_ids:
        folder = IMAGE_ROOT / str(label_id)
        if folder.exists():
            files.update(str(path) for path in folder.rglob('*') if path.is_file())
    return files


def _database_state(label_ids: list[int]) -> dict:
    placeholders = ','.join('?' for _ in label_ids)
    with db() as conn:
        labels = conn.execute(
            f'SELECT * FROM lc_label WHERE id IN ({placeholders}) ORDER BY id', label_ids
        ).fetchall()
        orders = conn.execute(
            f'SELECT * FROM lc_order WHERE label_id IN ({placeholders}) ORDER BY id', label_ids
        ).fetchall()
        images = conn.execute(
            f'SELECT * FROM lc_label_image WHERE label_id IN ({placeholders}) ORDER BY id', label_ids
        ).fetchall()
        audits = conn.execute(
            f"SELECT * FROM lc_audit WHERE target_type = 'label' AND target_id IN ({placeholders}) ORDER BY id",
            label_ids,
        ).fetchall()
    return {
        'labels': [dict(row) for row in labels],
        'orders': [dict(row) for row in orders],
        'images': [dict(row) for row in images],
        'audits': [dict(row) for row in audits],
    }


def _full_order_payload(order: dict, **overrides) -> dict:
    payload = {
        'id': order['id'],
        'quantity': order['quantity'],
        'printer_id': order['printer_id'],
        'order_date': order['order_date'],
        'arrived': order['arrived'],
        'arrived_at': order['arrived_at'] or '',
        'note': order['note'],
    }
    payload.update(overrides)
    return payload


def _commit_payload(label: dict, orders: list[dict] | None = None) -> dict:
    return {
        'code': label['code'],
        'name': label['name'],
        'plate_date': label['plate_date'],
        'note': label['note'],
        'orders': orders or [],
        'delete_order_ids': [],
        'delete_image_ids': [],
    }


class LabelBundleTests(unittest.TestCase):
    def test_bundle_creates_label_and_all_images(self):
        editor = _account('editor')
        code = _code()
        with TestClient(app) as session:
            _login(session, editor)
            response = session.post(
                '/api/labels/bundle',
                data={'payload': json.dumps({
                    'code': code,
                    'name': '带图版号',
                    'plate_date': '2026-12-14',
                    'short_code': _short_code(),
                    'note': '一次创建',
                })},
                files=[
                    ('files', ('front.png', _png_bytes(color=(255, 0, 0)), 'image/png')),
                    ('files', ('back.png', _png_bytes(size=(100, 70), color=(0, 255, 0)), 'image/png')),
                ],
            )
            self.assertEqual(response.status_code, 201, response.text)
            created = response.json()
            self.assertEqual(created['code'], code)
            self.assertEqual(created['name'], '带图版号')
            self.assertEqual(created['plate_date'], '2026-12-14')
            self.assertEqual(created['note'], '一次创建')
            self.assertEqual(created['created_by'], editor['username'])
            images = session.get(f"/api/labels/{created['id']}/images")
            self.assertEqual(images.status_code, 200)
            self.assertEqual(len(images.json()['items']), 2)
            self.assertEqual({item['width'] for item in images.json()['items']}, {80, 100})
            with db() as conn:
                stored = conn.execute(
                    'SELECT path, thumb_path FROM lc_label_image WHERE label_id = ?', (created['id'],)
                ).fetchall()
            self.assertEqual(len(stored), 2)
            for row in stored:
                self.assertTrue(Path(row['path']).is_file())
                self.assertTrue(Path(row['thumb_path']).is_file())

    def test_bundle_requires_a_valid_image_and_rolls_back_all_files(self):
        editor = _account('editor')
        missing_code = _code()
        invalid_code = _code()
        before_files = set(IMAGE_ROOT.rglob('*')) if IMAGE_ROOT.exists() else set()
        with TestClient(app) as session:
            _login(session, editor)
            missing = session.post(
                '/api/labels/bundle',
                data={'payload': json.dumps({'code': missing_code, 'name': '无图'})},
            )
            self.assertEqual(missing.status_code, 422, missing.text)
            invalid = session.post(
                '/api/labels/bundle',
                data={'payload': json.dumps({'code': invalid_code, 'name': '坏图'})},
                files=[
                    ('files', ('valid.png', _png_bytes(), 'image/png')),
                    ('files', ('invalid.txt', b'not an image', 'text/plain')),
                ],
            )
            self.assertEqual(invalid.status_code, 422, invalid.text)
        with db() as conn:
            labels = conn.execute(
                'SELECT code FROM lc_label WHERE code IN (?, ?)', (missing_code, invalid_code)
            ).fetchall()
            images = conn.execute(
                "SELECT i.id FROM lc_label_image i JOIN lc_label l ON l.id = i.label_id "
                'WHERE l.code IN (?, ?)',
                (missing_code, invalid_code),
            ).fetchall()
        self.assertEqual(labels, [])
        self.assertEqual(images, [])
        after_files = set(IMAGE_ROOT.rglob('*')) if IMAGE_ROOT.exists() else set()
        self.assertEqual(after_files, before_files)

    def test_bundle_rejects_normalized_duplicate_without_adding_images(self):
        editor = _account('editor')
        code = _code()
        with TestClient(app) as session:
            _login(session, editor)
            first = session.post(
                '/api/labels/bundle',
                data={'payload': json.dumps({'code': code, 'name': '首个'})},
                files=[('files', ('one.png', _png_bytes(), 'image/png'))],
            )
            self.assertEqual(first.status_code, 201, first.text)
            label_id = first.json()['id']
            before = _database_state([label_id])
            before_files = _image_files([label_id])
            duplicate = session.post(
                '/api/labels/bundle',
                data={'payload': json.dumps({'code': f'  {code.lower()}  ', 'name': '重复'})},
                files=[('files', ('two.png', _png_bytes(color=(1, 2, 3)), 'image/png'))],
            )
            self.assertEqual(duplicate.status_code, 409, duplicate.text)
            self.assertEqual(_database_state([label_id]), before)
            self.assertEqual(_image_files([label_id]), before_files)


class LabelCommitTests(unittest.TestCase):
    def test_commit_updates_label_order_and_images_atomically(self):
        editor = _account('editor')
        first_printer = _printer()
        second_printer = _printer()
        with TestClient(app) as session:
            _login(session, editor)
            label = _create_label(session, name='保存前', plate_date='2026-01-01', note='旧备注')
            first_image = _upload(session, label['id'], color=(255, 0, 0))
            second_image = _upload(session, label['id'], color=(0, 255, 0))
            first_order = _create_order(session, label['id'], first_printer, 100)
            second_order = _create_order(session, label['id'], second_printer, 200)
            with db() as conn:
                removed_files = conn.execute(
                    'SELECT path, thumb_path FROM lc_label_image WHERE id = ?', (first_image['id'],)
                ).fetchone()
            new_code = _code()
            payload = _commit_payload(label)
            payload.update({
                'code': f'  {new_code.lower()}  ',
                'name': '保存后',
                'plate_date': '2026-12-14',
                'note': '新备注',
                'orders': [_full_order_payload(
                    first_order,
                    quantity=345,
                    printer_id=second_printer,
                    order_date='2026-12-01',
                    arrived=True,
                    arrived_at='2026-12-13',
                    note='已到货备注',
                )],
                'delete_order_ids': [second_order['id']],
                'delete_image_ids': [first_image['id']],
            })
            response = session.post(
                f"/api/labels/{label['id']}/commit",
                data={'payload': json.dumps(payload)},
                files=[('files', ('new.png', _png_bytes(size=(90, 50)), 'image/png'))],
            )
            self.assertEqual(response.status_code, 200, response.text)
            updated = response.json()
            self.assertEqual(set(updated), {
                'id', 'code', 'name', 'plate_date', 'status', 'note', 'short_code', 'created_by', 'created_at'
            })
            self.assertEqual(updated['code'], new_code.lower())
            self.assertEqual(updated['name'], '保存后')
            self.assertEqual(updated['plate_date'], '2026-12-14')
            self.assertEqual(updated['note'], '新备注')
            self.assertEqual(updated['short_code'], label['short_code'])
            orders = session.get(f"/api/labels/{label['id']}/orders").json()['items']
            self.assertEqual(len(orders), 1)
            self.assertEqual(orders[0]['id'], first_order['id'])
            self.assertEqual(orders[0]['quantity'], 345)
            self.assertEqual(orders[0]['printer_id'], second_printer)
            self.assertEqual(orders[0]['order_date'], '2026-12-01')
            self.assertTrue(orders[0]['arrived'])
            self.assertEqual(orders[0]['arrived_at'], '2026-12-13')
            self.assertEqual(orders[0]['note'], '已到货备注')
            images = session.get(f"/api/labels/{label['id']}/images").json()['items']
            self.assertEqual(len(images), 2)
            self.assertIn(second_image['id'], {item['id'] for item in images})
            self.assertNotIn(first_image['id'], {item['id'] for item in images})
            self.assertFalse(Path(removed_files['path']).exists())
            self.assertFalse(Path(removed_files['thumb_path']).exists())
            with db() as conn:
                audit = conn.execute(
                    "SELECT * FROM lc_audit WHERE action = 'label.commit' AND target_id = ? ORDER BY id DESC",
                    (label['id'],),
                ).fetchone()
            self.assertIsNotNone(audit)
            self.assertIn(label['code'], audit['before'])
            self.assertIn(new_code.lower(), audit['after'])

    def test_commit_rejects_deleting_last_image_without_changing_database(self):
        editor = _account('editor')
        printer_id = _printer()
        with TestClient(app) as session:
            _login(session, editor)
            label = _create_label(session)
            image = _upload(session, label['id'])
            order = _create_order(session, label['id'], printer_id)
            before = _database_state([label['id']])
            before_files = _image_files([label['id']])
            payload = _commit_payload(label, [_full_order_payload(order, quantity=999)])
            payload.update({'code': _code(), 'name': '不应保存', 'delete_image_ids': [image['id']]})
            response = session.post(
                f"/api/labels/{label['id']}/commit",
                data={'payload': json.dumps(payload)},
            )
            self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(_database_state([label['id']]), before)
            self.assertEqual(_image_files([label['id']]), before_files)
            for path in before_files:
                self.assertTrue(Path(path).is_file())

    def test_commit_rejects_order_from_another_label_without_any_changes(self):
        editor = _account('editor')
        printer_id = _printer()
        with TestClient(app) as session:
            _login(session, editor)
            label = _create_label(session)
            other = _create_label(session)
            image = _upload(session, label['id'])
            _upload(session, other['id'])
            own_order = _create_order(session, label['id'], printer_id)
            other_order = _create_order(session, other['id'], printer_id)
            before = _database_state([label['id'], other['id']])
            before_files = _image_files([label['id'], other['id']])
            payload = _commit_payload(label, [_full_order_payload(other_order, quantity=888)])
            payload.update({'code': _code(), 'delete_image_ids': [image['id']]})
            response = session.post(
                f"/api/labels/{label['id']}/commit",
                data={'payload': json.dumps(payload)},
                files=[('files', ('new.png', _png_bytes(), 'image/png'))],
            )
            self.assertEqual(response.status_code, 422, response.text)
            self.assertEqual(own_order['label_id'], label['id'])
            self.assertEqual(_database_state([label['id'], other['id']]), before)
            self.assertEqual(_image_files([label['id'], other['id']]), before_files)

    def test_commit_validates_code_order_fields_and_related_deletes(self):
        editor = _account('editor')
        printer_id = _printer()
        with TestClient(app) as session:
            _login(session, editor)
            label = _create_label(session)
            other = _create_label(session)
            own_image = _upload(session, label['id'])
            other_image = _upload(session, other['id'])
            own_order = _create_order(session, label['id'], printer_id)
            other_order = _create_order(session, other['id'], printer_id)
            before = _database_state([label['id'], other['id']])
            before_files = _image_files([label['id'], other['id']])
            valid_order = _full_order_payload(own_order)
            cases = [
                ('empty-code', {'code': '  ', 'orders': [valid_order]}, 422),
                ('duplicate-code', {'code': f' {other["code"].lower()} ', 'orders': [valid_order]}, 409),
                ('zero-quantity', {'orders': [_full_order_payload(own_order, quantity=0)]}, 422),
                ('missing-printer', {'orders': [_full_order_payload(own_order, printer_id=99999999)]}, 422),
                ('unowned-order-delete', {'delete_order_ids': [other_order['id']]}, 422),
                ('unowned-image-delete', {'delete_image_ids': [other_image['id']]}, 422),
            ]
            for name, changes, expected_status in cases:
                with self.subTest(name=name):
                    payload = _commit_payload(label)
                    payload.update(changes)
                    response = session.post(
                        f"/api/labels/{label['id']}/commit",
                        data={'payload': json.dumps(payload)},
                        files=[('files', ('new.png', _png_bytes(), 'image/png'))],
                    )
                    self.assertEqual(response.status_code, expected_status, response.text)
                    self.assertEqual(_database_state([label['id'], other['id']]), before)
                    self.assertEqual(_image_files([label['id'], other['id']]), before_files)
            missing_payload = _commit_payload(label)
            missing = session.post(
                '/api/labels/99999999/commit', data={'payload': json.dumps(missing_payload)}
            )
            self.assertEqual(missing.status_code, 404, missing.text)
            self.assertEqual(_database_state([label['id'], other['id']]), before)
            self.assertTrue(own_image['id'])


class PrinterReadScopeTests(unittest.TestCase):
    def test_printer_cannot_list_images_for_another_printers_label(self):
        mine = _printer()
        other = _printer()
        editor = _account('editor')
        with TestClient(app) as editor_session:
            _login(editor_session, editor)
            label = _create_label(editor_session)
            _upload(editor_session, label['id'])
            _create_order(editor_session, label['id'], other)
        printer_account = _account('printer', mine)
        with TestClient(app) as printer_session:
            _login(printer_session, printer_account)
            response = printer_session.get(f"/api/labels/{label['id']}/images")
            self.assertEqual(response.status_code, 404, response.text)


class SalesRoleTests(unittest.TestCase):
    def _create_sales_account(self) -> dict:
        admin = _account('admin')
        sales = {'username': f'test_sales_{uuid.uuid4().hex[:8]}', 'password': 'Passw0rd!'}
        with TestClient(app) as admin_session:
            _login(admin_session, admin)
            response = admin_session.post(
                '/api/labels/accounts', json={**sales, 'role': 'sales', 'printer_id': None}
            )
            self.assertEqual(response.status_code, 201, response.text)
        return sales

    def test_sales_reads_all_labels_images_orders_and_arrival_state(self):
        sales = self._create_sales_account()
        editor = _account('editor')
        first_printer = _printer()
        second_printer = _printer()
        short_code = _short_code()
        with TestClient(app) as editor_session:
            _login(editor_session, editor)
            first = _create_label(editor_session, short_code=short_code)
            second = _create_label(editor_session, short_code=short_code)
            image = _upload(editor_session, first['id'])
            first_order = _create_order(editor_session, first['id'], first_printer, 100)
            _create_order(editor_session, first['id'], second_printer, 200)
            arrived = editor_session.patch(
                f"/api/labels/orders/{first_order['id']}",
                json={'arrived': True, 'arrived_at': '2026-12-14'},
            )
            self.assertEqual(arrived.status_code, 200)
        with TestClient(app) as sales_session:
            _login(sales_session, sales)
            me = sales_session.get('/api/labels/me').json()
            self.assertEqual(me['role'], 'sales')
            self.assertIsNone(me['printer_id'])
            listing = sales_session.get('/api/labels', params={'short_code': short_code})
            self.assertEqual(listing.status_code, 200)
            self.assertEqual({item['id'] for item in listing.json()['items']}, {first['id'], second['id']})
            self.assertEqual(sales_session.get(f"/api/labels/{second['id']}").status_code, 200)
            images = sales_session.get(f"/api/labels/{first['id']}/images")
            self.assertEqual(images.status_code, 200)
            self.assertEqual(len(images.json()['items']), 1)
            self.assertEqual(sales_session.get(f"/api/labels/images/{image['id']}").status_code, 200)
            orders = sales_session.get(f"/api/labels/{first['id']}/orders")
            self.assertEqual(orders.status_code, 200)
            self.assertEqual(len(orders.json()['items']), 2)
            arrived_order = next(item for item in orders.json()['items'] if item['id'] == first_order['id'])
            self.assertTrue(arrived_order['arrived'])
            self.assertEqual(arrived_order['arrived_at'], '2026-12-14')
            printers = sales_session.get('/api/labels/printers/list')
            self.assertEqual(printers.status_code, 200)
            self.assertTrue({first_printer, second_printer}.issubset(
                {item['id'] for item in printers.json()['items']}
            ))

    def test_sales_gets_403_from_every_business_write_endpoint(self):
        sales = self._create_sales_account()
        editor = _account('editor')
        printer_id = _printer()
        with TestClient(app) as editor_session:
            _login(editor_session, editor)
            label = _create_label(editor_session)
            order = _create_order(editor_session, label['id'], printer_id)
        with TestClient(app) as sales_session:
            _login(sales_session, sales)
            commit_payload = _commit_payload(label)
            requests = [
                ('POST', '/api/labels', {'json': {'code': _code()}}),
                ('PATCH', f"/api/labels/{label['id']}", {'json': {'name': '越权'}}),
                ('DELETE', f"/api/labels/{label['id']}", {}),
                ('POST', '/api/labels/orders', {'json': {
                    'label_id': label['id'], 'quantity': 1, 'printer_id': printer_id
                }}),
                ('PATCH', f"/api/labels/orders/{order['id']}", {'json': {'arrived': True}}),
                ('DELETE', f"/api/labels/orders/{order['id']}", {}),
                ('POST', f"/api/labels/{label['id']}/images", {
                    'files': {'file': ('label.png', _png_bytes(), 'image/png')}
                }),
                ('POST', '/api/labels/bundle', {
                    'data': {'payload': json.dumps({'code': _code()})},
                    'files': [('files', ('label.png', _png_bytes(), 'image/png'))],
                }),
                ('POST', f"/api/labels/{label['id']}/commit", {
                    'data': {'payload': json.dumps(commit_payload)}
                }),
                ('POST', '/api/labels/printers', {'json': {'name': f'厂_{uuid.uuid4().hex[:6]}'}}),
                ('POST', '/api/labels/accounts', {'json': {
                    'username': f'test_denied_{uuid.uuid4().hex[:6]}', 'password': 'x', 'role': 'editor'
                }}),
            ]
            for method, url, kwargs in requests:
                with self.subTest(method=method, url=url):
                    response = sales_session.request(method, url, **kwargs)
                    self.assertEqual(response.status_code, 403, response.text)

    def test_admin_form_and_cli_create_unbound_sales_accounts(self):
        admin_client = TestClient(app, follow_redirects=False)
        admin_client.cookies.set(ADMIN_COOKIE, create_session('admin'))
        form_username = f'test_sales_form_{uuid.uuid4().hex[:6]}'
        response = admin_client.post(
            '/labels-admin/accounts',
            data={'username': form_username, 'password': 'Passw0rd!', 'role': 'sales', 'printer_id': ''},
            follow_redirects=False,
        )
        self.assertEqual(response.status_code, 303, response.text)
        form_account = label_schema.get_account(form_username)
        self.assertEqual(form_account['role'], 'sales')
        self.assertIsNone(form_account['printer_id'])

        cli_username = f'test_sales_cli_{uuid.uuid4().hex[:6]}'
        with redirect_stdout(io.StringIO()):
            result = label_cli.main([
                'add-account', '--username', cli_username, '--password', 'Passw0rd!', '--role', 'sales'
            ])
        self.assertEqual(result, 0)
        cli_account = label_schema.get_account(cli_username)
        self.assertEqual(cli_account['role'], 'sales')
        self.assertIsNone(cli_account['printer_id'])

    def test_account_migration_preserves_existing_rows_and_allows_sales(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            database_path = Path(temporary_directory) / 'migration.db'
            connection = sqlite3.connect(database_path)
            connection.executescript("""
                CREATE TABLE printer (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    note TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
                );
                CREATE TABLE lc_account (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL CHECK (role IN ('admin','editor','printer')),
                    printer_id INTEGER REFERENCES printer(id),
                    active INTEGER NOT NULL DEFAULT 1,
                    failed_count INTEGER NOT NULL DEFAULT 0,
                    locked_until REAL NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
                );
            """)
            connection.execute("INSERT INTO printer (id, name, note) VALUES (7, '厂_迁移', '保留')")
            connection.execute(
                'INSERT INTO lc_account '
                '(id, username, password_hash, role, printer_id, active, failed_count, locked_until, created_at) '
                "VALUES (42, 'test_legacy', 'stored-password-hash', 'printer', 7, 0, 4, 123456.5, '2026-01-02 03:04:05')"
            )
            connection.commit()
            connection.close()

            @contextmanager
            def temporary_db():
                conn = sqlite3.connect(database_path)
                conn.row_factory = sqlite3.Row
                conn.execute('PRAGMA foreign_keys=ON')
                try:
                    yield conn
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
                finally:
                    conn.close()

            with patch.object(label_schema, 'db', temporary_db):
                label_schema.init_tables()
                connection = sqlite3.connect(database_path)
                connection.row_factory = sqlite3.Row
                table_sql = connection.execute(
                    "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'lc_account'"
                ).fetchone()['sql']
                preserved = dict(connection.execute(
                    'SELECT * FROM lc_account WHERE id = 42'
                ).fetchone())
                connection.close()
                self.assertIn('sales', table_sql)
                self.assertEqual(preserved, {
                    'id': 42,
                    'username': 'test_legacy',
                    'password_hash': 'stored-password-hash',
                    'role': 'printer',
                    'printer_id': 7,
                    'active': 0,
                    'failed_count': 4,
                    'locked_until': 123456.5,
                    'created_at': '2026-01-02 03:04:05',
                })
                sales_id = label_schema.create_account('test_migrated_sales', 'Passw0rd!', 'sales')
                sales = label_schema.get_account('test_migrated_sales')
                self.assertEqual(sales['id'], sales_id)
                self.assertEqual(sales['role'], 'sales')
                self.assertIsNone(sales['printer_id'])


def tearDownModule():
    from tests.label_test_utils import cleanup

    cleanup()
