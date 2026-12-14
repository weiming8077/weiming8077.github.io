"""版号管理全屏多页面界面：导航、草稿保存、只读角色与手机布局。"""
from __future__ import annotations

import copy
import functools
import http.server
import json
import re
import threading
import unittest
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright

from admin import gen

ACCOUNT_EDITOR = {'username': 'zhang', 'role': 'editor', 'printer_id': None}
ACCOUNT_PRINTER = {'username': 'print_x', 'role': 'printer', 'printer_id': 3}
ACCOUNT_SALES = {'username': 'sales_x', 'role': 'sales', 'printer_id': None}

INITIAL_STATE = {
    'labels': [
        {'id': 11, 'code': 'BY-2026-001', 'name': 'AAA 400mAh 欧标标签', 'plate_date': '2026-12-01',
         'status': 'active', 'note': '', 'short_code': 'AA100261203', 'created_at': '2026-12-01 09:00:00'},
    ],
    'images': [
        {'id': 21, 'label_id': 11, 'url': '/api/labels/images/21', 'thumb': '/api/labels/images/21/thumb',
         'width': 1200, 'height': 800},
    ],
    'orders': [
        {'id': 31, 'label_id': 11, 'quantity': 50000, 'printer_id': 3, 'order_date': '2026-12-01',
         'arrived': False, 'arrived_at': None, 'note': ''},
    ],
    'printers': [{'id': 3, 'name': 'X 印刷厂'}, {'id': 4, 'name': 'Y 印刷厂'}],
    'commits': [],
    'bundles': [],
}


def _fulfil(route, payload, status=200):
    route.fulfill(status=status, content_type='application/json', body=json.dumps(payload))


def _multipart_payload(route):
    raw = route.request.post_data_buffer or b''
    text = raw.decode('utf-8', 'ignore')
    match = re.search(r'name="payload"\r\n\r\n(.*?)\r\n--', text, re.S)
    assert match, text[:500]
    return json.loads(match.group(1))


class LabelAppTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(gen.OUTPUT_SITE))
        cls.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.server.server_port}'
        cls.playwright = sync_playwright().start()
        cls.browser = cls.playwright.chromium.launch(headless=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.playwright.stop()
        cls.server.shutdown()
        cls.server.server_close()

    def _page(self, account, direct=True, width=390):
        page = self.browser.new_page(viewport={'width': width, 'height': 900})
        page.set_default_timeout(6000)
        state = copy.deepcopy(INITIAL_STATE)
        page.route('**/api/labels/**', lambda route: self._handle(route, account, state))
        suffix = '?m=BY-NM-AAA-0400&b=2026-12' + ('&labels=1' if direct else '')
        page.goto(f'{self.base}/{suffix}', wait_until='networkidle')
        page.wait_for_selector('#product', state='visible')
        return page, state

    def _handle(self, route, account, state):
        request = route.request
        method = request.method
        path = urlparse(request.url).path.rstrip('/')
        if path.endswith('/login'):
            return _fulfil(route, account)
        if path.endswith('/logout'):
            return _fulfil(route, {'ok': True})
        if path.endswith('/printers/list'):
            return _fulfil(route, {'items': state['printers']})
        if path.endswith('/api/labels') and method == 'GET':
            return _fulfil(route, {'items': state['labels']})
        if path.endswith('/bundle') and method == 'POST':
            payload = _multipart_payload(route)
            state['bundles'].append(payload)
            label_id = max(item['id'] for item in state['labels']) + 1
            label = {'id': label_id, 'status': 'active', 'created_at': '2026-12-14 10:00:00', **payload}
            state['labels'].insert(0, label)
            state['images'].append({
                'id': 90 + label_id, 'label_id': label_id, 'url': '/api/labels/images/90',
                'thumb': '/api/labels/images/90/thumb', 'width': 800, 'height': 600,
            })
            return _fulfil(route, label, 201)

        order_match = re.fullmatch(r'/api/labels/(\d+)/orders', path)
        if order_match and method == 'GET':
            label_id = int(order_match.group(1))
            return _fulfil(route, {'items': [o for o in state['orders'] if o['label_id'] == label_id]})
        image_match = re.fullmatch(r'/api/labels/(\d+)/images', path)
        if image_match and method == 'GET':
            label_id = int(image_match.group(1))
            return _fulfil(route, {'items': [i for i in state['images'] if i['label_id'] == label_id]})
        commit_match = re.fullmatch(r'/api/labels/(\d+)/commit', path)
        if commit_match and method == 'POST':
            label_id = int(commit_match.group(1))
            payload = _multipart_payload(route)
            state['commits'].append(payload)
            label = next(item for item in state['labels'] if item['id'] == label_id)
            for key in ('code', 'name', 'plate_date', 'note'):
                label[key] = payload.get(key, '')
            for order_payload in payload.get('orders', []):
                order = next(item for item in state['orders'] if item['id'] == order_payload['id'])
                order.update(order_payload)
            state['orders'] = [
                item for item in state['orders'] if item['id'] not in payload.get('delete_order_ids', [])
            ]
            state['images'] = [
                item for item in state['images'] if item['id'] not in payload.get('delete_image_ids', [])
            ]
            return _fulfil(route, label)
        if path.endswith('/orders') and method == 'POST':
            payload = request.post_data_json
            order_id = max(item['id'] for item in state['orders']) + 1
            order = {'id': order_id, 'arrived': False, 'arrived_at': None, 'note': '', **payload}
            state['orders'].insert(0, order)
            return _fulfil(route, order, 201)
        delete_match = re.fullmatch(r'/api/labels/(\d+)', path)
        if delete_match and method == 'DELETE':
            label_id = int(delete_match.group(1))
            state['labels'] = [item for item in state['labels'] if item['id'] != label_id]
            return _fulfil(route, None, 204)
        return _fulfil(route, {'detail': f'unhandled {method} {path}'}, 404)

    def _login(self, page, account=ACCOUNT_EDITOR):
        page.fill('#labels-overlay input[name=username]', account['username'])
        page.fill('#labels-overlay input[name=password]', 'Passw0rd!')
        page.click('#labels-overlay button[type=submit]')
        page.wait_for_selector('.labels-home')
        page.wait_for_selector('.labels-code-button')

    def _open_detail(self, page):
        if not page.locator('.labels-home').count():
            self._login(page)
        page.locator('.labels-code-button', has_text='BY-2026-001').click()
        page.wait_for_selector('.labels-detail')

    def test_public_page_and_hidden_entry(self):
        page, _ = self._page(ACCOUNT_EDITOR, direct=False)
        self.assertEqual(page.locator('#labels-overlay').count(), 0)
        card = page.locator('.verify')
        for _ in range(4):
            card.click(position={'x': 40, 'y': 30})
            page.wait_for_timeout(100)
        self.assertEqual(page.locator('#labels-overlay').count(), 0)
        card.click(position={'x': 40, 'y': 30})
        page.wait_for_selector('#labels-overlay input[name=username]')
        page.close()

    def test_home_contains_only_add_button_and_codes(self):
        page, _ = self._page(ACCOUNT_EDITOR)
        self._login(page)
        self.assertTrue(page.locator('.labels-add-open').is_visible())
        self.assertEqual(page.locator('.labels-code-button').count(), 1)
        self.assertNotIn('AAA 400mAh', page.locator('.labels-home').inner_text())
        self.assertNotIn('50,000', page.locator('.labels-home').inner_text())
        self.assertEqual(page.locator('.labels-home .labels-thumbs').count(), 0)
        self.assertEqual(page.locator('.labels-home form').count(), 0)
        page.close()

    def test_new_label_uses_own_page_then_returns_home(self):
        page, state = self._page(ACCOUNT_EDITOR)
        self._login(page)
        page.click('.labels-add-open')
        page.wait_for_selector('.labels-new')
        self.assertEqual(page.locator('.labels-home').count(), 0)
        page.fill('.labels-new input[name=code]', 'BY-2026-002')
        page.fill('.labels-new input[name=name]', '新版标签')
        page.locator('.labels-new input[type=file]').set_input_files({
            'name': 'label.png', 'mimeType': 'image/png', 'buffer': b'fake-image',
        })
        page.click('.labels-new button[type=submit]')
        page.wait_for_selector('.labels-home')
        self.assertEqual(len(state['bundles']), 1)
        self.assertEqual(state['bundles'][0]['code'], 'BY-2026-002')
        self.assertTrue(page.locator('.labels-code-button', has_text='BY-2026-002').is_visible())
        page.close()

    def test_detail_is_directly_editable_with_bottom_actions(self):
        page, _ = self._page(ACCOUNT_EDITOR)
        self._open_detail(page)
        self.assertEqual(page.locator('.labels-detail input[name=code]').input_value(), 'BY-2026-001')
        self.assertEqual(page.locator('.labels-detail input[name=name]').input_value(), 'AAA 400mAh 欧标标签')
        self.assertEqual(page.locator('.labels-order-editor').count(), 1)
        self.assertTrue(page.locator('.labels-go-order').is_visible())
        self.assertTrue(page.locator('.labels-delete-label').is_visible())
        self.assertTrue(page.locator('.labels-back').is_visible())
        self.assertEqual(page.get_by_role('button', name='编辑版号').count(), 0)
        page.close()

    def test_back_only_prompts_when_dirty_and_discard_does_not_commit(self):
        page, state = self._page(ACCOUNT_EDITOR)
        self._open_detail(page)
        page.locator('.labels-detail .labels-back').click()
        page.wait_for_selector('.labels-home')
        self.assertEqual(page.locator('.labels-modal').count(), 0)

        self._open_detail(page)
        page.fill('.labels-detail input[name=name]', '改过的名称')
        page.locator('.labels-detail .labels-back').click()
        page.wait_for_selector('.labels-modal')
        page.click('.labels-continue-edit')
        self.assertTrue(page.locator('.labels-detail').is_visible())
        page.locator('.labels-detail .labels-back').click()
        page.click('.labels-discard')
        page.wait_for_selector('.labels-home')
        self.assertEqual(state['commits'], [])
        page.close()

    def test_save_and_return_commits_label_orders_and_images(self):
        page, state = self._page(ACCOUNT_EDITOR)
        self._open_detail(page)
        page.fill('.labels-detail input[name=name]', '整页保存名称')
        page.fill('.labels-order-editor input[name=quantity]', '66000')
        page.locator('.labels-detail input[type=file]').set_input_files({
            'name': 'new.png', 'mimeType': 'image/png', 'buffer': b'new-image',
        })
        page.click('.labels-image-delete')
        page.locator('.labels-detail .labels-back').click()
        page.click('.labels-save-return')
        page.wait_for_selector('.labels-home')
        self.assertEqual(len(state['commits']), 1)
        payload = state['commits'][0]
        self.assertEqual(payload['name'], '整页保存名称')
        self.assertEqual(payload['orders'][0]['quantity'], 66000)
        self.assertEqual(payload['delete_image_ids'], [21])
        page.close()

    def test_order_page_and_image_viewer_return_to_detail(self):
        page, state = self._page(ACCOUNT_EDITOR)
        self._open_detail(page)
        page.click('.labels-thumb')
        page.wait_for_selector('.labels-viewer')
        page.locator('.labels-viewer .labels-back').click()
        page.wait_for_selector('.labels-detail')

        page.click('.labels-go-order')
        page.wait_for_selector('.labels-order-page')
        page.fill('.labels-order-page input[name=quantity]', '8000')
        page.select_option('.labels-order-page select', '4')
        page.click('.labels-order-page button[type=submit]')
        page.wait_for_selector('.labels-detail')
        self.assertEqual(state['orders'][-1]['quantity'] if state['orders'][0]['id'] == 31 else state['orders'][0]['quantity'], 8000)
        self.assertEqual(page.locator('.labels-order-editor').count(), 2)
        page.close()

    def test_sales_and_printer_have_readonly_home_and_detail(self):
        for account in (ACCOUNT_SALES, ACCOUNT_PRINTER):
            with self.subTest(role=account['role']):
                page, _ = self._page(account)
                self._login(page, account)
                self.assertEqual(page.locator('.labels-add-open').count(), 0)
                page.locator('.labels-code-button').first.click()
                page.wait_for_selector('.labels-detail')
                page.wait_for_selector('.labels-order-readonly')
                self.assertEqual(page.locator('.labels-detail input[name=code]').count(), 0)
                self.assertEqual(page.locator('.labels-go-order').count(), 0)
                self.assertEqual(page.locator('.labels-delete-label').count(), 0)
                self.assertEqual(page.locator('.labels-order-editor input').count(), 0)
                self.assertIn('50,000', page.locator('.labels-detail').inner_text())
                page.close()

    def test_browser_back_follows_view_hierarchy(self):
        page, _ = self._page(ACCOUNT_EDITOR)
        self._open_detail(page)
        page.click('.labels-go-order')
        page.wait_for_selector('.labels-order-page')
        page.go_back()
        page.wait_for_selector('.labels-detail')
        page.go_back()
        page.wait_for_selector('.labels-home')
        page.go_back()
        page.wait_for_selector('#labels-overlay', state='hidden')
        page.close()

    def test_last_image_cannot_be_marked_for_delete(self):
        page, _ = self._page(ACCOUNT_EDITOR)
        self._open_detail(page)
        page.click('.labels-image-delete')
        self.assertIn('至少保留一张', page.locator('.labels-page-error').inner_text())
        self.assertEqual(page.locator('.labels-image-pending-delete').count(), 0)
        page.close()

    def test_no_horizontal_overflow_on_common_phone_widths(self):
        for width in (320, 360, 390, 430):
            with self.subTest(width=width):
                page, _ = self._page(ACCOUNT_EDITOR, width=width)
                self._open_detail(page)
                overflow = page.evaluate('document.documentElement.scrollWidth > window.innerWidth')
                sheet_overflow = page.locator('.labels-sheet').evaluate('node => node.scrollWidth > node.clientWidth')
                self.assertFalse(overflow)
                self.assertFalse(sheet_overflow)
                page.close()
