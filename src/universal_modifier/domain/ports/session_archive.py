"""游戏会话文本存档的抽象端口。"""

from typing import Protocol

from universal_modifier.domain.models.session_archive import SavedGameSession


class SessionArchiveRepository(Protocol):
    """约定游戏会话的读取和保存方式。"""

    def load_all(self) -> list[SavedGameSession]:
        """读取全部有效会话，返回按更新时间倒序的列表。"""
        ...

    def save(self, session: SavedGameSession) -> None:
        """新增或覆盖一个会话，保存后返回空。"""
        ...

    def delete(self, workspace_id: str) -> None:
        """删除指定会话，完成后返回空。"""
        ...
