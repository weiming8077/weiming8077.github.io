"""启动脚本防线：端口探测容错、启动后版本校验、bat 不得假报成功。"""
from __future__ import annotations

import subprocess
import unittest
from pathlib import Path
from unittest import mock

from admin import ensure_server

ROOT = Path(__file__).resolve().parents[1]
BAT = ROOT / '启动管理平台.bat'


class EnsureServerTests(unittest.TestCase):
    def test_port_scan_survives_empty_stdout(self):
        completed = subprocess.CompletedProcess(args=['netstat'], returncode=0, stdout=None, stderr=None)
        with mock.patch.object(ensure_server.subprocess, 'run', return_value=completed):
            self.assertEqual(ensure_server.listening_pids(), [])

    def test_verify_mode_returns_failure_when_no_service(self):
        with mock.patch.object(ensure_server, 'fetch', return_value=None):
            self.assertEqual(ensure_server.verify_started(timeout=0.6), 3)

    def test_verify_mode_rejects_stale_fingerprint(self):
        with mock.patch.object(ensure_server, 'fetch', return_value={'app': 'boyan-admin', 'code_fingerprint': 'old'}):
            self.assertEqual(ensure_server.verify_started(timeout=0.6), 3)

    def test_bat_verifies_code_before_reporting_success(self):
        text = BAT.read_text(encoding='ascii')
        verify_at = text.index('ensure_server.py" --verify')
        success_at = text.index('[OK] Server started with the latest code.')
        self.assertLess(verify_at, success_at)
        self.assertIn(':start_failed', text)
        self.assertNotIn('if %TRIES% GEQ 40 goto :ready', text)
