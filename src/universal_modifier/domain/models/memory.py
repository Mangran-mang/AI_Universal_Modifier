"""与具体存储后端无关的长期记忆模型。"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from universal_modifier.domain.models.common import new_id, utc_now


@dataclass(frozen=True, slots=True)
class MemoryItem:
    """保存一个按命名空间隔离的长期记忆条目。"""

    namespace: str
    content: str
    id: str = field(default_factory=new_id)
    metadata: dict[str, Any] = field(default_factory=dict)
    created_at: datetime = field(default_factory=utc_now)
