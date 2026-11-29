"""可移植游戏身份探测端口。"""

from typing import Protocol

from 万能修改器.领域.模型.game_identity import GameIdentity
from 万能修改器.领域.模型.workspace import GameWorkspace


class GameIdentityProvider(Protocol):
    """约定从游戏工作区生成可分享身份的方式。"""

    def inspect(self, workspace: GameWorkspace) -> GameIdentity:
        """读取游戏主程序并返回可移植游戏身份。"""
        ...
