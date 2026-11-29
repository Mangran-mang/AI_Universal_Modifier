"""游戏会话文本存档的读取和保存测试。"""

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from universal_modifier.application.services.session_archive_service import GameSessionArchiveService
from universal_modifier.domain.models.conversation import MessageRole
from universal_modifier.domain.models.session_archive import SavedGameSession, SessionMessage
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.persistence.sessions.session_repository import JsonSessionArchiveRepository


class JsonSessionArchiveTest(unittest.TestCase):
    """验证会话跨实例恢复、更新顺序和工作区还原。"""

    def test_round_trip_and_workspace_restore(self) -> None:
        """检查聊天记录可保存恢复且不保留旧进程号，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = JsonSessionArchiveRepository(root)
            service = GameSessionArchiveService(repository)
            workspace = GameWorkspace(
                name="小丑牌存档",
                executable_path=root / "Balatro.exe",
                directory=root,
                process_id=1234,
            )
            service.save_session(
                workspace,
                (
                    SessionMessage(role=MessageRole.ASSISTANT, content="你好"),
                    SessionMessage(role=MessageRole.USER, content="我要改金币"),
                ),
            )

            reopened = JsonSessionArchiveRepository(root)
            sessions = reopened.load_all()
            self.assertEqual(len(sessions), 1)
            self.assertEqual(sessions[0].name, "小丑牌存档")
            restored = service.workspace_from_saved(sessions[0])
            self.assertIsNone(restored.process_id)
            self.assertEqual(restored.directory, root)

    def test_updates_latest_session_without_duplicate(self) -> None:
        """检查同一游戏更新记录时不会产生重复会话，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            service = GameSessionArchiveService(JsonSessionArchiveRepository(root))
            workspace = GameWorkspace(name="游戏A", executable_path=None, directory=root)
            service.save_session(workspace, ())
            service.save_session(
                workspace,
                (SessionMessage(role=MessageRole.USER, content="第二次保存"),),
            )
            sessions = service.load_sessions()
            self.assertEqual(len(sessions), 1)
            self.assertEqual(sessions[0].messages[0].content, "第二次保存")
            self.assertGreaterEqual(sessions[0].updated_at, sessions[0].created_at)


if __name__ == "__main__":
    unittest.main()
