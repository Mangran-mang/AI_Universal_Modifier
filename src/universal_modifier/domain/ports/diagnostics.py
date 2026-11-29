"""只读诊断命令的抽象端口。"""

from pathlib import Path
from typing import Protocol

from universal_modifier.domain.models.diagnostic import DiagnosticCommand, DiagnosticResult


class DiagnosticRunner(Protocol):
    """约定在游戏目录内执行固定只读命令的方式。"""

    def run(
        self,
        command: DiagnosticCommand,
        game_directory: Path,
        query: str = "",
    ) -> DiagnosticResult:
        """执行只读诊断命令，并返回退出码和受限长度的输出。"""
        ...
