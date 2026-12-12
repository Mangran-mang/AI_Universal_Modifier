"""存档与配置文件修改后端的单元测试。"""

import json
import tempfile
import unittest
from pathlib import Path

from universal_modifier.application.services.file_modifier_service import (
    FileModifierService,
)
from universal_modifier.domain.models.file_target import FileFieldBinding, FileFormat
from universal_modifier.domain.models.modifier import ModifierValueType
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.game.files.ini_document import IniDocument
from universal_modifier.infrastructure.game.files.json_document import JsonDocument


class JsonDocumentTest(unittest.TestCase):
    """验证 JSON 文档的按路径读写。"""

    def test_reads_nested_and_indexed_values(self) -> None:
        """检查能读到嵌套字段和数组元素，并返回空。"""
        document = JsonDocument('{"player": {"money": 100}, "bag": [{"n": 3}]}')
        self.assertEqual(document.read(("player", "money")), 100)
        self.assertEqual(document.read(("bag", "0", "n")), 3)

    def test_missing_field_raises(self) -> None:
        """检查路径不存在时抛出值错误，并返回空。"""
        document = JsonDocument('{"player": {"money": 100}}')
        with self.assertRaises(ValueError):
            document.read(("player", "gold"))

    def test_render_keeps_indent_and_trailing_newline(self) -> None:
        """检查渲染后保持两空格缩进和结尾换行，并返回空。"""
        document = JsonDocument('{\n  "money": 100\n}\n')
        document.write(("money",), 200)
        rendered = document.render()
        self.assertIn('  "money": 200', rendered)
        self.assertTrue(rendered.endswith("\n"))
        self.assertEqual(json.loads(rendered)["money"], 200)

    def test_rejects_non_json(self) -> None:
        """检查非 JSON 文本被拒绝，并返回空。"""
        with self.assertRaises(ValueError):
            JsonDocument("这不是 JSON")


class IniDocumentTest(unittest.TestCase):
    """验证 INI 文档只改目标行并保留注释。"""

    SAMPLE = (
        "; 游戏存档配置\n"
        "[Player]\n"
        "Money=100\n"
        "Name = 老王\n"
        "\n"
        "[Other]\n"
        "Money=999\n"
    )

    def test_reads_value_in_section(self) -> None:
        """检查按节名读取到正确的键，并返回空。"""
        document = IniDocument(self.SAMPLE)
        self.assertEqual(document.read(("Player", "Money")), "100")
        self.assertEqual(document.read(("Other", "Money")), "999")

    def test_write_only_changes_target_line(self) -> None:
        """检查写入后其他行和注释保持不变，并返回空。"""
        document = IniDocument(self.SAMPLE)
        document.write(("Player", "Money"), 500)
        rendered = document.render()
        self.assertIn("; 游戏存档配置", rendered)
        self.assertIn("[Player]\nMoney=500\n", rendered)
        self.assertIn("[Other]\nMoney=999\n", rendered)
        self.assertIn("Name = 老王", rendered)

    def test_preserves_inline_comment_and_spacing(self) -> None:
        """检查行内注释和等号后的空格被保留，并返回空。"""
        document = IniDocument("[A]\nGold = 10 ; 初始金币\n")
        document.write(("A", "Gold"), 99)
        self.assertEqual(document.render(), "[A]\nGold = 99 ; 初始金币\n")

    def test_missing_key_raises(self) -> None:
        """检查键不存在时抛出值错误，并返回空。"""
        document = IniDocument(self.SAMPLE)
        with self.assertRaises(ValueError):
            document.write(("Player", "Gold"), 1)


