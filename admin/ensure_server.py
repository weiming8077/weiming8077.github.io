"""启动前检查：保证 8765 上运行的一定是最新代码。

退出码：
  0  已有实例，且运行的是最新代码
  1  需要启动（没有实例，或旧实例已被停止）
  2  端口被其他程序占用

任何内部异常都退化为 1（照常启动），绝不让启动脚本失败。
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT = 8765
URL = f"http://127.0.0.1:{PORT}"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _run(args: list[str]) -> str:
    try:
        result = subprocess.run(args, capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return ""
    # 控制台输出可能是 GBK，也可能被重定向成其他编码：一律按字节宽松解码。
    # stdout 在某些重定向环境下会是 None，必须当成“没有输出”。
    if result.stdout is None:
        return ""
    return result.stdout.decode("utf-8", "ignore")


def listening_pids() -> list[int]:
    output = _run(["netstat", "-ano"])
    pids: list[int] = []
    for line in output.splitlines():
        if f"127.0.0.1:{PORT}" not in line or "LISTENING" not in line.upper():
            continue
        parts = line.split()
        if parts and parts[-1].isdigit():
            pid = int(parts[-1])
            if pid and pid not in pids:
                pids.append(pid)
    return pids


def stop(pids: list[int]) -> None:
    for pid in pids:
        _run(["taskkill", "/PID", str(pid), "/F"])


def fetch(path: str) -> dict | None:
    try:
        with urllib.request.urlopen(f"{URL}{path}", timeout=3) as response:
            return json.loads(response.read().decode("utf-8", "ignore"))
    except (urllib.error.URLError, OSError, ValueError, json.JSONDecodeError):
        return None


def login_page_is_ours() -> bool:
    try:
        with urllib.request.urlopen(f"{URL}/login", timeout=3) as response:
            return "BOYAN" in response.read().decode("utf-8", "ignore")
    except (urllib.error.URLError, OSError):
        return False


def main() -> int:
    pids = listening_pids()
    if not pids:
        print("port-free")
        return 1

    health = fetch("/health/code")
    if health is None:
        # 旧版本没有该接口；若登录页是本平台的，则认定为旧实例。
        if not login_page_is_ours():
            print("port-occupied-by-other-program")
            return 2
        health = {"app": "boyan-admin", "code_fingerprint": "unknown-old-build"}

    if health.get("app") != "boyan-admin":
        print("port-occupied-by-other-program")
        return 2

    from admin import gen  # noqa: E402

    if health.get("code_fingerprint") == gen.code_fingerprint():
        print("up-to-date")
        return 0

    print("stale-instance-detected: stopping old instance, then starting the latest build")
    stop(pids)
    for _ in range(20):
        if not listening_pids():
            break
        time.sleep(0.3)
    if listening_pids():
        print("port-still-occupied: the old instance did not exit")
        return 2
    return 1


def verify_started(timeout: float = 30.0) -> int:
    """启动后核对：确认 8765 上跑的确实是当前代码。0 通过，3 不一致。"""
    from admin import gen

    expected = gen.code_fingerprint()
    deadline = time.time() + timeout
    while time.time() < deadline:
        health = fetch("/health/code")
        if health and health.get("app") == "boyan-admin":
            return 0 if health.get("code_fingerprint") == expected else 3
        time.sleep(0.5)
    return 3


if __name__ == "__main__":
    if "--verify" in sys.argv[1:]:
        sys.exit(verify_started())
    try:
        sys.exit(main())
    except Exception as error:  # noqa: BLE001 - 任何异常都不应阻止用户启动服务
        print(f"precheck-skipped: {type(error).__name__}: {error}")
        sys.exit(1)
