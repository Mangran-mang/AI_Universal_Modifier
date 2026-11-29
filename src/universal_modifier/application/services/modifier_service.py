"""供右侧修改器面板使用的修改用例。"""

from typing import Mapping

from universal_modifier.domain.models.modifier import ModifierDefinition, ModifierScalar
from universal_modifier.domain.ports.modifier import ModificationEngine, ModificationResult, ModifierRepository
from universal_modifier.domain.ports.workspace import WorkspaceRepository


class ModifierService:
    """校验界面输入并调用对应的游戏修改引擎。"""

    def __init__(
        self,
        modifiers: ModifierRepository,
        workspaces: WorkspaceRepository,
        engine: ModificationEngine,
    ) -> None:
        """注入修改器、工作区存储和修改引擎，初始化后返回空。"""
        self._modifiers = modifiers
        self._workspaces = workspaces
        self._engine = engine

    async def apply(
        self,
        modifier_id: str,
        values: Mapping[str, ModifierScalar],
    ) -> ModificationResult:
        """校验并应用一组修改值，返回实际修改结果。"""
        modifier = self._modifiers.get(modifier_id)
        if modifier is None:
            raise LookupError(f"找不到修改器：{modifier_id}")
        workspace = await self._workspaces.get(modifier.workspace_id)
        if workspace is None:
            raise LookupError(f"找不到工作区：{modifier.workspace_id}")

        modifier.validate_partial_values(values)
        return await self._engine.apply(workspace, modifier, values)

    async def list_for_workspace(self, workspace_id: str) -> list[ModifierDefinition]:
        """读取工作区内的修改器，并返回修改器列表。"""
        return self._modifiers.list_for_workspace(workspace_id)
