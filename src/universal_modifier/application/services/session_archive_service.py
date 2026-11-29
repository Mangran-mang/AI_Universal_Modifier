"""游戏会话存档的应用服务和模型转换。"""

from collections.abc import Sequence
from datetime import UTC, datetime

from universal_modifier.domain.models.session_archive import SavedGameSession, SessionMessage
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.ports.session_archive import SessionArchiveRepository


class GameSessionArchiveService:
    """保存和恢复游戏工作区及用户可见聊天记录。"""

    def __init__(self, repository: SessionArchiveRepository) -> None:
        """注入会话存档仓库，初始化后返回空。"""
        self._repository = repository

    def load_sessions(self) -> list[SavedGameSession]:
        """读取全部历史会话，返回按更新时间倒序的列表。"""
        return self._repository.load_all()

    def save_session(
        self,
        workspace: GameWorkspace,
        messages: Sequence[SessionMessage],
    ) -> None:
        """保存游戏会话和最新聊天记录，保存后返回空。"""
        now = datetime.now(UTC)
        existing = {
            item.workspace_id: item for item in self._repository.load_all()
        }.get(workspace.id)
        session = SavedGameSession(
            workspace_id=workspace.id,
            name=workspace.name,
            executable_path=workspace.executable_path,
            directory=workspace.directory,
            messages=tuple(messages),
            created_at=existing.created_at if existing is not None else workspace.created_at,
            updated_at=now,
        )
        self._repository.save(session)

    def delete_session(self, workspace_id: str) -> None:
        """删除一个游戏会话存档，完成后返回空。"""
        self._repository.delete(workspace_id)

    def workspace_from_saved(self, session: SavedGameSession) -> GameWorkspace:
        """把存档会话还原为工作区，返回不含旧进程号的工作区。"""
        return GameWorkspace(
            name=session.name,
            executable_path=session.executable_path,
            directory=session.directory,
            process_id=None,
            id=session.workspace_id,
            created_at=session.created_at,
        )
