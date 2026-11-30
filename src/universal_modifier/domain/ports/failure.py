"""失败记忆存储的抽象端口。"""

from typing import Protocol

from universal_modifier.domain.models.failure_memory import FailureRecord


class FailureMemoryRepository(Protocol):
    """约定失败记录的保存和检索方式。"""

    def save(self, record: FailureRecord) -> None:
        """追加一条失败记录，保存后返回空。"""
        ...

    def search(
        self,
        game_key: str,
        engine: str = "",
        limit: int = 5,
    ) -> list[FailureRecord]:
        """检索同款游戏和同引擎的失败记录，返回列表。"""
        ...
