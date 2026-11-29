"""成功修改经验和通用方法的学习记录模型。"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum

from universal_modifier.domain.models.common import new_id, utc_now


class MethodScope(StrEnum):
    """区分跨游戏通用方法和当前游戏特例方法。"""

    GENERAL = "general"
    GAME = "game"


class MethodKind(StrEnum):
    """定义成功修改使用的主要技术路线。"""

    MEMORY_SCAN = "memory_scan"
    FILE_CONFIG = "file_config"
    CONSOLE = "console"
    DIAGNOSTIC = "diagnostic"
    EXTERNAL_TOOL = "external_tool"
    MIXED = "mixed"


@dataclass(frozen=True, slots=True)
class ExperienceRecord:
    """保存一次成功操作、执行步骤和成功原因。"""

    game_key: str
    game_name: str
    task: str
    method_kind: MethodKind
    scope: MethodScope
    steps: tuple[str, ...]
    why_success: str
    tags: tuple[str, ...] = ()
    evidence: str = ""
    source: str = "agent"
    id: str = field(default_factory=new_id)
    created_at: datetime = field(default_factory=utc_now)
