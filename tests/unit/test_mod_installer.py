"""模组安装器的单元测试。"""

import tempfile
import unittest
from pathlib import Path

from universal_modifier.domain.models.game_mod import GameModPackage
from universal_modifier.infrastructure.game.mods.mod_installer import ModInstaller


def make_package(**overrides) -> GameModPackage:
    """构造一个默认模组包，返回模组包对象。"""
    data = {
        "folder": "测试模组",
        "display_name": "测试模组",
        "description": "仅用于测试",
        "owner": "aium.test.owner",
        "files": (("additions/scripts/Trigger.lua.txt", "print('v1')"),),
    }
    data.update(overrides)
    return GameModPackage(**data)


class ModInstallerTest(unittest.TestCase):
    """验证安装、更新、归属校验与卸载。"""

    def setUp(self) -> None:
        """创建临时模组目录，初始化后返回空。"""
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.mods = Path(self._temporary.name) / "Mods"
        self.installer = ModInstaller()

    def test_install_creates_files_and_manifest(self) -> None:
        """检查安装后文件与清单都存在，并返回空。"""
        destination = self.installer.install(make_package(), self.mods)
        self.assertTrue((destination / "manifest.json").is_file())
        script = destination / "additions" / "scripts" / "Trigger.lua.txt"
        self.assertEqual(script.read_text(encoding="utf-8"), "print('v1')")

    def test_reinstall_updates_content(self) -> None:
        """检查重复安装会覆盖内容，并返回空。"""
        self.installer.install(make_package(), self.mods)
        updated = make_package(files=(("additions/scripts/Trigger.lua.txt", "print('v2')"),))
        destination = self.installer.install(updated, self.mods)
        script = destination / "additions" / "scripts" / "Trigger.lua.txt"
        self.assertEqual(script.read_text(encoding="utf-8"), "print('v2')")

    def test_refuses_foreign_folder(self) -> None:
        """检查同名目录不属于本工具时拒绝覆盖，并返回空。"""
        foreign = self.mods / "测试模组"
        foreign.mkdir(parents=True)
        (foreign / "manifest.json").write_text('{"name": "别人的"}', encoding="utf-8")
        with self.assertRaises(ValueError) as context:
            self.installer.install(make_package(), self.mods)
        self.assertIn("不属于本工具", str(context.exception))

    def test_is_installed_reports_state(self) -> None:
        """检查安装前后状态判断正确，并返回空。"""
        package = make_package()
        self.assertFalse(self.installer.is_installed(package, self.mods))
        self.installer.install(package, self.mods)
        self.assertTrue(self.installer.is_installed(package, self.mods))

    def test_uninstall_removes_own_mod(self) -> None:
        """检查卸载只删除本工具的内容，并返回空。"""
        package = make_package()
        self.installer.install(package, self.mods)
        self.assertTrue(self.installer.uninstall(package, self.mods))
        self.assertFalse((self.mods / "测试模组").exists())
        self.assertFalse(self.installer.uninstall(package, self.mods))

    def test_uninstall_refuses_foreign(self) -> None:
        """检查卸载别人的同名目录会被拒绝，并返回空。"""
        foreign = self.mods / "测试模组"
        foreign.mkdir(parents=True)
        (foreign / "manifest.json").write_text('{"name": "别人的"}', encoding="utf-8")
        with self.assertRaises(ValueError):
            self.installer.uninstall(make_package(), self.mods)
        self.assertTrue(foreign.exists())

    def test_rejects_unsafe_package(self) -> None:
        """检查越界路径与空内容被拒绝，并返回空。"""
        with self.assertRaises(ValueError):
            make_package(folder="../逃出去").validate()
        with self.assertRaises(ValueError):
            make_package(files=(("../外面.lua", "x"),)).validate()
        with self.assertRaises(ValueError):
            make_package(files=()).validate()

    def test_rejects_unsafe_file_at_install(self) -> None:
        """检查安装时也会拦住越界文件路径，并返回空。"""
        package = make_package(files=(("../../外面.lua", "x"),))
        with self.assertRaises(ValueError):
            self.installer.install(package, self.mods)


if __name__ == "__main__":
    unittest.main()
