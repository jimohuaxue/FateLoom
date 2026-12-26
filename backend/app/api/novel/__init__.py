"""小说引擎 API 包。

路由按职责拆分；导入本包会注册所有 @novel_bp.route。

兼容说明：旧版 `app.api.novel` 是单文件模块，测试和部分调用方会 monkeypatch
`app.api.novel.threading` / `app.api.novel.LLMClient`。这里重新导出这些对象，
分片模块通过 `_compat_*` helper 动态读取，保持旧行为。
"""

import threading as threading

from ...utils.llm_client import LLMClient as LLMClient


def _compat_threading():
    return threading


def _compat_llm_client_class():
    return LLMClient


from . import projects  # noqa: E402,F401
from . import checkpoints  # noqa: E402,F401
from . import state  # noqa: E402,F401
from . import generation  # noqa: E402,F401
from . import chapters  # noqa: E402,F401
from . import style_controller  # noqa: E402,F401
from . import continuity  # noqa: E402,F401
from . import usage  # noqa: E402,F401
from . import assistance  # noqa: E402,F401
