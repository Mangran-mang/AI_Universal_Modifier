"""供左侧游戏工作区面板使用的游戏选择用例。"""

from pathlib import Path

from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.ports.workspace import GameLocator, WorkspaceRepository


class WorkspaceService:
    """协调游戏定位和工作区持久化。"""

    def __init__(self, locator: GameLocator, workspaces: WorkspaceRepository) -> None:
        """注入游戏定位器和存储端口，初始化后返回空。"""
        self._locator = locator
        self._workspaces = workspaces

    async def select_game(self, executable_path: str | Path) -> GameWorkspace:
        """定位用户选择的游戏，保存并返回游戏工作区。"""
        workspace = await self._locator.locate(Path(executable_path))
        await self._workspaces.save(workspace)
        return workspace

    async def get_workspace(self, workspace_id: str) -> GameWorkspace | None:
        """按标识读取工作区，并返回工作区或空值。"""
        return await self._workspaces.get(workspace_id)

    async def list_workspaces(self) -> list[GameWorkspace]:
        """读取全部工作区，并返回工作区列表。"""
        return await self._workspaces.list()
