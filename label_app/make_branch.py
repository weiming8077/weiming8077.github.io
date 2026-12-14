"""在 GitHub 上从 main 创建 labels 分支（若已存在则跳过）。"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOKEN = (ROOT / '.github_token').read_text(encoding='utf-8').strip()
REPO = 'weiming8077/weiming8077.github.io'
API = f'https://api.github.com/repos/{REPO}'


def call(method: str, url: str, payload: dict | None = None) -> dict:
    data = json.dumps(payload).encode('utf-8') if payload else None
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            'Authorization': f'Bearer {TOKEN}',
            'Accept': 'application/vnd.github+json',
            'User-Agent': 'boyan-branch',
            'Content-Type': 'application/json',
        },
    )
    with urllib.request.urlopen(request, timeout=40) as response:
        return json.loads(response.read().decode('utf-8'))


try:
    call('GET', f'{API}/git/ref/heads/labels')
    print('分支已存在: labels')
except urllib.error.HTTPError as error:
    if error.code != 404:
        raise
    main = call('GET', f'{API}/git/ref/heads/main')
    sha = main['object']['sha']
    call('POST', f'{API}/git/refs', {'ref': 'refs/heads/labels', 'sha': sha})
    print('已创建分支 labels，起点 main =', sha[:7])
