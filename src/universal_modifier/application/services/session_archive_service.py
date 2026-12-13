"""游戏会话存档的应用服务和模型转换。"""

from collections.abc import Sequence
from datetime import UTC, datetime

from universal_modifier.domain.models.conversation import MessageRole
from universal_modifier.domain.models.session_archive import (
    MAX_CONTEXT_MESSAGES,
    SavedGameSession,
    SessionMessage,
)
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
        context_messages: Sequence[SessionMessage] | None = None,
    ) -> None:
        """保存游戏会话和最新聊天记录，保存后返回空。"""
        now = datetime.now(UTC)
        context = tuple(context_messages) if context_messages is not None else None
        if context_messages is None:
            existing = next(
                (item for item in self._repository.load_all() if item.workspace_id == workspace.id), None
            )
            if existing is not None:
                context = existing.context_messages
        session = SavedGameSession(
            workspace_id=workspace.id,
            name=workspace.name,
            executable_path=workspace.executable_path,
            directory=workspace.directory,
            messages=tuple(messages),
            created_at=workspace.created_at,
            updated_at=now,
            context_messages=context,
        )
        self._repository.save(session)

    def delete_session(self, workspace_id: str) -> None:
        """删除一个游戏会话存档，完成后返回空。"""
        self._repository.delete(workspace_id)

    def context_from_saved(self, session: SavedGameSession) -> tuple[SessionMessage, ...]:
        """读取已保存的 AI 记忆，或从旧版聊天记录恢复最近的问答。"""
        if session.context_messages is not None:
            return session.context_messages
        context: list[SessionMessage] = []
        pending: SessionMessage | None = None
        for message in session.messages:
            if message.role is MessageRole.USER:
                pending = message
            elif message.role is MessageRole.ASSISTANT:
                if message.content.startswith("已记录：你开始了新的一局。"):
                    context.clear()
                    pending = None
                elif pending is not None:
                    context.extend((pending, message))
                    pending = None
        return tuple(context[-MAX_CONTEXT_MESSAGES:])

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
