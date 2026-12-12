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
    executable_sha256: str = ""
    modifier_id: str = ""
    trial_key: str = ""
    restart_checks: int = 0
    recent_successes: int = 0
    recent_failures: int = 0

    @property
    def verification_label(self) -> str:
        if self.source == "user_confirmed":
            return (
                f"玩家实测 {self.created_at:%Y-%m-%d}，重启验证 {self.restart_checks}/2，"
                f"近期同类试用成功 {max(1, self.recent_successes)} 次、失败 {self.recent_failures} 次"
            )
        return "项目实测" if self.source == "verified" else "待核实"
