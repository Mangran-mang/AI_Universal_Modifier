"""资源规则补丁器的单元测试。

用一个把容器当成 JSON 字典的假编解码器，验证备份、指纹、原子替换和还原，
不依赖真实游戏资源。
"""

import json
import tempfile
import unittest
from pathlib import Path

from universal_modifier.domain.models.asset_patch import AssetRulePatch
from universal_modifier.infrastructure.game.files.asset_rule_patcher import (
    AssetRulePatcher,
)


class FakeCodec:
    """把容器当成 {"entries": {条目: 文本}} 的 JSON 文件。"""

    key = "fake"
    label = "假容器"

    def supports(self, path: Path) -> bool:
        """接受 .bundle 文件。"""
        return path.suffix == ".bundle"

    def read_text(self, path: Path, entry: str) -> str:
        """读取指定条目的文本。"""
        data = json.loads(path.read_text(encoding="utf-8"))
        if entry not in data["entries"]:
            raise ValueError(f"容器里没有 {entry} 这个条目")
        return data["entries"][entry]

    def write_text(
        self,
        source: Path,
        entry: str,
        contents: str,
        target: Path,
    ) -> None:
        """把改好文本的容器写到目标路径。"""
        data = json.loads(source.read_text(encoding="utf-8"))
        if entry not in data["entries"]:
            raise ValueError(f"容器里没有 {entry} 这个条目")
        data["entries"][entry] = contents
        target.write_text(json.dumps(data), encoding="utf-8")


def make_patch(**overrides) -> AssetRulePatch:
    """构造一条默认替换规则，返回规则对象。"""
    data = {
        "container": "Data/assets.bundle",
        "entry": "Scripts/Gold.lua.txt",
        "original_fragment": "return 100",
        "replacement": "return 9999",
    }
    data.update(overrides)
    return AssetRulePatch(**data)


