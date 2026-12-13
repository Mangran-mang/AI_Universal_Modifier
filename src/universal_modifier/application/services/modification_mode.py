"""将玩家选择的修改模式传给本轮同步和异步工具，模型不能通过参数覆盖。"""

from contextlib import contextmanager
from contextvars import ContextVar


_mode = ContextVar("modification_mode", default="")


@contextmanager
def modification_mode(intent: str):
    token = _mode.set(intent)
    try:
        yield
    finally:
        _mode.reset(token)


def persistent_required() -> bool:
    return _mode.get() == "persistent"
