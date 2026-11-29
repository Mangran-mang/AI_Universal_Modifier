"""在临时游戏目录验证只读命令和审计日志。"""

import os
import tempfile
import unittest
from pathlib import Path

from universal_modifier.domain.models.diagnostic import DiagnosticCommand
from universal_modifier.infrastructure.game.diagnostics.readonly_commands import ReadOnlyDiagnosticRunner


@unittest.skipUnless(os.name == "nt", "只读诊断命令依赖 Windows 内置工具")
class DiagnosticLiveTest(unittest.TestCase):
    """验证目录树、文本搜索和审计记录真实可用。"""

    def test_directory_tree_and_search(self) -> None:
        """检查只读命令找到测试文件并写入审计，返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            game_directory = root / "游戏目录"
            game_directory.mkdir()
            config = game_directory / "settings.ini"
            config.write_text("gold = 100\n", encoding="utf-8")
            audit = root / "日志" / "审计.jsonl"
            runner = ReadOnlyDiagnosticRunner(audit)

            tree = runner.run(DiagnosticCommand.DIRECTORY_TREE, game_directory)
            self.assertIn("settings.ini", tree.output)
            searched = runner.run(
                DiagnosticCommand.SEARCH_TEXT,
                game_directory,
                "gold",
            )
            self.assertIn("100", searched.output)
            self.assertEqual(config.read_text(encoding="utf-8"), "gold = 100\n")
            self.assertTrue(audit.exists())
            self.assertEqual(len(audit.read_text(encoding="utf-8").splitlines()), 2)


if __name__ == "__main__":
    unittest.main()
