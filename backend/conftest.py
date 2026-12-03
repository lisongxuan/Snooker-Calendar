"""backend 测试公共配置（pytest）

作用：
1. 把 `backend/` 加入 `sys.path`，并切到该目录作为工作目录——项目代码大量使用
   相对路径 `config.txt` / `ics_calendars/`，这样从仓库根目录执行
   `pytest backend/test_ics_generation.py` 也能正常工作。
2. 注册 `--base-url` 选项与 `is_live` / `base_url` fixture：`test_app.py` 在
   live 模式用例里引用了它们，但仓库此前没有 conftest.py，导致 8 个 errors
   （07b §3.8）。mock 模式下 `is_live=False`，live-only 用例自动 skip。

注意：本文件只服务测试，不改变生产代码行为；测试全部使用 stub/monkeypatch，
不会连接生产数据库或调用 api.snooker.org（见 test_ics_generation.py 的
`_hermetic_db` autouse fixture）。
"""
import os
import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

# config.txt / ics_calendars 都是相对 cwd 的
os.chdir(BACKEND_DIR)


def pytest_addoption(parser):
    parser.addoption(
        "--base-url",
        action="store",
        default=None,
        help="live server base url (e.g. http://localhost:8000); "
             "omit to run in mock mode",
    )


@pytest.fixture(scope="session")
def base_url(request):
    """live 模式的服务器地址；mock 模式返回 None。"""
    url = (
        request.config.getoption("--base-url", default=None)
        or os.environ.get("TEST_BASE_URL")
        or ""
    )
    return url.rstrip("/") or None


@pytest.fixture(scope="session")
def is_live(base_url):
    """是否处于 live（真实服务器）模式。"""
    return bool(base_url)
