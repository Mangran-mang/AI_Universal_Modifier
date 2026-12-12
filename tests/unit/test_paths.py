"""程序目录与数据目录解析的单元测试。"""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from universal_modifier.infrastructure.config import paths


class ProgramDirectoryTest(unittest.TestCase):
    """验证源码运行与打包运行两种情形。"""

    def test_source_run_returns_project_root(self) -> None:
        """检查源码运行时返回项目根目录，并返回空。"""
        root = paths.program_directory()
        self.assertTrue((root / "src" / "universal_modifier").is_dir())

    def test_frozen_run_uses_executable_directory(self) -> None:
        """检查打包运行时以可执行文件所在目录为准，并返回空。"""
        executable = r"C:\Apps\AI万能修改器\AI万能修改器.exe"
        with mock.patch.object(sys, "frozen", True, create=True):
            with mock.patch.object(sys, "executable", executable):
                self.assertEqual(
                    paths.program_directory(), Path(r"C:\Apps\AI万能修改器")
                )

    def test_data_directory_follows_program_directory(self) -> None:
        """检查数据目录始终位于程序目录下，并返回空。"""
        with tempfile.TemporaryDirectory() as temporary:
            fake = Path(temporary) / "AI万能修改器.exe"
            with mock.patch.object(sys, "frozen", True, create=True):
                with mock.patch.object(sys, "executable", str(fake)):
                    self.assertEqual(
                        paths.data_directory(), Path(temporary).resolve() / "data"
                    )
                    self.assertTrue((Path(temporary) / "data").is_dir())

    def test_unwritable_program_directory_falls_back(self) -> None:
        """检查程序目录不可写时改用用户数据目录，并返回空。"""
        with tempfile.TemporaryDirectory() as temporary:
            fake = Path(temporary) / "app" / "AI万能修改器.exe"
            with mock.patch.object(sys, "frozen", True, create=True):
                with mock.patch.object(sys, "executable", str(fake)):
                    with mock.patch.object(paths, "_is_writable", return_value=False):
                        target = paths.data_directory()
            self.assertIn("AI万能修改器", str(target))
            self.assertEqual(target.name, "data")

    def test_legacy_directory_is_renamed(self) -> None:
        """检查旧版中文数据目录会被改名复用，并返回空。"""
        with tempfile.TemporaryDirectory() as temporary:
            legacy = Path(temporary) / "本地数据"
            legacy.mkdir()
            (legacy / "标记.txt").write_text("x", encoding="utf-8")
            with mock.patch.object(paths, "project_root", return_value=Path(temporary)):
                with mock.patch.object(paths, "is_frozen", return_value=False):
                    target = paths.data_directory()
            self.assertEqual(target.name, "data")
            self.assertTrue((target / "标记.txt").is_file())


if __name__ == "__main__":
    unittest.main()
