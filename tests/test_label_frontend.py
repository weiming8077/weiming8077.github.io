"""版号管理前端：暗门、登录、面板渲染（后端接口用路由拦截模拟）。"""
from __future__ import annotations

import functools
import http.server
import json
import threading
import unittest

from playwright.sync_api import sync_playwright

from admin import gen

ACCOUNT_EDITOR = {'username': 'zhang', 'role': 'editor', 'printer_id': None}
ACCOUNT_PRINTER = {'username': 'print_x', 'role': 'printer', 'printer_id': 3}

LABELS = {'items': [
    {'id': 11, 'code': 'BY-2026-001', 'name': 'AAA 400mAh 欧标标签', 'status': 'active'},
]}
IMAGES = {'items': [{'id': 21, 'url': '/api/labels/images/21', 'thumb': '/api/labels/images/21/thumb'}]}
ORDERS = {'items': [
    {'id': 31, 'label_id': 11, 'quantity': 50000, 'order_date': '2026-12-01', 'arrived': False, 'arrived_at': None},
]}


def _fulfil(route, payload, status=200):
    route.fulfill(status=status, content_type='application/json', body=json.dumps(payload))


class LabelPanelTests(unittest.TestCase):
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

    def _page(self, account, direct=False):
        page = self.browser.new_page(viewport={'width': 390, 'height': 900})
        page.route('**/api/labels/**', lambda route: self._handle(route, account))
        suffix = '&labels=1' if direct else ''
        page.goto(f'{self.base}/?m=BY-NM-AAA-0400&b=2026-12{suffix}', wait_until='networkidle')
        page.wait_for_selector('#product', state='visible')
        return page

    def _handle(self, route, account):
        url = route.request.url
        if url.endswith('/login'):
            _fulfil(route, account)
        elif '/orders' in url:
            _fulfil(route, ORDERS)
        elif '/images' in url:
            _fulfil(route, IMAGES)
        elif url.rstrip('/').endswith('/printers/list'):
            _fulfil(route, {'items': [{'id': 3, 'name': 'X 印刷厂'}]})
        else:
            _fulfil(route, LABELS)

    def test_four_taps_do_nothing_and_five_taps_open_login(self):
        page = self._page(ACCOUNT_EDITOR)
        card = page.locator('.verify')
        for _ in range(4):
            card.click(position={'x': 40, 'y': 30})
            page.wait_for_timeout(120)
        self.assertTrue(page.locator('#labels-overlay').is_hidden())

        card.click(position={'x': 40, 'y': 30})
        page.wait_for_timeout(300)
        self.assertTrue(page.locator('#labels-overlay').is_visible())
        self.assertTrue(page.locator('#labels-overlay input[name=username]').is_visible())
        page.close()

    def test_question_mark_parameter_opens_panel_directly(self):
        page = self.browser.new_page(viewport={'width': 390, 'height': 900})
        page.route('**/api/labels/**', lambda route: self._handle(route, ACCOUNT_EDITOR))
        page.goto(f'{self.base}/?m=BY-NM-AAA-0400&b=2026-12&labels=1', wait_until='networkidle')
        self.assertTrue(page.locator('#labels-overlay').is_visible())
        page.close()

    def test_editor_sees_labels_images_orders_and_add_forms(self):
        page = self._page(ACCOUNT_EDITOR, direct=True)
        page.fill('#labels-overlay input[name=username]', 'zhang')
        page.fill('#labels-overlay input[name=password]', 'Passw0rd!')
        page.click('#labels-overlay button[type=submit]')
        page.wait_for_selector('.labels-card')
        self.assertIn('BY-2026-001', page.locator('.labels-card').inner_text())
        self.assertTrue(page.locator('.labels-form.labels-new').is_visible())
        self.assertTrue(page.locator('.labels-orders input[type=checkbox]').is_visible())
        self.assertFalse(page.locator('.labels-orders input[type=checkbox]').is_disabled())
        page.close()

    def test_editor_sees_edit_and_delete_controls(self):
        page = self._page(ACCOUNT_EDITOR, direct=True)
        page.fill('#labels-overlay input[name=username]', 'zhang')
        page.fill('#labels-overlay input[name=password]', 'Passw0rd!')
        page.click('#labels-overlay button[type=submit]')
        page.wait_for_selector('.labels-card')
        actions = page.locator('.labels-card-actions .labels-btn')
        self.assertEqual(actions.count(), 2)
        self.assertTrue(page.locator('.labels-card-actions .labels-danger').is_visible())
        self.assertEqual(page.locator('.labels-order-actions .labels-danger').count(), 1)

        actions.first.click()
        self.assertTrue(page.locator('.labels-edit').is_visible())
        self.assertEqual(page.locator('.labels-edit input[name=code]').input_value(), 'BY-2026-001')
        page.close()

    def test_panel_is_full_screen_with_touch_sized_controls(self):
        page = self._page(ACCOUNT_EDITOR, direct=True)
        page.fill('#labels-overlay input[name=username]', 'zhang')
        page.fill('#labels-overlay input[name=password]', 'Passw0rd!')
        page.click('#labels-overlay button[type=submit]')
        page.wait_for_selector('.labels-card')
        sheet = page.locator('.labels-sheet').bounding_box()
        self.assertGreaterEqual(sheet['height'], 880)
        font_size = page.locator('.labels-card .labels-code').evaluate(
            'node => parseFloat(getComputedStyle(node).fontSize)'
        )
        self.assertGreaterEqual(font_size, 17)
        height = page.locator('.labels-card-actions .labels-btn').first.evaluate(
            'node => node.getBoundingClientRect().height'
        )
        self.assertGreaterEqual(height, 44)
        page.close()

    def test_printer_sees_readonly_view(self):
        page = self._page(ACCOUNT_PRINTER, direct=True)
        page.fill('#labels-overlay input[name=username]', 'print_x')
        page.fill('#labels-overlay input[name=password]', 'Passw0rd!')
        page.click('#labels-overlay button[type=submit]')
        page.wait_for_selector('.labels-card')
        self.assertEqual(page.locator('.labels-form.labels-new').count(), 0)
        self.assertTrue(page.locator('.labels-orders input[type=checkbox]').is_disabled())
        self.assertEqual(page.locator('.labels-card-actions').count(), 0)
        self.assertEqual(page.locator('.labels-order-actions').count(), 0)
        page.close()

    def test_public_page_has_no_extra_layout_element(self):
        page = self.browser.new_page(viewport={'width': 390, 'height': 900})
        page.goto(f'{self.base}/?m=BY-NM-AAA-0400&b=2026-12', wait_until='networkidle')
        page.wait_for_selector('#product', state='visible')
        self.assertEqual(page.locator('#labels-overlay').count(), 0)
        self.assertTrue(page.locator('.verify').is_visible())
        page.close()
