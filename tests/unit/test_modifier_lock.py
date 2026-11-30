"""修改器面板锁定开关的单元测试。"""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from universal_modifier.ui.desktop.panels.modifier_panel import ModifierPanel  # noqa: E402


class ModifierLockTest(unittest.TestCase):
    """验证锁定按钮的状态与信号。"""

    @classmethod
    def setUpClass(cls) -> None:
        """创建离屏应用实例，完成后返回空。"""
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        """创建面板并记录收到的锁定信号，初始化后返回空。"""
        self.panel = ModifierPanel()
        self.received: list[bool] = []
        self.panel.lock_changed.connect(self.received.append)

    def tearDown(self) -> None:
        """销毁面板，完成后返回空。"""
        self.panel.deleteLater()
        self.app.processEvents()

    def test_default_is_unlocked(self) -> None:
        """检查默认未锁定，并返回空。"""
        self.assertFalse(self.panel.is_locked)
        self.assertEqual(self.panel.lock_button.text(), "锁定这些数值")

    def test_toggle_emits_and_updates_text(self) -> None:
        """检查勾选后发出信号并改变文案，并返回空。"""
        self.panel.lock_button.setChecked(True)
        self.assertTrue(self.panel.is_locked)
        self.assertEqual(self.received, [True])
        self.assertIn("锁定中", self.panel.lock_button.text())

    def test_unlock_emits_false(self) -> None:
        """检查 unlock 会取消锁定并通知界面，并返回空。"""
        self.panel.lock_button.setChecked(True)
        self.received.clear()
        self.panel.unlock()
        self.assertFalse(self.panel.is_locked)
        self.assertEqual(self.received, [False])

    def test_unlock_when_already_unlocked_does_nothing(self) -> None:
        """检查未锁定时 unlock 不重复发信号，并返回空。"""
        self.panel.unlock()
        self.assertEqual(self.received, [])

    def test_lock_stays_enabled_while_busy(self) -> None:
        """检查写入过程中锁定按钮仍可点击，方便随时取消，并返回空。"""
        self.panel.set_apply_busy(True)
        self.assertTrue(self.panel.lock_button.isEnabled())
        self.assertFalse(self.panel.apply_button.isEnabled())


if __name__ == "__main__":
    unittest.main()
