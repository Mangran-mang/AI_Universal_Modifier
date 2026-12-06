"""跨会话生效的用户长期偏好模型。"""

from dataclasses import dataclass, field
from datetime import datetime

from universal_modifier.domain.models.common import new_id, utc_now

# 单条偏好只允许一句话，避免把整段对话塞进系统提示。
MAX_PREFERENCE_CHARS = 200
# 偏好数量设硬上限，防止文件无限增长后每轮都要全量注入。
MAX_PREFERENCES = 20


@dataclass(frozen=True, slots=True)
class UserPreference:
    """保存一条用户长期偏好，例如使用习惯、禁忌或固定要求。"""

    text: str
    id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utc_now)

    def normalized_text(self) -> str:
        """返回去掉首尾空白并截断后的偏好文本。"""
        return self.text.strip()[:MAX_PREFERENCE_CHARS]
