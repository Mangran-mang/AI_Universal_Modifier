"""成功经验的内存仓库，主要用于测试和临时会话。"""

from universal_modifier.domain.models.experience import ExperienceRecord, MethodScope


class InMemoryExperienceRepository:
    """在内存中保存成功经验，支持通用方法合并检索。"""

    def __init__(self) -> None:
        """创建空经验列表，初始化后返回空。"""
        self._records: list[ExperienceRecord] = []

    def save(self, record: ExperienceRecord) -> None:
        """保存成功经验，完成后返回空。"""
        self._records.append(record)

    def search(
        self,
        game_key: str,
        query: str = "",
        include_general: bool = True,
        limit: int = 10,
    ) -> list[ExperienceRecord]:
        """检索当前游戏和通用经验，返回按时间倒序的列表。"""
        candidates = [
            record
            for record in self._records
            if (record.scope is MethodScope.GENERAL and include_general)
            or record.game_key == game_key
        ]
        normalized = query.strip().casefold()
        if normalized:
            candidates = [
                record
                for record in candidates
                if normalized
                in "\n".join(
                    [
                        record.game_name,
                        record.task,
                        record.why_success,
                        " ".join(record.tags),
                        " ".join(record.steps),
                    ]
                ).casefold()
            ]
        return sorted(candidates, key=lambda item: item.created_at, reverse=True)[:limit]
