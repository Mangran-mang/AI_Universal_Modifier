"""游戏定位和工作区持久化端口。"""

from pathlib import Path
from typing import Protocol

from universal_modifier.domain.models.workspace import GameWorkspace


class GameLocator(Protocol):
    """约定从用户选择位置解析游戏工作区的方式。"""

    async def locate(self, executable_path: Path) -> GameWorkspace:
        """解析游戏可执行文件，并返回对应工作区。"""
        ...


class WorkspaceRepository(Protocol):
    """约定游戏工作区的保存和查询方式。"""

    async def save(self, workspace: GameWorkspace) -> None:
        """保存一个工作区，完成后返回空。"""
        ...

    async def get(self, workspace_id: str) -> GameWorkspace | None:
        """按标识查询工作区，并返回工作区或空值。"""
        ...

    async def list(self) -> list[GameWorkspace]:
        """查询全部工作区，并返回工作区列表。"""
        ...
