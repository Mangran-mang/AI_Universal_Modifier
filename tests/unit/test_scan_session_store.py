"""扫描会话持久化的单元测试。"""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from universal_modifier.domain.models.memory_scan import (
    MemoryValueType,
    ScanCandidate,
    ScanSession,
)
from universal_modifier.infrastructure.persistence.sessions.scan_sessions import (
    MAX_PERSISTED_CANDIDATES,
    JsonScanSessionRepository,
)


def make_session(**overrides) -> ScanSession:
    """构造一条默认扫描会话，返回会话对象。"""
    data = {
        "workspace_id": "ws-1",
        "process_id": 4321,
        "value_type": MemoryValueType.INT32,
        "target_value": 75,
        "candidates": (
            ScanCandidate(address=0x1000, value=75),
            ScanCandidate(address=0x2000, value=75),
        ),
        "process_created_at": 1000.5,
        "id": "session0001",
    }
    data.update(overrides)
    return ScanSession(**data)


class JsonScanSessionRepositoryTest(unittest.TestCase):
    """验证落盘、读取、清理和上限。"""

    def setUp(self) -> None:
        """创建临时目录和仓库，初始化后返回空。"""
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.root = Path(self._temporary.name)
        self.repository = JsonScanSessionRepository(self.root)

    def test_roundtrip_keeps_candidates(self) -> None:
        """检查保存后能原样读回候选地址和值，并返回空。"""
        self.repository.save(make_session())
        restored = self.repository.get("session0001")
        self.assertIsNotNone(restored)
        self.assertEqual(restored.value_type, MemoryValueType.INT32)
        self.assertEqual(restored.target_value, 75)
        self.assertEqual(restored.process_id, 4321)
        self.assertAlmostEqual(restored.process_created_at or 0, 1000.5)
        self.assertEqual(
            [(item.address, item.value) for item in restored.candidates],
            [(0x1000, 75), (0x2000, 75)],
        )

    def test_missing_session_returns_none(self) -> None:
        """检查不存在的会话返回空值，并返回空。"""
        self.assertIsNone(self.repository.get("nope"))

    def test_too_many_candidates_are_not_persisted(self) -> None:
        """检查候选超上限时不落盘，并返回空。"""
        big = tuple(
            ScanCandidate(address=index, value=1)
            for index in range(MAX_PERSISTED_CANDIDATES + 1)
        )
        self.repository.save(make_session(candidates=big))
        self.assertIsNone(self.repository.get("session0001"))

    def test_latest_for_workspace_returns_newest(self) -> None:
        """检查按时间返回最新的会话，并返回空。"""
        older = make_session(
            id="session0001",
            created_at=datetime.now(timezone.utc) - timedelta(minutes=5),
        )
        newer = make_session(id="session0002")
        self.repository.save(older)
        self.repository.save(newer)
        latest = self.repository.latest_for_workspace("ws-1")
        self.assertIsNotNone(latest)
        self.assertEqual(latest.id, "session0002")

    def test_clear_for_workspace_removes_files(self) -> None:
        """检查按工作区清理只删除自己的会话，并返回空。"""
        self.repository.save(make_session())
        self.repository.save(make_session(id="session0002", workspace_id="ws-2"))
        removed = self.repository.clear_for_workspace("ws-1")
        self.assertEqual(removed, 1)
        self.assertIsNone(self.repository.get("session0001"))
        self.assertIsNotNone(self.repository.get("session0002"))

    def test_expired_file_is_ignored(self) -> None:
        """检查过期文件不会被读回，并返回空。"""
        self.repository.save(make_session())
        path = self.root / "session0001.json"
        old = (datetime.now() - timedelta(days=3)).timestamp()
        os.utime(path, (old, old))
        self.assertIsNone(self.repository.get("session0001"))

    def test_corrupt_file_is_ignored(self) -> None:
        """检查损坏文件不会被读回，并返回空。"""
        (self.root / "session0001.json").write_text("{坏内容", encoding="utf-8")
        self.assertIsNone(self.repository.get("session0001"))

    def test_rejects_unsafe_session_id(self) -> None:
        """检查带路径分隔符的会话标识被拒绝，并返回空。"""
        self.repository.save(make_session(id="../evil"))
        self.assertIsNone(self.repository.get("../evil"))
        self.assertFalse((self.root.parent / "evil.json").exists())

    def test_unknown_value_type_is_ignored(self) -> None:
        """检查数值类型非法的文件被忽略，并返回空。"""
        payload = {
            "id": "session0001",
            "workspace_id": "ws-1",
            "process_id": 1,
            "value_type": "uint128",
            "target_value": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "candidates": [],
        }
        (self.root / "session0001.json").write_text(
            json.dumps(payload),
            encoding="utf-8",
        )
        self.assertIsNone(self.repository.get("session0001"))


if __name__ == "__main__":
    unittest.main()
