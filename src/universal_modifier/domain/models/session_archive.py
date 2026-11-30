"""可持久化的游戏会话和可见聊天记录模型。"""

from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from universal_modifier.domain.models.common import utc_now
from universal_modifier.domain.models.conversation import MessageRole

MAX_CONTEXT_MESSAGES = 16
MAX_CONTEXT_MESSAGE_CHARS = 4000
MAX_ARCHIVE_MESSAGES = 200


@dataclass(frozen=True, slots=True)
class SessionMessage:
    """保存一条用于恢复界面的用户或 AI 文本消息。"""

    role: MessageRole
    content: str


@dataclass(frozen=True, slots=True)
class SavedGameSession:
    """保存一个游戏会话的名称、目录和可见聊天记录。"""

    workspace_id: str
    name: str
    executable_path: Path | None
    directory: Path
    messages: tuple[SessionMessage, ...] = ()
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)
    context_messages: tuple[SessionMessage, ...] | None = None
