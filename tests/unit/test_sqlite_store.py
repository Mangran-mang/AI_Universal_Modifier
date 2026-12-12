"""SQLite 存档探测与修改的单元测试。"""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from universal_modifier.application.services.file_modifier_service import (
    FileModifierService,
)
from universal_modifier.domain.models.modifier import ModifierValueType
from universal_modifier.domain.models.sqlite_target import SqliteFieldBinding
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.game.files.sqlite_store import (
    SqliteError,
    backup_database,
    inspect_database,
    is_sqlite_file,
    read_value,
    update_value,
)


def create_database(path: Path) -> None:
    """创建一个带普通字段和二进制字段的测试数据库，完成后返回空。"""
    conn = sqlite3.connect(str(path))
    try:
        with conn:
            conn.execute(
                "CREATE TABLE player ("
                "id INTEGER PRIMARY KEY, name TEXT, gold INTEGER, "
                "ratio REAL, blob BLOB)"
            )
            conn.execute(
                "INSERT INTO player (id, name, gold, ratio, blob) "
                "VALUES (1, '小明', 100, 1.5, x'0102')"
            )
    finally:
        conn.close()


class SqliteStoreTest(unittest.TestCase):
    """验证探测、读取、更新和备份。"""

    def setUp(self) -> None:
        """创建临时目录和测试数据库，初始化后返回空。"""
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        self.root = Path(self._temporary.name)
        self.database = self.root / "save.db"
        create_database(self.database)

    def test_detects_sqlite_header(self) -> None:
        """检查能识别 SQLite 文件和非数据库文件，并返回空。"""
        self.assertTrue(is_sqlite_file(self.database))
        other = self.root / "plain.dat"
        other.write_bytes(b"not a database")
        self.assertFalse(is_sqlite_file(other))

    def test_inspect_lists_tables_and_editable_columns(self) -> None:
        """检查探测结果区分可改字段和二进制字段，并返回空。"""
        info = inspect_database(self.database)
        self.assertTrue(info.is_sqlite)
        self.assertEqual(len(info.tables), 1)
        table = info.tables[0]
        self.assertEqual(table.name, "player")
        self.assertEqual(table.row_count, 1)
        editable = {item.name for item in table.editable_columns}
        self.assertIn("gold", editable)
        self.assertIn("ratio", editable)
        # 文本字段和二进制字段都不算可改数值
        self.assertNotIn("name", editable)
        self.assertNotIn("blob", editable)
        self.assertIn("name", {item.name for item in table.text_columns})
        self.assertIn("blob", {item.name for item in table.blob_columns})
        self.assertTrue(info.editable)
        self.assertFalse(info.blob_only)

    def test_blob_only_database_is_not_editable(self) -> None:
        """检查只有键名和二进制块的数据库被判定为不可修改，并返回空。"""
        path = self.root / "blob.db"
        conn = sqlite3.connect(str(path))
        try:
            with conn:
                conn.execute("CREATE TABLE local_save (key varchar, value BLOB)")
                conn.execute("INSERT INTO local_save VALUES ('display', x'0102')")
        finally:
            conn.close()
        info = inspect_database(path)
        self.assertTrue(info.is_sqlite)
        self.assertFalse(info.editable)
        self.assertTrue(info.blob_only)
        table = info.tables[0]
        self.assertEqual(table.editable_columns, ())
        self.assertEqual([item.name for item in table.blob_columns], ["value"])

    def test_non_sqlite_file_is_reported(self) -> None:
        """检查非 SQLite 文件给出可读结论，并返回空。"""
        other = self.root / "plain.dat"
        other.write_bytes(b"not a database")
        info = inspect_database(other)
        self.assertFalse(info.is_sqlite)
        self.assertIn("不是 SQLite", info.message)

    def test_reads_value_by_rowid(self) -> None:
        """检查能按 rowid 读到字段值，并返回空。"""
        self.assertEqual(read_value(self.database, "player", "gold", "rowid", "1"), 100)
        self.assertEqual(read_value(self.database, "player", "name", "rowid", "1"), "小明")

    def test_updates_value(self) -> None:
        """检查更新后能读回新值，并返回空。"""
        update_value(self.database, "player", "gold", "rowid", "1", 999)
        self.assertEqual(read_value(self.database, "player", "gold", "rowid", "1"), 999)

    def test_missing_row_is_rejected(self) -> None:
        """检查键值不存在时拒绝更新，并返回空。"""
        with self.assertRaises(SqliteError):
            update_value(self.database, "player", "gold", "rowid", "42", 1)

    def test_missing_column_is_rejected(self) -> None:
        """检查字段不存在时给出可读错误，并返回空。"""
        with self.assertRaises(SqliteError):
            read_value(self.database, "player", "diamond", "rowid", "1")

    def test_blob_value_is_rejected(self) -> None:
        """检查二进制字段拒绝读取，并返回空。"""
        with self.assertRaises(SqliteError):
            read_value(self.database, "player", "blob", "rowid", "1")

    def test_backup_copies_file(self) -> None:
        """检查备份会生成一个完整副本，并返回空。"""
        target = self.root / "备份" / "save.db"
        result = backup_database(self.database, target)
        self.assertEqual(result, target)
        self.assertTrue(target.exists())
        self.assertEqual(target.read_bytes(), self.database.read_bytes())


