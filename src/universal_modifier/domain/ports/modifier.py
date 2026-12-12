"""修改器定义存储和实际修改引擎端口。"""

from dataclasses import dataclass
from typing import Mapping, Protocol

from universal_modifier.domain.models.audit import WriteChannel
from universal_modifier.domain.models.modifier import ModifierDefinition, ModifierScalar
from universal_modifier.domain.models.workspace import GameWorkspace


@dataclass(frozen=True, slots=True)
class ModificationResult:
    """保存一次游戏修改是否成功及其说明。"""

    success: bool
    message: str
    effect_check_id: str | None = None


class ModifierRepository(Protocol):
    """约定生成修改器的同步保存和查询方式。"""

    def save(self, modifier: ModifierDefinition) -> None:
        """保存一个修改器定义，完成后返回空。"""
        ...

    def get(self, modifier_id: str) -> ModifierDefinition | None:
        """按标识查询修改器，并返回修改器或空值。"""
        ...

    def list_for_workspace(self, workspace_id: str) -> list[ModifierDefinition]:
        """查询工作区下的修改器，并返回修改器列表。"""
        ...

    def delete(self, workspace_id: str, modifier_id: str) -> bool:
        """只删除当前工作区的一项定义，返回是否存在。"""
        ...

    def reset_for_new_run(self, workspace_id: str) -> int:
        """删除临时修改器并清空持久修改器运行地址，返回删除数量。"""
        ...


@dataclass(frozen=True, slots=True)
class ModifierValidationResult:
    """保存一次持久化验证结果及更新后的修改器。"""

    success: bool
    message: str
    modifier: ModifierDefinition


class ModificationEngine(Protocol):
    """约定不同游戏修改技术需要实现的统一入口。"""

    async def apply(
        self,
        workspace: GameWorkspace,
        modifier: ModifierDefinition,
        values: Mapping[str, ModifierScalar],
        channel: WriteChannel = WriteChannel.LOCAL_UI,
        record_audit: bool = True,
    ) -> ModificationResult:
        """应用已经校验的修改值，并返回修改结果。"""
        ...
