"""可移植游戏指纹和引擎识别测试。"""

import tempfile
import unittest
from pathlib import Path

from universal_modifier.domain.models.game_identity import portable_game_folder_name
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.game.locator.game_identity_inspector import GameIdentityInspector


class GameIdentityInspectorTest(unittest.TestCase):
    """验证文件哈希、主程序选择和文件夹命名。"""

    def test_hashes_executable_and_detects_unity(self) -> None:
        """检查 Unity 指纹和目录名不含本机路径，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            game_exe = root / "星露谷物语.exe"
            game_exe.write_bytes(b"game-binary-content" * 100)
            (root / "星露谷物语_Data").mkdir()
            workspace = GameWorkspace(
                name="我的农场",
                executable_path=game_exe,
                directory=root,
            )
            identity = GameIdentityInspector().inspect(workspace)
            self.assertEqual(identity.name, "星露谷物语")
            self.assertEqual(identity.engine, "Unity")
            self.assertEqual(len(identity.executable_sha256), 64)
            folder_name = portable_game_folder_name(identity)
            self.assertTrue(folder_name.startswith("星露谷物语__"))
            self.assertNotIn(str(root), folder_name)

    def test_detects_love_lua_engine(self) -> None:
        """检查 love.dll 被识别为 LÖVE/Lua，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            game_exe = root / "Balatro.exe"
            game_exe.write_bytes(b"fake-exe")
            (root / "love.dll").write_bytes(b"fake-love")
            (root / "lua51.dll").write_bytes(b"fake-lua")
            identity = GameIdentityInspector().inspect(
                GameWorkspace(name="小丑牌", executable_path=game_exe, directory=root)
            )
            self.assertEqual(identity.engine, "LÖVE/Lua")

    def test_hash_changes_with_game_version(self) -> None:
        """检查主程序内容变化会生成不同指纹，并返回空。"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            game_exe = root / "Game.exe"
            game_exe.write_bytes(b"version-one")
            workspace = GameWorkspace(
                name="Game",
                executable_path=game_exe,
                directory=root,
            )
            inspector = GameIdentityInspector()
            first = inspector.inspect(workspace)
            game_exe.write_bytes(b"version-two")
            second = inspector.inspect(workspace)
            self.assertNotEqual(first.executable_sha256, second.executable_sha256)


if __name__ == "__main__":
    unittest.main()