class SqliteServiceTest(unittest.TestCase):
    """验证通过文件服务读写 SQLite 存档。"""

    def setUp(self) -> None:
        """搭建临时游戏目录、数据库和字段绑定，完成后返回空。"""
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        root = Path(self._temporary.name)
        self.game_directory = root / "game"
        self.game_directory.mkdir()
        self.database = self.game_directory / "save.db"
        create_database(self.database)
        workspace = GameWorkspace(
            name="测试游戏",
            executable_path=self.game_directory / "Game.exe",
            directory=self.game_directory,
        )
        self.service = FileModifierService(workspace, root / "备份")
        self.binding = SqliteFieldBinding(
            relative_path="save.db",
            table="player",
            column="gold",
            value_type=ModifierValueType.INTEGER,
            key_column="rowid",
            key_value="1",
        )

    def test_backup_can_be_read_without_original_wal(self) -> None:
        connection = sqlite3.connect(self.database)
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("UPDATE player SET gold=125")
            connection.commit()
            result = self.service.apply_sqlite_change(self.binding, 500, 125)
            self.assertTrue(result.success)
            self.assertEqual(read_value(result.backup_path, "player", "gold", "rowid", "1"), 125)
            self.assertEqual(self.service.read_sqlite_field(self.binding), 500)
        finally:
            connection.close()

    def test_reads_field_through_service(self) -> None:
        """检查服务能读到数据库字段值，并返回空。"""
        self.assertEqual(self.service.read_sqlite_field(self.binding), 100)

    def test_preview_shows_diff_without_writing(self) -> None:
        """检查预览给出差异且不写库，并返回空。"""
        preview = self.service.preview_sqlite_change(self.binding, 500, 100)
        self.assertEqual(preview.old_value, 100)
        self.assertIn("+ 500", preview.diff_text)
        self.assertEqual(read_value(self.database, "player", "gold", "rowid", "1"), 100)

    def test_apply_writes_backs_up_and_verifies(self) -> None:
        """检查提交后写入成功并生成整库备份，并返回空。"""
        result = self.service.apply_sqlite_change(self.binding, 500, 100)
        self.assertTrue(result.success)
        self.assertIsNotNone(result.backup_path)
        self.assertTrue(result.backup_path.exists())
        self.assertEqual(read_value(self.database, "player", "gold", "rowid", "1"), 500)

    def test_apply_refuses_when_value_changed(self) -> None:
        """检查确认值和数据库不一致时拒绝写入，并返回空。"""
        update_value(self.database, "player", "gold", "rowid", "1", 777)
        result = self.service.apply_sqlite_change(self.binding, 500, 100)
        self.assertFalse(result.success)
        self.assertEqual(read_value(self.database, "player", "gold", "rowid", "1"), 777)

    def test_binding_requires_key_value(self) -> None:
        """检查缺少键值时绑定校验直接失败，并返回空。"""
        binding = SqliteFieldBinding(
            relative_path="save.db",
            table="player",
            column="gold",
            value_type=ModifierValueType.INTEGER,
        )
        with self.assertRaises(ValueError):
            binding.validate()


if __name__ == "__main__":
    unittest.main()
