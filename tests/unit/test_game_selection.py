"""游戏选择应用服务的单元测试。"""

import tempfile
import unittest
from pathlib import Path

from universal_modifier.application.services.game_selection_service import GameSelectionService
from universal_modifier.domain.models.game_process import GameProcess


class EmptyProcessExplorer:
    """提供空进程列表的测试浏览器。"""

    def list_processes(self) -> list[GameProcess]:
        """返回固定的空进程列表。"""
        return []


class GameSelectionServiceTest(unittest.TestCase):
    """验证进程和目录会转换为统一工作区。"""

    def setUp(self) -> None:
        """创建使用空进程浏览器的选择服务，并返回空。"""
        self.service = GameSelectionService(EmptyProcessExplorer())

    def test_select_directory(self) -> None:
        """检查有效目录转换为工作区，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            workspace = self.service.select_directory(directory)
            self.assertEqual(workspace.directory, Path(directory).resolve())
            self.assertIsNone(workspace.process_id)

    def test_select_process(self) -> None:
        """检查进程路径和进程号写入工作区，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            executable = Path(directory) / "测试游戏.exe"
            process = GameProcess(pid=123, name="测试游戏.exe", executable_path=executable)
            workspace = self.service.select_process(process)
            self.assertEqual(workspace.name, "测试游戏")
            self.assertEqual(workspace.process_id, 123)
            self.assertEqual(workspace.directory, Path(directory))


if __name__ == "__main__":
    unittest.main()
