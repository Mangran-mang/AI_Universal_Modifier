"""只用临时存档验证备份、完整性校验和撤销恢复。"""

import sqlite3
import tempfile
import unittest
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from universal_modifier.application.services.file_modifier_service import FileModifierService
from universal_modifier.domain.models.file_target import FileFieldBinding, FileFormat
from universal_modifier.domain.models.modifier import ModifierValueType
from universal_modifier.domain.models.sqlite_target import SqliteFieldBinding
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.persistence.audit.jsonl_write_audit import JsonlWriteAuditLog


class BackupRestoreTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        game = root / "game"
        game.mkdir()
        self.save = game / "save.ini"
        self.save.write_bytes(b"gold=10\n")
        self.log = JsonlWriteAuditLog(root / "audit.jsonl")
        # 用同一目录的另一种写法，确保写入和恢复使用一致的规范路径。
        backup_directory = game / ".." / "backups"
        self.files = FileModifierService(GameWorkspace("demo", None, game), backup_directory, self.log)
        binding = FileFieldBinding(FileFormat.INI, self.save.name, ("gold",), ModifierValueType.INTEGER)
        self.files.apply(binding, 100, 10)
        self.entry = self.log.read_recent(files_only=True)[0]

    def test_restore_can_itself_be_undone(self):
        backup = Path(self.entry.backup_path)
        self.assertEqual(backup, backup.resolve())
        before = self.files.restore_backup(self.entry, lambda: None)
        self.assertEqual(before.read_bytes(), b"gold=100\n")
        self.assertEqual(self.save.read_bytes(), b"gold=10\n")
        self.files.restore_backup(self.log.read_recent()[0], lambda: None)
        self.assertEqual(self.save.read_bytes(), b"gold=100\n")

    def test_foreign_or_legacy_backup_is_view_only(self):
        for entry in (
            replace(self.entry, workspace_id="another"),
            replace(self.entry, backup_digest=""),
            replace(self.entry, backup_path=str(self.save)),
            replace(self.entry, target_path=str(self.save.parent.parent / "save.ini")),
        ):
            with self.assertRaises(ValueError):
                self.files.restore_backup(entry, lambda: None)
        self.assertEqual(self.save.read_bytes(), b"gold=100\n")

    def test_corrupt_backup_keeps_current_file(self):
        Path(self.entry.backup_path).write_bytes(b"gold=2")
        with self.assertRaisesRegex(ValueError, "备份内容"):
            self.files.restore_backup(self.entry, lambda: None)
        self.assertEqual(self.save.read_bytes(), b"gold=100\n")

    def test_new_progress_after_confirmation_is_preserved(self):
        checks = []
        def ensure_closed():
            if checks:
                self.save.write_bytes(b"gold=999")
            checks.append(True)
        with self.assertRaisesRegex(ValueError, "新进度"):
            self.files.restore_backup(self.entry, ensure_closed)
        self.assertEqual(self.save.read_bytes(), b"gold=999")

    def test_database_restore_refuses_sidecars(self):
        db = self.save.with_name("slot.db")
        with closing(sqlite3.connect(db)) as conn:
            conn.executescript("CREATE TABLE player(gold INTEGER); INSERT INTO player VALUES(10);")
        binding = SqliteFieldBinding(relative_path=db.name, table="player", column="gold",
                                     key_column="rowid", key_value="1", value_type=ModifierValueType.INTEGER)
        self.files.apply_sqlite_change(binding, 20, 10)
        entry = self.log.read_recent()[0]
        sidecar = Path(str(db) + "-wal")
        sidecar.touch()
        with self.assertRaisesRegex(ValueError, "事务文件"):
            self.files.restore_backup(entry, lambda: None)
        sidecar.unlink()
        self.files.restore_backup(entry, lambda: None)
        self.assertEqual(self.files.read_sqlite_field(binding), 10)
