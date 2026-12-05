"""经验包管理对话框的离屏交互测试。"""

import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMessageBox

from universal_modifier.domain.models.experience_pack import ExperiencePackSummary
from universal_modifier.infrastructure.persistence.experiences.verified_lessons import verified_lessons
from universal_modifier.ui.desktop.dialogs.experience_pack_dialog import ExperiencePackDialog


class FakePackService:
    """使用内存摘要模拟经验包服务。"""

    def __init__(self) -> None:
        """创建一个默认停用的经验包，初始化后返回空。"""
        self.packs = [
            ExperiencePackSummary(
                pack_id="pack-1",
                name="星露谷金币经验",
                author="测试作者",
                game_name="星露谷物语",
                lesson_count=3,
                enabled=False,
                file_name="测试作者_20261102.json",
            )
        ]
        self.directory = Path(tempfile.gettempdir()) / "经验包测试"

    def local_lessons(self):
        return verified_lessons(self.directory)

    def list_packs(self) -> list[ExperiencePackSummary]:
        """返回当前模拟经验包列表。"""
        return list(self.packs)

    def set_enabled(self, pack_id: str, enabled: bool) -> None:
        """更新模拟经验包启用状态，完成后返回空。"""
        self.packs = [
            replace(pack, enabled=enabled) if pack.pack_id == pack_id else pack
            for pack in self.packs
        ]

    def import_pack(self, source_path: str) -> Path:
        """模拟导入并返回目标路径。"""
        return self.directory / Path(source_path).name

    def pack_directory(self) -> Path:
        """返回模拟经验包目录。"""
        return self.directory


class ExperiencePackDialogTest(unittest.TestCase):
    """验证列表展示和用户确认后的启用操作。"""

    @classmethod
    def setUpClass(cls) -> None:
        """创建共享离屏 Qt 应用，并返回空。"""
        cls.app = QApplication.instance() or QApplication([])

    def wait_for_loading(self, dialog: ExperiencePackDialog) -> None:
        """等待经验包后台加载完成并处理界面事件，完成后返回空。"""
        worker = dialog._load_worker
        if worker is not None:
            worker.wait(3000)
        self.app.processEvents()
        self.app.processEvents()

    def test_requires_confirmation_before_enabling(self) -> None:
        """检查取消确认不会启用、确认后才启用，并返回空。"""
        service = FakePackService()
        dialog = ExperiencePackDialog(service, "星露谷物语")
        self.wait_for_loading(dialog)
        self.assertEqual(dialog.tabs.currentWidget(), dialog.lesson_reader)
        self.assertIn("受控购买", dialog.lesson_reader.toPlainText())
        dialog.tabs.setCurrentIndex(1)
        self.assertEqual(dialog.pack_list.count(), 1)
        self.assertIn("未启用", dialog.pack_list.item(0).text())
        self.assertIn("启用", dialog.toggle_button.text())

        with patch.object(
            QMessageBox,
            "question",
            return_value=QMessageBox.StandardButton.No,
        ):
            dialog.toggle_selected_pack()
        self.assertFalse(service.packs[0].enabled)

        with patch.object(
            QMessageBox,
            "question",
            return_value=QMessageBox.StandardButton.Yes,
        ):
            dialog.toggle_selected_pack()
        self.wait_for_loading(dialog)
        self.assertTrue(service.packs[0].enabled)
        self.assertIn("已启用", dialog.pack_list.item(0).text())
        dialog.close()


if __name__ == "__main__":
    unittest.main()