class FileModifierServiceTest(unittest.TestCase):
    """验证预览、备份、提交和交叉核对。"""

    def setUp(self) -> None:
        """搭建临时游戏目录和一份 JSON 存档，完成后返回空。"""
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        root = Path(self._temporary.name)
        self.game_directory = root / "game"
        self.game_directory.mkdir()
        self.backup_directory = root / "backup"
        self.workspace = GameWorkspace(
            name="测试游戏",
            executable_path=self.game_directory / "Game.exe",
            directory=self.game_directory,
        )
        self.service = FileModifierService(self.workspace, self.backup_directory)
        self.save_path = self.game_directory / "save" / "slot1.json"
        self.save_path.parent.mkdir()
        self.save_path.write_text(
            json.dumps({"player": {"money": 100}}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self.binding = FileFieldBinding(
            format=FileFormat.JSON,
            relative_path="save/slot1.json",
            selector=("player", "money"),
            value_type=ModifierValueType.INTEGER,
        )

    def test_ini_backup_and_line_endings_are_byte_exact(self) -> None:
        path = self.game_directory / "state.ini"
        binding = FileFieldBinding(FileFormat.INI, path.name, ("A", "x"), ModifierValueType.INTEGER)
        for newline in (b"\n", b"\r\n"):
            with self.subTest(newline=newline):
                data = newline.join((b"[A]", b"x=100", b"y=5", b""))
                path.write_bytes(data)
                result = self.service.apply(binding, 500, 100)
                self.assertEqual(result.backup_path.read_bytes(), data)
                self.assertEqual(path.read_bytes(), data.replace(b"100", b"500"))

    def test_read_current_returns_value(self) -> None:
        """检查能读到文件里的当前值，并返回空。"""
        self.assertEqual(self.service.read_current(self.binding), 100)

    def test_find_fields_from_two_observations_without_known_field_names(self) -> None:
        initial = '{"state":[{"a":100}],"other":100,"text":"100"}'
        self.save_path.write_text(initial, encoding="utf-8")
        first = self.service.find_numeric_fields(self.binding.relative_path, FileFormat.JSON, 100, "install")
        self.assertEqual(first, (("state.0.a", ModifierValueType.INTEGER), ("other", ModifierValueType.INTEGER)))
        self.assertEqual(self.save_path.read_text(encoding="utf-8"), initial)
        self.save_path.write_text(initial.replace('"a":100', '"a":125'), encoding="utf-8")
        second = self.service.find_numeric_fields(self.binding.relative_path, FileFormat.JSON, 125, "install")
        self.assertEqual(second, (("state.0.a", ModifierValueType.INTEGER),))
        observed_binding = FileFieldBinding(
            FileFormat.JSON, self.binding.relative_path, tuple(second[0][0].split(".")), second[0][1],
        )
        self.assertEqual(self.service.preview(observed_binding, 250, expected_current=125).old_value, 125)

    def test_find_ini_uses_existing_section_and_key_rules(self) -> None:
        path = self.game_directory / "state.ini"
        path.write_text('coins=0\n[Run]\nx=1.25 ; current\nX=8\n', encoding="utf-8")
        matches = self.service.find_numeric_fields(path.name, FileFormat.INI, 1.25, "install")
        self.assertEqual(matches, (("Run.x", ModifierValueType.FLOAT),))
        self.assertEqual(self.service.find_numeric_fields(path.name, FileFormat.INI, 8, "install"), ())

    def test_preview_does_not_touch_file(self) -> None:
        """检查预览只生成差异，不修改磁盘文件，并返回空。"""
        before = self.save_path.read_text(encoding="utf-8")
        preview = self.service.preview(self.binding, 500)
        self.assertEqual(preview.old_value, 100)
        self.assertIn('"money": 500', preview.diff_text)
        self.assertEqual(self.save_path.read_text(encoding="utf-8"), before)

    def test_preview_rejects_wrong_expected_value(self) -> None:
        """检查用户给出的当前值和文件不一致时拒绝预览，并返回空。"""
        with self.assertRaises(ValueError):
            self.service.preview(self.binding, 500, expected_current=99)

    def test_apply_writes_backs_up_and_verifies(self) -> None:
        """检查提交后写入成功、生成备份并能读回，并返回空。"""
        result = self.service.apply(self.binding, 500, expected_current=100)
        self.assertTrue(result.success)
        self.assertIsNotNone(result.backup_path)
        self.assertTrue(result.backup_path.exists())
        self.assertIn("100", result.backup_path.read_text(encoding="utf-8"))
        self.assertEqual(self.service.read_current(self.binding), 500)

    def test_apply_refuses_when_value_changed(self) -> None:
        """检查确认值和文件当前值不一致时拒绝写入，并返回空。"""
        self.save_path.write_text('{"player": {"money": 777}}', encoding="utf-8")
        result = self.service.apply(self.binding, 500, expected_current=100)
        self.assertFalse(result.success)
        self.assertEqual(self.service.read_current(self.binding), 777)

    def test_rejects_path_outside_game_directory(self) -> None:
        """检查越界路径被拒绝，并返回空。"""
        binding = FileFieldBinding(
            format=FileFormat.JSON,
            relative_path="../secret.json",
            selector=("a",),
            value_type=ModifierValueType.INTEGER,
        )
        with self.assertRaises(ValueError):
            self.service.resolve_path(binding)

    def test_reports_missing_file(self) -> None:
        """检查文件不存在时给出可读错误，并返回空。"""
        binding = FileFieldBinding(
            format=FileFormat.JSON,
            relative_path="save/missing.json",
            selector=("a",),
            value_type=ModifierValueType.INTEGER,
        )
        with self.assertRaises(ValueError):
            self.service.read_current(binding)

    def test_writes_to_registered_save_root(self) -> None:
        """检查登记过的存档根目录可以被读写，并返回空。"""
        save_root = Path(self._temporary.name) / "LocalLow" / "Vendor" / "Game"
        save_root.mkdir(parents=True)
        (save_root / "save.json").write_text('{"gold": 7}', encoding="utf-8")
        self.service.register_save_roots({"local_low": save_root})
        binding = FileFieldBinding(
            format=FileFormat.JSON,
            relative_path="save.json",
            selector=("gold",),
            value_type=ModifierValueType.INTEGER,
            root="local_low",
        )
        self.assertEqual(self.service.read_current(binding), 7)
        result = self.service.apply(binding, 99, expected_current=7)
        self.assertTrue(result.success)
        written = json.loads((save_root / "save.json").read_text(encoding="utf-8"))
        self.assertEqual(written["gold"], 99)

    def test_unregistered_save_root_is_rejected(self) -> None:
        """检查没有登记过的存档根目录被拒绝，并返回空。"""
        binding = FileFieldBinding(
            format=FileFormat.JSON,
            relative_path="save.json",
            selector=("gold",),
            value_type=ModifierValueType.INTEGER,
            root="local_low",
        )
        with self.assertRaises(ValueError) as context:
            self.service.read_current(binding)
        self.assertIn("游戏侦察", str(context.exception))

    def test_unknown_root_name_is_rejected(self) -> None:
        """检查非法的存档位置类别在绑定校验时被拒绝，并返回空。"""
        binding = FileFieldBinding(
            format=FileFormat.JSON,
            relative_path="save.json",
            selector=("gold",),
            value_type=ModifierValueType.INTEGER,
            root="C:/Windows",
        )
        with self.assertRaises(ValueError):
            self.service.read_current(binding)

    def test_ini_end_to_end(self) -> None:
        """检查 INI 文件也能完成读取和提交，并返回空。"""
        config = self.game_directory / "game.ini"
        config.write_text("[Main]\nSpeed = 1.0 ; 游戏速度\n", encoding="utf-8")
        binding = FileFieldBinding(
            format=FileFormat.INI,
            relative_path="game.ini",
            selector=("Main", "Speed"),
            value_type=ModifierValueType.FLOAT,
        )
        self.assertAlmostEqual(float(self.service.read_current(binding)), 1.0)
        result = self.service.apply(binding, 2.0, expected_current=1.0)
        self.assertTrue(result.success)
        self.assertIn("Speed = 2 ; 游戏速度", config.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
