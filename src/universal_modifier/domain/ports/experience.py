"""成功修改经验的保存和检索端口。"""

from typing import Protocol

from universal_modifier.domain.models.experience import ExperienceRecord


class ExperienceRepository(Protocol):
    """约定游戏修改经验的持久化和检索方式。"""

    def save(self, record: ExperienceRecord) -> None:
        """保存一条成功经验，完成后返回空。"""
        ...

    def search(
        self,
        game_key: str,
        query: str = "",
        include_general: bool = True,
        limit: int = 10,
    ) -> list[ExperienceRecord]:
        """检索当前游戏和通用方法，返回相关经验列表。"""
        ...
