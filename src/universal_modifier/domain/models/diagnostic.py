"""游戏目录只读诊断命令的结果模型。"""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from universal_modifier.domain.models.common import utc_now


class DiagnosticCommand(StrEnum):
    """定义允许 AI 执行的安全只读诊断命令。"""

    DIRECTORY_TREE = "directory_tree"
    SEARCH_TEXT = "search_text"


@dataclass(frozen=True, slots=True)
class DiagnosticResult:
    """保存一次只读命令的退出码、文本输出和耗时。"""

    command: DiagnosticCommand
    exit_code: int
    output: str
    duration_ms: int
    executed_at: datetime = utc_now()
