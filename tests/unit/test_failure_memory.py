"""失败记忆存储的单元测试。"""

import tempfile
import unittest
from pathlib import Path

from universal_modifier.domain.models.failure_memory import FailureCause, FailureRecord
from universal_modifier.infrastructure.persistence.experiences.failure_memory import (
    JsonlFailureMemoryRepository,
)


def make_record(**overrides) -> FailureRecord:
    """构造一条默认失败记录，返回记录对象。"""
    data = {
        "game_key": "c:/games/a",
        "game_name": "游戏甲",
        "engine": "Unity",
        "cause": FailureCause.VALUE_NOT_IN_MEMORY,
        "summary": "画面数值和内存对不上",
    }
    data.update(overrides)
    return FailureRecord(**data)


class FailureMemoryTest(unittest.TestCase):
    """验证保存、去重和检索顺序。"""

    def setUp(self) -> None:
        """创建临时目录和仓库，初始化后返回空。"""
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.root = Path(self._temporary.name)
        self.repository = JsonlFailureMemoryRepository(self.root)

    def test_saves_and_reads_back(self) -> None:
        """检查保存后能按同款游戏检索到，并返回空。"""
        self.repository.save(make_record(attempted=("int32 扫描", "float 扫描")))
        records = self.repository.search("c:/games/a")
        self.assertEqual(len(records), 1)
        self.assertIs(records[0].cause, FailureCause.VALUE_NOT_IN_MEMORY)
        self.assertEqual(records[0].attempted, ("int32 扫描", "float 扫描"))
        self.assertIn("画面上的数值", records[0].cause_label)

    def test_duplicate_record_is_skipped(self) -> None:
        """检查相同游戏、原因和说明不会重复写入，并返回空。"""
        record = make_record()
        self.repository.save(record)
        self.repository.save(make_record(id="other"))
        self.assertEqual(len(self.repository.search("c:/games/a")), 1)

    def test_same_engine_failures_are_surfaced(self) -> None:
        """检查同引擎的其他游戏失败记录也会被带出，并返回空。"""
        self.repository.save(make_record())
        self.repository.save(
            make_record(
                game_key="c:/games/b",
                game_name="游戏乙",
                cause=FailureCause.ONLINE_DATA,
                summary="数据在服务器",
            )
        )
        records = self.repository.search("c:/games/b", engine="Unity")
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0].game_name, "游戏乙")

    def test_other_engine_is_not_surfaced(self) -> None:
        """检查不同引擎的记录不会被带出，并返回空。"""
        self.repository.save(make_record())
        self.assertEqual(self.repository.search("c:/games/b", engine="Unreal"), [])

    def test_corrupt_line_is_skipped(self) -> None:
        """检查损坏行被跳过且不影响其他记录，并返回空。"""
        self.repository.save(make_record())
        path = self.root / "失败经验.jsonl"
        with path.open("a", encoding="utf-8") as file:
            file.write("{损坏内容\n")
        self.assertEqual(len(self.repository.search("c:/games/a")), 1)


if __name__ == "__main__":
    unittest.main()
