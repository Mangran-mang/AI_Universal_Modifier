"""查找游戏存档目录的抽象端口。"""

from typing import Protocol

from universal_modifier.domain.models.game_profile import SaveCandidate
from universal_modifier.domain.models.workspace import GameWorkspace


class SaveLocator(Protocol):
    """约定按游戏工作区查找存档候选位置的方式。"""

    def find(self, workspace: GameWorkspace) -> tuple[SaveCandidate, ...]:
        """只读查找可能的存档目录，返回候选列表。"""
        ...
