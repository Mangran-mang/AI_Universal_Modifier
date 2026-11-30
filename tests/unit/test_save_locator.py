"""存档位置查找的单元测试。"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from universal_modifier.domain.models.game_profile import SaveLocationKind
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.game.diagnostics import save_locator
from universal_modifier.infrastructure.game.diagnostics.save_locator import (
    UserDataSaveLocator,
)


class SaveLocatorTest(unittest.TestCase):
    """验证用户目录和 Steam 存档的查找。"""

    def setUp(self) -> None:
        """创建临时目录结构，初始化后返回空。"""
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.root = Path(self._temporary.name)
        self.locator = UserDataSaveLocator()

    def test_finds_editable_save_in_local_low(self) -> None:
        """检查能在 LocalLow 下按游戏名找到可编辑存档，并返回空。"""
        save_dir = self.root / "Vendor" / "测试游戏"
        save_dir.mkdir(parents=True)
        (save_dir / "save.json").write_text('{"gold": 1}', encoding="utf-8")
        (save_dir / "profile.dat").write_bytes(b"\x00")
        workspace = GameWorkspace(
            name="测试游戏",
            executable_path=self.root / "Game.exe",
            directory=self.root / "install",
        )
        with patch.object(
            save_locator,
            "_search_roots",
            return_value=((SaveLocationKind.LOCAL_LOW, self.root),),
        ):
            candidates = self.locator.find(workspace)
        self.assertTrue(candidates)
        first = candidates[0]
        self.assertIs(first.kind, SaveLocationKind.LOCAL_LOW)
        self.assertIn("save.json", first.editable_files)
        self.assertEqual(first.file_count, 2)

    def test_returns_empty_when_name_does_not_match(self) -> None:
        """检查没有匹配目录时返回空，并返回空。"""
        unrelated = self.root / "Vendor" / "别的游戏"
        unrelated.mkdir(parents=True)
        (unrelated / "save.json").write_text("{}", encoding="utf-8")
        workspace = GameWorkspace(
            name="测试游戏",
            executable_path=self.root / "Game.exe",
            directory=self.root / "install",
        )
        with patch.object(
            save_locator,
            "_search_roots",
            return_value=((SaveLocationKind.LOCAL_LOW, self.root),),
        ):
            self.assertEqual(self.locator.find(workspace), ())

    def test_finds_steam_userdata_by_appid(self) -> None:
        """检查能按 steam_appid.txt 定位 Steam 云存档，并返回空。"""
        install = self.root / "Steam" / "steamapps" / "common" / "Game"
        install.mkdir(parents=True)
        (install / "steam_appid.txt").write_text("12345", encoding="utf-8")
        # 真实 Steam 目录里 userdata 与 steamapps 同级
        remote = self.root / "Steam" / "userdata" / "111" / "12345"
        remote.mkdir(parents=True)
        (remote / "savegame.json").write_text("{}", encoding="utf-8")
        workspace = GameWorkspace(
            name="Game",
            executable_path=install / "Game.exe",
            directory=install,
        )
        with patch.object(save_locator, "_search_roots", return_value=()):
            candidates = self.locator.find(workspace)
        self.assertEqual(len(candidates), 1)
        self.assertIs(candidates[0].kind, SaveLocationKind.STEAM_USERDATA)
        self.assertIn("savegame.json", candidates[0].editable_files)


if __name__ == "__main__":
    unittest.main()
