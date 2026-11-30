"""使用单个 JSON 文件保存游戏会话和聊天文字。"""

import json
import os
import threading
from datetime import datetime
from pathlib import Path

from universal_modifier.domain.models.conversation import MessageRole
from universal_modifier.domain.models.session_archive import (
    MAX_ARCHIVE_MESSAGES,
    MAX_CONTEXT_MESSAGE_CHARS,
    MAX_CONTEXT_MESSAGES,
    SavedGameSession,
    SessionMessage,
)

_FILE_LOCK = threading.Lock()
SCHEMA_VERSION = 1
MAX_SESSIONS = 100


class JsonSessionArchiveRepository:
    """把会话和聊天记录写入本地 JSON 文件。"""

    def __init__(self, data_directory: Path) -> None:
        """设置存档文件路径并创建目录，初始化后返回空。"""
        self._path = data_directory / "会话记录.json"
        self._path.parent.mkdir(parents=True, exist_ok=True)

    def load_all(self) -> list[SavedGameSession]:
        """读取全部有效会话，返回按更新时间倒序的列表。"""
        with _FILE_LOCK:
            data = self._load_document()
        sessions: list[SavedGameSession] = []
        for item in data.get("sessions", []):
            try:
                sessions.append(self._message_to_session(item))
            except (KeyError, TypeError, ValueError):
                continue
        sessions.sort(key=lambda item: item.updated_at, reverse=True)
        return sessions[:MAX_SESSIONS]

    def save(self, session: SavedGameSession) -> None:
        """新增或覆盖一个会话，保存后返回空。"""
        with _FILE_LOCK:
            data = self._load_document()
            existing = [
                item
                for item in data.get("sessions", [])
                if item.get("workspace_id") != session.workspace_id
            ]
            existing.append(self._session_to_dict(session))
            existing.sort(key=lambda item: str(item.get("updated_at", "")), reverse=True)
            data = {
                "version": SCHEMA_VERSION,
                "sessions": existing[:MAX_SESSIONS],
            }
            self._atomic_write(data)

    def delete(self, workspace_id: str) -> None:
        """删除指定会话，完成后返回空。"""
        with _FILE_LOCK:
            data = self._load_document()
            data["sessions"] = [
                item
                for item in data.get("sessions", [])
                if item.get("workspace_id") != workspace_id
            ]
            self._atomic_write(data)

    def _load_document(self) -> dict:
        """读取存档文档，文件不存在或损坏时返回空结构。"""
        if not self._path.exists():
            return {"version": SCHEMA_VERSION, "sessions": []}
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or int(data.get("version", 0)) != SCHEMA_VERSION:
                return {"version": SCHEMA_VERSION, "sessions": []}
            if not isinstance(data.get("sessions"), list):
                return {"version": SCHEMA_VERSION, "sessions": []}
            return data
        except (OSError, ValueError, TypeError):
            return {"version": SCHEMA_VERSION, "sessions": []}

    def _session_to_dict(self, session: SavedGameSession) -> dict:
        """把会话模型转换为可写入 JSON 的字典，返回字典。"""
        data = {
            "workspace_id": session.workspace_id,
            "name": session.name,
            "executable_path": (
                str(session.executable_path) if session.executable_path else None
            ),
            "directory": str(session.directory),
            "messages": [
                {"role": message.role.value, "content": message.content}
                for message in session.messages[-MAX_ARCHIVE_MESSAGES:]
            ],
            "created_at": session.created_at.isoformat(),
            "updated_at": session.updated_at.isoformat(),
        }
        if session.context_messages is not None:
            data["context_messages"] = [
                {"role": message.role.value, "content": message.content[:MAX_CONTEXT_MESSAGE_CHARS]}
                for message in session.context_messages[-MAX_CONTEXT_MESSAGES:]
            ]
        return data

    def _message_to_session(self, data: dict) -> SavedGameSession:
        """把 JSON 字典转换为会话模型，返回会话对象。"""
        messages = self._read_messages(data.get("messages", []), MAX_ARCHIVE_MESSAGES)
        raw_context = data.get("context_messages")
        context = (
            self._read_messages(raw_context, MAX_CONTEXT_MESSAGES, MAX_CONTEXT_MESSAGE_CHARS)
            if raw_context is not None
            else None
        )
        executable = data.get("executable_path")
        return SavedGameSession(
            workspace_id=str(data["workspace_id"]),
            name=str(data["name"])[:80],
            executable_path=Path(executable) if executable else None,
            directory=Path(str(data["directory"])),
            messages=messages,
            created_at=datetime.fromisoformat(str(data["created_at"])),
            updated_at=datetime.fromisoformat(str(data["updated_at"])),
            context_messages=context,
        )

    @staticmethod
    def _read_messages(
        raw_messages: object, limit: int, character_limit: int | None = None
    ) -> tuple[SessionMessage, ...]:
        if not isinstance(raw_messages, list):
            raise ValueError("聊天记录格式错误")
        messages: list[SessionMessage] = []
        for item in raw_messages[-limit:]:
            role = MessageRole(str(item["role"]))
            if role not in (MessageRole.USER, MessageRole.ASSISTANT):
                continue
            messages.append(
                SessionMessage(role=role, content=str(item["content"])[:character_limit])
            )
        return tuple(messages)

    def _atomic_write(self, data: dict) -> None:
        """原子写入存档文档，写入完成后返回空。"""
        temporary_path = self._path.with_name(self._path.name + ".tmp")
        temporary_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        os.replace(temporary_path, self._path)
