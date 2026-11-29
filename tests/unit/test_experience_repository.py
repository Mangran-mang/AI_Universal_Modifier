"""JSONL 成功经验库的持久化、Markdown 和检索测试。"""

import tempfile
import unittest
from pathlib import Path

from universal_modifier.domain.models.experience import ExperienceRecord, MethodKind, MethodScope
from universal_modifier.infrastructure.persistence.experiences.experience_repository import JsonlExperienceRepository


def make_record(game_key: str, task: str, scope: MethodScope) -> ExperienceRecord:
    """构造测试经验，返回经验记录。"""
    return ExperienceRecord(
        game_key=game_key,
        game_name="测试游戏" if scope is MethodScope.GAME else "通用方法",
        task=task,
        method_kind=MethodKind.MEMORY_SCAN,
        scope=scope,
        steps=("确认数值", "扫描并筛选", "写入后验证"),
        why_success="候选地址收敛且读回一致",
        tags=("内存扫描",),
    )


class JsonlExperienceRepositoryTest(unittest.TestCase):
    """验证文本经验持久化、游戏隔离检索和 Markdown 生成。"""

    def test_persists_and_searches_general_plus_current_game(self) -> None:
        """检查通用方法和当前游戏经验可被检索，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = JsonlExperienceRepository(root)
            repository.save(make_record("*", "通用数值扫描方法", MethodScope.GENERAL))
            repository.save(make_record("游戏A", "修改游戏A金币", MethodScope.GAME))
            repository.save(make_record("游戏B", "修改游戏B金币", MethodScope.GAME))

            reopened = JsonlExperienceRepository(root)
            records = reopened.search("游戏A")
            self.assertEqual(len(records), 2)
            self.assertEqual({record.game_key for record in records}, {"*", "游戏A"})
            self.assertFalse(any(record.game_key == "游戏B" for record in records))

            filtered = reopened.search("游戏A", query="金币")
            self.assertEqual([record.game_key for record in filtered], ["游戏A"])

            without_general = reopened.search("游戏A", include_general=False)
            self.assertEqual([record.game_key for record in without_general], ["游戏A"])

    def test_writes_readable_markdown_and_skips_broken_jsonl(self) -> None:
        """检查 Markdown 可读且损坏行被跳过，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            repository = JsonlExperienceRepository(root)
            repository.save(make_record("*", "通用数值扫描方法", MethodScope.GENERAL))
            repository.save(make_record("游戏A", "修改游戏A金币", MethodScope.GAME))

            markdown = (root / "经验库.md").read_text(encoding="utf-8")
            self.assertIn("# 游戏修改成功经验", markdown)
            self.assertIn("## 通用方法", markdown)
            self.assertIn("## 游戏特例", markdown)
            self.assertIn("候选地址收敛且读回一致", markdown)

            with (root / "经验库.jsonl").open("a", encoding="utf-8") as file:
                file.write("这不是 JSON\n")
            records = repository.search("游戏A")
            self.assertEqual(len(records), 2)


if __name__ == "__main__":
    unittest.main()
