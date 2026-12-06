"""多轮对话历史的存储端口。

长期记忆不在这里抽象：成功经验、失败记录和用户偏好各自有专用的领域模型
和仓储，按命名空间强行统一会丢掉字段语义。
"""

from typing import Protocol

from universal_modifier.domain.models.conversation import ChatMessage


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
