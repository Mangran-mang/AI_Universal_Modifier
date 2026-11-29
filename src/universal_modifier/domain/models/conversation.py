"""不依赖任何聊天框架的对话模型。"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any

from universal_modifier.domain.models.common import new_id, utc_now


class MessageRole(StrEnum):
    """定义对话中允许出现的消息角色。"""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass(frozen=True, slots=True)
class ChatMessage:
    """保存一条对话消息及其所属的会话。"""

    session_id: str
    role: MessageRole
    content: str
    id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)
