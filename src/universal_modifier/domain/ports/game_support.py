"""游戏可行性的抽象端口。"""

from pathlib import Path
from typing import Protocol

from universal_modifier.domain.models.game_support import GameSupportReport


class GameSupportInspector(Protocol):
    """约定按安装目录判断支持范围的方式。"""

    def inspect(self, directory: Path) -> GameSupportReport:
        """扫描安装目录并返回可行性结论。"""
        ...
