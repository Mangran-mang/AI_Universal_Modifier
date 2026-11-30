"""写入清单读取与展示的单元测试。"""

import tempfile
import unittest
from pathlib import Path

from universal_modifier.domain.models.audit import WriteAuditEvent, WriteChannel
from universal_modifier.infrastructure.persistence.audit.jsonl_write_audit import (
    JsonlWriteAuditLog,
)
from universal_modifier.ui.desktop.dialogs.write_manifest_dialog import _render


def make_event(**overrides) -> WriteAuditEvent:
    """构造一条默认文件写入事件，返回事件对象。"""
    data = {
        "workspace_id": "ws-1",
        "modifier_id": "",
        "channel": WriteChannel.AI_TOOL,
        "requested_fields": ("gold",),
        "requested_values": "gold=99",
        "address_count": 0,
        "success": True,
        "detail": "已写入并复核",
        "duration_ms": 12,
        "workspace_name": "测试游戏",
        "target_path": "C:/Games/save.json",
        "backup_path": "D:/data/备份/save.json",
    }
    data.update(overrides)
    return WriteAuditEvent(**data)


class WriteManifestTest(unittest.TestCase):
    """验证清单能读出文件路径、备份和游戏名。"""

    def setUp(self) -> None:
        """创建临时目录和审计日志，初始化后返回空。"""
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.root = Path(self._temporary.name)
        self.log = JsonlWriteAuditLog(self.root / "写入审计.jsonl")

    def test_reads_file_write_entries(self) -> None:
        """检查能读出文件路径、备份和游戏名，并返回空。"""
        self.log.record(make_event())
        entries = self.log.read_recent()
        self.assertEqual(len(entries), 1)
        entry = entries[0]
        self.assertTrue(entry.is_file_write)
        self.assertEqual(entry.game_name, "测试游戏")
        self.assertEqual(entry.target_path, "C:/Games/save.json")
        self.assertEqual(entry.backup_path, "D:/data/备份/save.json")
        self.assertTrue(entry.success)

    def test_memory_write_has_no_path(self) -> None:
        """检查内存写入不算文件写入，并返回空。"""
        self.log.record(make_event(target_path="", backup_path=""))
        entries = self.log.read_recent()
        self.assertFalse(entries[0].is_file_write)

    def test_newest_entry_comes_first(self) -> None:
        """检查清单按时间倒序返回，并返回空。"""
        self.log.record(make_event(target_path="C:/Games/a.json"))
        self.log.record(make_event(target_path="C:/Games/b.json"))
        entries = self.log.read_recent()
        self.assertEqual(entries[0].target_path, "C:/Games/b.json")

    def test_render_lists_paths_and_backups(self) -> None:
        """检查展示文本包含文件路径和备份位置，并返回空。"""
        self.log.record(make_event())
        text = _render(self.log.read_recent(), "D:/项目/data")
        self.assertIn("C:/Games/save.json", text)
        self.assertIn("D:/data/备份/save.json", text)
        self.assertIn("测试游戏", text)
        self.assertIn("D:/项目/data", text)

    def test_render_without_file_writes(self) -> None:
        """检查没有文件写入时给出明确说明，并返回空。"""
        text = _render([], "D:/项目/data")
        self.assertIn("还没有修改过任何游戏文件", text)


if __name__ == "__main__":
    unittest.main()
