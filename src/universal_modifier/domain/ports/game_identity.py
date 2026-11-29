"""可移植游戏身份探测端口。"""

from typing import Protocol

from universal_modifier.domain.models.game_identity import GameIdentity
from universal_modifier.domain.models.workspace import GameWorkspace


class GameIdentityProvider(Protocol):
    """约定从游戏工作区生成可分享身份的方式。"""

    def inspect(self, workspace: GameWorkspace) -> GameIdentity:
        """读取游戏主程序并返回可移植游戏身份。"""
        ...
