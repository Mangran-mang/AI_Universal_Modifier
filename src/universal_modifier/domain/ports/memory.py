"""分离会话历史和长期记忆的存储端口。"""

from typing import Protocol

from universal_modifier.domain.models.conversation import ChatMessage
from universal_modifier.domain.models.memory import MemoryItem


class ConversationMemory(Protocol):
    """约定多轮对话历史的读取和保存方式。"""

    async def load(self, session_id: str, limit: int | None = None) -> list[ChatMessage]:
        """按时间顺序读取指定会话，并返回消息列表。"""
        ...

    async def append(self, message: ChatMessage) -> None:
        """追加一条消息，完成后返回空。"""
        ...

    async def clear(self, session_id: str) -> None:
        """清空指定会话的消息，完成后返回空。"""
        ...


class LongTermMemory(Protocol):
    """约定长期记忆的保存、检索和删除方式。"""

    async def save(self, item: MemoryItem) -> None:
        """新增或更新一个记忆条目，完成后返回空。"""
        ...

    async def search(self, namespace: str, query: str, limit: int = 5) -> list[MemoryItem]:
        """检索指定命名空间，并返回相关记忆列表。"""
        ...

    async def delete(self, namespace: str, item_id: str) -> None:
        """删除命名空间内的一条记忆，完成后返回空。"""
        ...
