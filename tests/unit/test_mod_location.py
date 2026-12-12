"""模组装到游戏目录外（例如 AppData）时的测试。"""

import json
from types import SimpleNamespace
from universal_modifier.application.services.write_confirmation import write_confirmation
import tempfile
import unittest
from pathlib import Path

from universal_modifier.application.services.file_modifier_service import (
    FileModifierService,
)
from universal_modifier.application.services.game_tool_service import GameToolService
from universal_modifier.domain.models.tool_outcome import ToolError
from universal_modifier.domain.models.workspace import GameWorkspace

MOD_FILES = json.dumps({"main.gd": "extends Node"})


class ModLocationTest(unittest.TestCase):
    """验证 location 参数把模组装到已登记的存档根目录。"""

    def setUp(self) -> None:
        """准备临时游戏目录与用户数据目录，初始化后返回空。"""
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.root = Path(self._temporary.name)
        self.game = self.root / "game"
        self.game.mkdir()
        self.roaming = self.root / "roaming"
        (self.roaming / "Brotato").mkdir(parents=True)
        self.workspace = GameWorkspace(
            name="Brotato",
            executable_path=None,
            directory=self.game,
        )
        self.enterContext(write_confirmation(lambda preview: True))
        self.files = FileModifierService(self.workspace, self.root / "backup")
        self.files.register_save_roots({"roaming": self.roaming})
        self.service = GameToolService(
            workspace=self.workspace,
            runtime=SimpleNamespace(inspect=lambda _: SimpleNamespace(running=False)),
            memory=None,
            scan_sessions=None,
            modifiers=None,
            engine=None,
            experiences=None,
            files=self.files,
        )

    def test_no_write_when_running_or_probe_failed(self) -> None:
        path = self.game / "state.ini"
        path.write_bytes(b"coins=1\n")
        self.service._runtime.inspect = lambda _: SimpleNamespace(running=True)
        with self.assertRaisesRegex(ToolError, "正在运行"):
            self.service.apply_file_change(path.name, "ini", "coins", "2", "1")
        def fail(_):
            raise OSError("runtime unavailable")
        self.service._runtime.inspect = fail
        with self.assertRaisesRegex(ToolError, "无法检查"):
            self.service.apply_file_change(path.name, "ini", "coins", "2", "1")
        self.assertEqual(path.read_bytes(), b"coins=1\n")

    def test_recheck_after_confirmation(self) -> None:
        path = self.game / "state.ini"
        path.write_bytes(b"coins=1\n")
        def change_during_prompt(preview):
            path.write_bytes(b"coins=1\nlevel=2\n")
            return True
        with write_confirmation(change_during_prompt), self.assertRaisesRegex(ToolError, "发生变化"):
            self.service.apply_file_change(path.name, "ini", "coins", "2", "1")
        self.assertEqual(path.read_bytes(), b"coins=1\nlevel=2\n")

    def test_installs_into_registered_root(self) -> None:
        """检查模组能装到 Roaming 下的模组目录，并返回空。"""
        destination = self.service.install_game_mod(
            "Brotato/mods",
            "TestMod",
            "测试模组",
            "仅测试",
            MOD_FILES,
            location="roaming",
        )
        self.assertEqual(destination, (self.roaming / "Brotato" / "mods" / "TestMod").resolve())
        self.assertTrue((destination / "main.gd").is_file())
        self.assertTrue((destination / "manifest.json").is_file())

    def test_uninstall_uses_same_location(self) -> None:
        """检查按同一 location 卸载能删掉模组，并返回空。"""
        self.service.install_game_mod(
            "Brotato/mods",
            "TestMod",
            "测试模组",
            "仅测试",
            MOD_FILES,
            location="roaming",
        )
        self.assertTrue(
            self.service.uninstall_game_mod("Brotato/mods", "TestMod", "roaming")
        )
        self.assertFalse((self.roaming / "Brotato" / "mods" / "TestMod").exists())

    def test_unregistered_location_is_rejected(self) -> None:
        """检查未登记的 location 会被拒绝，并返回空。"""
        with self.assertRaises(ToolError) as context:
            self.service.install_game_mod(
                "Brotato/mods",
                "TestMod",
                "测试模组",
                "仅测试",
                MOD_FILES,
                location="local_low",
            )
        self.assertIn("还没有确认", str(context.exception))

    def test_rejects_non_mod_directory(self) -> None:
        """检查不像模组目录的路径会被拒绝，并返回空。"""
        with self.assertRaises(ToolError) as context:
            self.service.install_game_mod(
                "Brotato/save",
                "TestMod",
                "测试模组",
                "仅测试",
                MOD_FILES,
                location="roaming",
            )
        self.assertIn("模组目录", str(context.exception))


if __name__ == "__main__":
    unittest.main()
