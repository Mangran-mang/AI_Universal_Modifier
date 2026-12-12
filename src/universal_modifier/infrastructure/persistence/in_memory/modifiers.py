"""修改器定义的内存仓库实现。"""

from dataclasses import replace

from universal_modifier.domain.models.modifier import ModifierDefinition, PersistenceStatus


class InMemoryModifierRepository:
    """在当前应用运行期间保存工具生成的修改器。"""

    def __init__(self) -> None:
        """创建空修改器字典，初始化后返回空。"""
        self._modifiers: dict[str, ModifierDefinition] = {}

    def save(self, modifier: ModifierDefinition) -> None:
        """保存或更新修改器定义，完成后返回空。"""
        self._modifiers[modifier.id] = modifier

    def get(self, modifier_id: str) -> ModifierDefinition | None:
        """按标识读取修改器，并返回修改器或空值。"""
        return self._modifiers.get(modifier_id)

    def list_for_workspace(self, workspace_id: str) -> list[ModifierDefinition]:
        """读取当前游戏的修改器，并返回修改器列表。"""
        return [
            modifier
            for modifier in self._modifiers.values()
            if modifier.workspace_id == workspace_id
        ]

    def delete(self, workspace_id: str, modifier_id: str) -> bool:
        item = self.get(modifier_id)
        if item is None or item.workspace_id != workspace_id:
            return False
        del self._modifiers[modifier_id]
        return True

    def reset_for_new_run(self, workspace_id: str) -> int:
        """清理新对局不再安全使用的运行地址，返回删除的临时修改器数。"""
        removed = 0
        updated: dict[str, ModifierDefinition] = {}
        for modifier_id, modifier in self._modifiers.items():
            if modifier.workspace_id != workspace_id:
                updated[modifier_id] = modifier
                continue
            if modifier.persistence_status is PersistenceStatus.TEMPORARY:
                removed += 1
                continue
            bindings = tuple(
                replace(binding, addresses=()) for binding in modifier.bindings
            )
            updated[modifier_id] = replace(
                modifier,
                process_id=None,
                process_created_at=None,
                bindings=bindings,
            )
        self._modifiers = updated
        return removed

    def delete_for_workspace(self, workspace_id: str) -> int:
        """删除指定游戏的全部修改器，返回删除数量。"""
        ids = [
            modifier_id
            for modifier_id, modifier in self._modifiers.items()
            if modifier.workspace_id == workspace_id
        ]
        for modifier_id in ids:
            self._modifiers.pop(modifier_id, None)
        return len(ids)
