"""一次对话内的持久写入确认。只有宿主能提供确认函数，工具参数不包含授权。"""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path

from universal_modifier.domain.models.tool_outcome import ToolError, ToolStatus


@dataclass(frozen=True, slots=True)
class WritePreview:
    game: str
    action: str
    path: Path
    detail: str


_confirmation: ContextVar[Callable[[WritePreview], bool] | None] = ContextVar(
    "write_confirmation", default=None
)


@contextmanager
def write_confirmation(handler: Callable[[WritePreview], bool]) -> Iterator[None]:
    """异步工具继承本轮上下文，退出时撤销，缺少回调时拒绝写入。"""
    token = _confirmation.set(handler)
    try:
        yield
    finally:
        _confirmation.reset(token)


def require_confirmation(preview: WritePreview) -> None:
    handler = _confirmation.get()
    if handler is None or handler(preview) is not True:
        raise ToolError(
            ToolStatus.NEED_OBSERVATION,
            "没有获得玩家对此次持久改动的确认，未写入",
            "停止本轮修改，不要自动重试或换一种方法写入",
        )
