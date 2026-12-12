"""主程序识别的单元测试。"""

import tempfile
import unittest
from pathlib import Path

from universal_modifier.application.services.game_selection_service import (
    GameSelectionService,
)
from universal_modifier.infrastructure.game.locator.main_executable import (
    find_main_executable,
    is_helper_executable,
)


class EmptyExplorer:
    """返回空进程列表的浏览器。"""

    def list_processes(self):
        """返回空列表。"""
        return []


class MainExecutableTest(unittest.TestCase):
    """验证崩溃处理器不会被误判成游戏本体。"""

    def setUp(self) -> None:
        """创建临时游戏目录，初始化后返回空。"""
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.root = Path(self._temporary.name) / "Meme Mayhem"
        self.root.mkdir()

    def write_exe(self, name: str, size: int) -> Path:
        """写入一个指定大小的假可执行文件，返回路径。"""
        path = self.root / name
        path.write_bytes(b"MZ" + b"\x00" * max(0, size - 2))
        return path

    def test_helper_detection(self) -> None:
        """检查崩溃处理器被识别为辅助程序，并返回空。"""
        self.assertTrue(is_helper_executable("UnityCrashHandler64.exe"))
        self.assertTrue(is_helper_executable("CrashReportClient.exe"))
        self.assertTrue(is_helper_executable("unins000.exe"))
        self.assertFalse(is_helper_executable("Meme Mayhem.exe"))
        self.assertFalse(is_helper_executable("Balatro.exe"))

    def test_prefers_unity_data_convention(self) -> None:
        """检查同目录存在 _Data 时优先选它，并返回空。"""
        game = self.write_exe("Meme Mayhem.exe", 640)
        self.write_exe("UnityCrashHandler64.exe", 1130)
        (self.root / "Meme Mayhem_Data").mkdir()
        self.assertEqual(find_main_executable(self.root), game)

    def test_ignores_helper_even_when_larger(self) -> None:
        """检查崩溃处理器体积更大时也不会被选中，并返回空。"""
        self.write_exe("UnityCrashHandler64.exe", 5000)
        game = self.write_exe("Meme Mayhem.exe", 100)
        self.assertEqual(find_main_executable(self.root), game)

    def test_falls_back_to_directory_name(self) -> None:
        """检查没有 _Data 时按目录名匹配，并返回空。"""
        game = self.write_exe("Meme Mayhem.exe", 100)
        self.write_exe("Other.exe", 900)
        self.assertEqual(find_main_executable(self.root), game)

    def test_falls_back_to_largest(self) -> None:
        """检查名称都对不上时取最大的非辅助程序，并返回空。"""
        self.write_exe("Small.exe", 100)
        big = self.write_exe("Big.exe", 900)
        self.assertEqual(find_main_executable(self.root), big)

    def test_returns_none_when_only_helpers(self) -> None:
        """检查只有辅助程序时返回空值，并返回空。"""
        self.write_exe("UnityCrashHandler64.exe", 100)
        self.assertIsNone(find_main_executable(self.root))

    def test_returns_none_for_empty_directory(self) -> None:
        """检查空目录返回空值，并返回空。"""
        self.assertIsNone(find_main_executable(self.root))

    def test_selection_service_binds_detected_executable(self) -> None:
        """检查目录选择会自动绑上主程序，并返回空。"""
        game = self.write_exe("Meme Mayhem.exe", 640)
        self.write_exe("UnityCrashHandler64.exe", 1130)
        (self.root / "Meme Mayhem_Data").mkdir()
        service = GameSelectionService(EmptyExplorer(), find_main_executable)
        workspace = service.select_directory(self.root)
        self.assertEqual(workspace.executable_path, game.resolve())
        self.assertEqual(workspace.directory, self.root.resolve())

    def test_selection_service_without_finder_keeps_none(self) -> None:
        """检查未注入探测器时保持原有行为，并返回空。"""
        self.write_exe("Meme Mayhem.exe", 640)
        service = GameSelectionService(EmptyExplorer())
        self.assertIsNone(service.select_directory(self.root).executable_path)


if __name__ == "__main__":
    unittest.main()
