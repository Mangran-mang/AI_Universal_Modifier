"""只读诊断服务参数校验测试。"""

import unittest
from pathlib import Path

from universal_modifier.application.services.diagnostic_service import DiagnosticService
from universal_modifier.domain.models.diagnostic import DiagnosticCommand, DiagnosticResult
from universal_modifier.domain.models.workspace import GameWorkspace


class FakeDiagnosticRunner:
    """记录参数并返回固定诊断结果。"""

    def __init__(self) -> None:
        """创建空调用记录，初始化后返回空。"""
        self.calls: list[tuple[DiagnosticCommand, Path, str]] = []

    def run(
        self,
        command: DiagnosticCommand,
        game_directory: Path,
        query: str = "",
    ) -> DiagnosticResult:
        """保存调用参数并返回固定输出。"""
        self.calls.append((command, game_directory, query))
        return DiagnosticResult(
            command=command,
            exit_code=0,
            output="模拟输出",
            duration_ms=1,
        )


class DiagnosticServiceTest(unittest.TestCase):
    """验证命令白名单和搜索词限制。"""

    def setUp(self) -> None:
        """创建临时游戏目录和服务，初始化后返回空。"""
        self.directory = Path(__file__).resolve().parent
        self.workspace = GameWorkspace(
            name="测试游戏",
            executable_path=None,
            directory=self.directory,
        )
        self.runner = FakeDiagnosticRunner()
        self.service = DiagnosticService(self.workspace, self.runner)

    def test_allows_fixed_directory_tree(self) -> None:
        """检查目录树命令可执行，并返回空。"""
        result = self.service.run("directory_tree")
        self.assertEqual(result.output, "模拟输出")
        self.assertEqual(self.runner.calls[0][0], DiagnosticCommand.DIRECTORY_TREE)

    def test_rejects_arbitrary_command_and_bad_query(self) -> None:
        """检查任意命令和非法搜索词被拒绝，并返回空。"""
        with self.assertRaises(ValueError):
            self.service.run("powershell")
        with self.assertRaises(ValueError):
            self.service.run("search_text", "")
        with self.assertRaises(ValueError):
            self.service.run("search_text", "第一行\n第二行")


if __name__ == "__main__":
    unittest.main()