class AssetRulePatcherTest(unittest.TestCase):
    """验证安全的资源改写流程。"""

    def setUp(self) -> None:
        """创建临时游戏目录和一个假容器，初始化后返回空。"""
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.game = Path(self._temporary.name)
        self.container = self.game / "Data" / "assets.bundle"
        self.container.parent.mkdir(parents=True)
        self.container.write_text(
            json.dumps({"entries": {"Scripts/Gold.lua.txt": "return 100"}}),
            encoding="utf-8",
        )
        self.patcher = AssetRulePatcher(FakeCodec())

    def test_apply_replaces_fragment_and_keeps_backup(self) -> None:
        """检查替换生效且原件被备份，并返回空。"""
        result = self.patcher.apply(self.game, make_patch())
        self.assertTrue(result.success)
        self.assertIn("return 9999", self.container.read_text(encoding="utf-8"))
        self.assertTrue(Path(result.backup_path).is_file())
        self.assertNotEqual(result.digest_before, result.digest_after)

    def test_is_patched_reflects_state(self) -> None:
        """检查修改前后状态判断正确，并返回空。"""
        self.assertFalse(self.patcher.is_patched(self.game, "Data/assets.bundle"))
        self.patcher.apply(self.game, make_patch())
        self.assertTrue(self.patcher.is_patched(self.game, "Data/assets.bundle"))

    def test_restore_refuses_game_update(self) -> None:
        self.patcher.apply(self.game, make_patch())
        self.container.write_bytes(b"new game version")
        with self.assertRaisesRegex(ValueError, "已更新"):
            self.patcher.restore(self.game, make_patch().container)
        self.assertEqual(self.container.read_bytes(), b"new game version")

    def test_modified_backup_cannot_replace_game(self) -> None:
        result = self.patcher.apply(self.game, make_patch())
        patched = self.container.read_bytes()
        Path(result.backup_path).write_bytes(b"broken")
        with self.assertRaisesRegex(ValueError, "备份已发生变化"):
            self.patcher.restore(self.game, make_patch().container)
        self.assertEqual(self.container.read_bytes(), patched)

    def test_restore_rechecks_before_replace(self) -> None:
        self.patcher.apply(self.game, make_patch())
        checks = []
        def changed():
            checks.append(True)
            if len(checks) == 2:
                self.container.write_bytes(b"changed")
        patcher = AssetRulePatcher(FakeCodec(), ensure_closed=changed)
        with self.assertRaisesRegex(ValueError, "还原期间"):
            patcher.restore(self.game, make_patch().container)
        self.assertEqual(self.container.read_bytes(), b"changed")

    def test_restore_brings_original_back(self) -> None:
        """检查还原后内容与原件一致，并返回空。"""
        original = self.container.read_bytes()
        self.patcher.apply(self.game, make_patch())
        result = self.patcher.restore(self.game, "Data/assets.bundle")
        self.assertTrue(result.success)
        self.assertEqual(self.container.read_bytes(), original)
        self.assertFalse(self.patcher.is_patched(self.game, "Data/assets.bundle"))

    def test_second_apply_starts_from_original(self) -> None:
        """检查重复修改始终基于原始备份，不会叠加，并返回空。"""
        self.patcher.apply(self.game, make_patch())
        second = make_patch(replacement="return 500")
        result = self.patcher.apply(self.game, second)
        self.assertTrue(result.success)
        text = self.container.read_text(encoding="utf-8")
        self.assertIn("return 500", text)
        self.assertNotIn("return 9999", text)

    def test_refuses_when_fragment_missing(self) -> None:
        """检查原文片段不存在时拒绝修改，并返回空。"""
        patch = make_patch(original_fragment="return 777")
        with self.assertRaises(ValueError) as context:
            self.patcher.apply(self.game, patch)
        self.assertIn("命中 0 次", str(context.exception))

    def test_refuses_when_fragment_repeats(self) -> None:
        """检查原文片段出现多次时拒绝修改，并返回空。"""
        self.container.write_text(
            json.dumps(
                {"entries": {"Scripts/Gold.lua.txt": "return 100\nreturn 100"}}
            ),
            encoding="utf-8",
        )
        with self.assertRaises(ValueError) as context:
            self.patcher.apply(self.game, make_patch())
        self.assertIn("命中 2 次", str(context.exception))

    def test_refuses_foreign_modification(self) -> None:
        """检查文件被其他工具改过时拒绝覆盖，并返回空。"""
        self.patcher.apply(self.game, make_patch())
        self.container.write_text(
            json.dumps({"entries": {"Scripts/Gold.lua.txt": "别人改的内容"}}),
            encoding="utf-8",
        )
        with self.assertRaises(ValueError) as context:
            self.patcher.apply(self.game, make_patch())
        self.assertIn("已被其他工具改动", str(context.exception))

    def test_refuses_wrong_expected_digest(self) -> None:
        """检查首次修改时版本指纹不符会被拒绝，并返回空。"""
        with self.assertRaises(ValueError) as context:
            self.patcher.apply(self.game, make_patch(), expected_digest="0" * 64)
        self.assertIn("版本与已验证版本不一致", str(context.exception))

    def test_rejects_path_outside_game(self) -> None:
        """检查越界路径被拒绝，并返回空。"""
        patch = make_patch(container="../outside.bundle")
        with self.assertRaises(ValueError):
            self.patcher.apply(self.game, patch)

    def test_ensure_closed_is_called(self) -> None:
        """检查「游戏已关闭」检查会被调用，并返回空。"""
        calls: list[int] = []

        def ensure_closed() -> None:
            calls.append(1)
            raise ValueError("请先退出游戏")

        patcher = AssetRulePatcher(FakeCodec(), ensure_closed=ensure_closed)
        with self.assertRaises(ValueError):
            patcher.apply(self.game, make_patch())
        self.assertTrue(calls)


if __name__ == "__main__":
    unittest.main()
