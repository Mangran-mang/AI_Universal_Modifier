"""桌面窗口的离屏交互冒烟测试。"""

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from universal_modifier.application.services.game_selection_service import GameSelectionService
from universal_modifier.application.services.session_archive_service import GameSessionArchiveService
from universal_modifier.infrastructure.persistence.sessions.session_repository import JsonSessionArchiveRepository
from universal_modifier.infrastructure.config.model_settings import MODEL_PRESETS, ModelSettings, ModelSettingsStore
from universal_modifier.domain.models.game_process import GameProcess
from universal_modifier.domain.models.modifier import (
    ModifierDefinition,
    ModifierField,
    ModifierValueType,
    PersistenceStatus,
)
from universal_modifier.domain.ports.modifier import ModificationResult
from universal_modifier.infrastructure.agent.runtime.game_agent import AgentTurnResult
from universal_modifier.ui.desktop.dialogs.model_dialog import ModelSettingsDialog
from universal_modifier.ui.desktop.dialogs.session_details_dialog import SessionDetailsDialog
from universal_modifier.bootstrap.experience_pack_container import build_experience_pack_service
from universal_modifier.ui.desktop.main_window import MainWindow
from universal_modifier.ui.desktop.panels.chat_panel import HISTORY_PAGE_SIZE, ChatPanel, MessageText
from universal_modifier.ui.desktop.panels.modifier_panel import ModifierPanel, ScalarInput


class EmptyProcessExplorer:
    """提供空进程列表的界面测试浏览器。"""

    def list_processes(self) -> list[GameProcess]:
        """返回固定的空进程列表。"""
        return []


class FakeApiKeyStore:
    """使用内存字典模拟系统凭据存储。"""

    def __init__(self) -> None:
        """创建空密钥字典，初始化后返回空。"""
        self.keys: dict[str, str] = {}

    def load_all(self, preset_ids) -> dict[str, str]:
        """读取测试密钥，并返回匹配的密钥字典。"""
        return {preset_id: self.keys[preset_id] for preset_id in preset_ids if preset_id in self.keys}

    def save_key(self, preset_id: str, api_key: str) -> None:
        """保存测试密钥，完成后返回空。"""
        self.keys[preset_id] = api_key


class FakeApplyService:
    """记录右侧修改器提交值的模拟写入服务。"""

    def __init__(self) -> None:
        """创建空写入记录，初始化后返回空。"""
        self.applied_values: list[dict] = []

    async def apply_modifier(self, modifier_id: str, values, **_kwargs) -> ModificationResult:
        """记录修改值并返回成功结果。"""
        self.applied_values.append(dict(values))
        return ModificationResult(success=True, message="已成功修改并验证 1 个内存地址")


class FakeAgentSession:
    """不访问网络的测试 Agent 会话。"""

    def __init__(self, workspace) -> None:
        """保存测试游戏和模拟写入服务，初始化后返回空。"""
        self.workspace = workspace
        apply_service = FakeApplyService()
        self.toolkit = SimpleNamespace(service=apply_service)
        self.new_run_called = False

    def start_new_run(self) -> tuple[int, int]:
        """模拟清空上一局数据，返回固定清除数量。"""
        self.new_run_called = True
        return 2, 1

    def restore_visible_history(self, messages) -> None:
        """记录从界面恢复的历史消息，完成后返回空。"""
        self.restored_messages = list(messages)

    async def send(
        self,
        user_input: str,
        settings,
        api_key: str,
        on_token=None,
    ) -> AgentTurnResult:
        """返回固定流式回复和修改器，避免测试发起网络请求。"""
        if on_token is not None:
            on_token("已收到，")
            on_token("正在处理。")
        modifier = ModifierDefinition(
            workspace_id=self.workspace.id,
            name=f"{self.workspace.name}金币修改器",
            fields=(
                ModifierField(
                    key="gold",
                    label="金币",
                    value_type=ModifierValueType.INTEGER,
                    minimum=0,
                ),
            ),
        )
        return AgentTurnResult(reply=f"已收到：{user_input}", modifier=modifier)


def fake_agent_factory(workspace) -> FakeAgentSession:
    """创建固定测试 Agent，返回会话对象。"""
    return FakeAgentSession(workspace)


class FakePersistentModifierService:
    """返回一条待验证修改器的持久化服务替身。"""

    def __init__(self, workspace) -> None:
        """根据测试游戏生成待验证修改器，初始化后返回空。"""
        self.modifier = ModifierDefinition(
            workspace_id=workspace.id,
            name="持久金币修改器",
            fields=(
                ModifierField(
                    key="gold",
                    label="金币",
                    value_type=ModifierValueType.INTEGER,
                ),
            ),
            process_created_at=1000.0,
            executable_sha256="a" * 64,
            persistence_status=PersistenceStatus.CANDIDATE,
            origin_process_key="4321|1000|aaaa|game.exe",
        )

    def list_modifiers(self):
        """返回固定的待验证修改器列表。"""
        return [self.modifier]

    def game_status(self):
        """返回游戏未运行的固定状态。"""
        return SimpleNamespace(
            running=False,
            executable_sha256="",
        )


def fake_persistent_service_factory(workspace) -> FakePersistentModifierService:
    """创建固定持久化服务替身，返回服务对象。"""
    return FakePersistentModifierService(workspace)


class FakeSessionDetailsDialog:
    """代替真实对话框返回固定的会话名称。"""

    def __init__(self, **_kwargs) -> None:
        """接收主窗口参数并忽略，初始化后返回空。"""

    def exec(self) -> int:
        """模拟用户确认，返回对话框接受状态。"""
        return QDialog.DialogCode.Accepted

    def selected_name(self) -> str:
        """返回固定的自定义会话名称。"""
        return "我的肉鸽存档"


class DesktopSmokeTest(unittest.TestCase):
    """验证主窗口引导和动态修改器控件。"""

    @classmethod
    def setUpClass(cls) -> None:
        """创建共享的离屏 Qt 应用，并返回空。"""
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        """创建临时配置和选择服务，并返回空。"""
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        self.store = ModelSettingsStore(root / "设置.json")
        self.settings = ModelSettings.from_preset(MODEL_PRESETS[0])
        self.api_keys = FakeApiKeyStore()
        self.api_keys.keys[self.settings.preset_id] = "sk-test"
        self.service = GameSelectionService(EmptyProcessExplorer())

    def tearDown(self) -> None:
        """处理 Qt 延迟事件并清理临时目录，完成后返回空。"""
        self.app.processEvents()
        self.temporary_directory.cleanup()

    def wait_for_agent(self, window: MainWindow) -> None:
        """等待后台测试 Agent 完成并处理界面事件，完成后返回空。"""
        worker = window._agent_worker
        if worker is not None:
            worker.wait(5000)
        self.app.processEvents()
        self.app.processEvents()

    def wait_for_apply(self, window: MainWindow) -> None:
        """等待后台修改器写入完成并处理界面事件，完成后返回空。"""
        worker = window._apply_worker
        if worker is not None:
            worker.wait(5000)
        self.app.processEvents()
        self.app.processEvents()

    def test_guided_main_window_flow(self) -> None:
        """检查选游戏和描述目标后的界面状态，并返回空。"""
        window = MainWindow(
            self.store,
            self.service,
            self.settings,
            self.api_keys,
            build_experience_pack_service,
            fake_agent_factory,
        )
        workspace = self.service.select_directory(self.temporary_directory.name)
        window.activate_workspace(workspace)
        window.handle_user_message("我想修改金币")
        self.wait_for_agent(window)
        self.assertEqual(window.current_workspace, workspace)
        self.assertIsNotNone(window.modifier_panel.current_definition)
        self.assertEqual(window.chat_panel.workspace, workspace)
        self.assertEqual(window.workspace_panel.workspace_count(), 1)
        self.assertTrue(window.pack_button.isEnabled())
        window.close()

    def test_missing_api_key_is_explained_without_network(self) -> None:
        """检查缺少 API Key 时给出提示且不会启动 Agent，并返回空。"""
        self.api_keys.keys.clear()
        window = MainWindow(
            self.store,
            self.service,
            self.settings,
            self.api_keys,
            build_experience_pack_service,
            fake_agent_factory,
        )
        workspace = self.service.select_directory(self.temporary_directory.name)
        window.activate_workspace(workspace)
        window.handle_user_message("我想修改金币")
        self.assertIsNone(window._agent_worker)
        self.assertIn("API Key", window.modifier_panel.pending_text.text())
        window.close()

    def test_right_panel_applies_values_asynchronously(self) -> None:
        """检查右侧输入在后台提交到真实应用服务，并返回空。"""
        window = MainWindow(
            self.store,
            self.service,
            self.settings,
            self.api_keys,
            build_experience_pack_service,
            fake_agent_factory,
        )
        workspace = self.service.select_directory(self.temporary_directory.name)
        window.activate_workspace(workspace)
        window.handle_user_message("我想修改金币")
        self.wait_for_agent(window)
        page = window.current_session
        editor = page.modifier_panel.editors["gold"]
        editor.setText("8888")
        page.modifier_panel.emit_values()
        self.wait_for_apply(window)
        apply_service = window._agent_sessions[workspace.id].toolkit.service
        self.assertEqual(apply_service.applied_values, [{"gold": 8888}])
        self.assertTrue(page.modifier_panel.apply_button.isEnabled())
        self.assertIn("成功", page.modifier_panel.status_label.text())
        window.close()

    def test_new_run_invalidates_modifier_and_agent_state(self) -> None:
        """检查点击新对局后清空修改器和旧扫描上下文，并返回空。"""
        window = MainWindow(
            self.store,
            self.service,
            self.settings,
            self.api_keys,
            build_experience_pack_service,
            fake_agent_factory,
        )
        workspace = self.service.select_directory(self.temporary_directory.name)
        window.activate_workspace(workspace)
        window.handle_user_message("我想修改金币")
        self.wait_for_agent(window)
        page = window.current_session
        self.assertIsNotNone(page.modifier_panel.current_definition)
        page.chat_panel.new_run_button.click()
        self.app.processEvents()
        self.assertIsNone(page.modifier_panel.current_definition)
        self.assertTrue(window._agent_sessions[workspace.id].new_run_called)
        self.assertIn("新对局", window.status_label.text())
        window.close()

    def test_restores_game_sessions_after_restart(self) -> None:
        """检查重新创建窗口后恢复游戏和聊天记录，并返回空。"""
        archive = GameSessionArchiveService(
            JsonSessionArchiveRepository(Path(self.temporary_directory.name) / "会话数据")
        )
        first_window = MainWindow(
            self.store,
            self.service,
            self.settings,
            self.api_keys,
            build_experience_pack_service,
            fake_agent_factory,
            session_archive=archive,
        )
        workspace = self.service.select_directory(self.temporary_directory.name)
        first_window.activate_workspace(workspace)
        first_window.chat_panel.add_message("我想修改金币", is_user=True)
        first_window.handle_user_message("我想修改金币")
        self.wait_for_agent(first_window)
        first_window.close()

        second_window = MainWindow(
            self.store,
            self.service,
            self.settings,
            self.api_keys,
            build_experience_pack_service,
            fake_agent_factory,
            session_archive=archive,
        )
        self.assertEqual(second_window.workspace_panel.workspace_count(), 1)
        self.assertIsNotNone(second_window.current_session)
        self.assertIsNone(second_window.current_workspace.process_id)
        texts = [text for text, _is_user in second_window.chat_panel.history_snapshot()]
        self.assertIn("我想修改金币", texts)
        second_window.chat_panel.input.setPlainText("现在有 500")
        second_window.chat_panel.send_current_message()
        self.wait_for_agent(second_window)
        session = second_window._agent_sessions[workspace.id]
        self.assertEqual(session.restored_messages, [
            ("我想修改金币", True),
            ("已收到：我想修改金币", False),
        ])
        second_window.chat_panel.reset_memory_button.click()
        self.assertEqual(session.restored_messages, [])
        second_window.close()
        saved = archive.load_sessions()[0]
        self.assertEqual(archive.context_from_saved(saved), ())
        self.assertIn("现在有 500", [message.content for message in saved.messages])

    def test_chat_scrolls_to_latest_after_restore_and_stream_layout(self) -> None:
        panel = ChatPanel()
        self.addCleanup(panel.close)
        panel.resize(480, 520)
        messages = [(f"第 {index} 条消息" * 12, index % 2 == 0) for index in range(52)]
        panel.restore_messages(messages)
        panel.show()
        QTest.qWait(30)
        bar = panel.scroll_area.verticalScrollBar()
        self.assertGreater(bar.maximum(), 0)
        self.assertEqual(bar.value(), bar.maximum())
        self.assertEqual(panel.messages_layout.count(), HISTORY_PAGE_SIZE + 1)
        latest = panel.messages_layout.itemAt(HISTORY_PAGE_SIZE - 1).widget()
        latest_bottom = latest.geometry().bottom() - bar.value()
        self.assertGreater(latest_bottom, 0)
        self.assertLess(latest_bottom, panel.scroll_area.viewport().height())

        panel.older_messages_button.click()
        QTest.qWait(30)
        self.assertEqual(bar.value(), 0)
        self.assertEqual(panel.messages_layout.count(), HISTORY_PAGE_SIZE * 2 + 1)
        self.assertEqual(panel.history_snapshot(), messages)

        panel.add_message("最新问题", is_user=True)
        panel.append_stream("回复内容\n" * 35)
        QTest.qWait(100)
        self.assertEqual(bar.value(), bar.maximum())
        panel.finish_stream("最终回复")
        QTest.qWait(30)
        self.assertEqual(bar.value(), bar.maximum())
        self.assertEqual(panel.history_snapshot()[-1], ("最终回复", False))

        long_text = "x" * 900
        panel.add_message(long_text, is_user=True)
        QTest.qWait(30)
        body = panel.messages_layout.itemAt(panel.messages_layout.count() - 2).widget()
        content = body.findChild(MessageText)
        self.assertEqual(content.toPlainText(), long_text)
        self.assertGreater(content.height(), content.fontMetrics().height() * 2)
        self.assertEqual(bar.value(), bar.maximum())

    def test_games_have_independent_sessions(self) -> None:
        """检查不同游戏对话隔离且同一游戏不重复建会话，并返回空。"""
        root = Path(self.temporary_directory.name)
        game_one = root / "游戏一"
        game_two = root / "游戏二"
        game_one.mkdir()
        game_two.mkdir()
        window = MainWindow(
            self.store,
            self.service,
            self.settings,
            self.api_keys,
            build_experience_pack_service,
            fake_agent_factory,
        )

        first_workspace = self.service.select_directory(game_one)
        window.activate_workspace(first_workspace)
        window.handle_user_message("我想修改金币")
        self.wait_for_agent(window)
        first_page = window.current_session
        self.assertIsNotNone(first_page)

        second_workspace = self.service.select_directory(game_two)
        window.activate_workspace(second_workspace)
        window.handle_user_message("我想修改钻石")
        self.wait_for_agent(window)
        second_page = window.current_session
        self.assertIsNot(second_page, first_page)
        self.assertIsNotNone(first_page.modifier_panel.current_definition)
        self.assertIsNotNone(second_page.modifier_panel.current_definition)
        self.assertEqual(first_page.modifier_panel.current_definition.workspace_id, first_workspace.id)
        self.assertEqual(second_page.modifier_panel.current_definition.workspace_id, second_workspace.id)
        self.assertEqual(window.workspace_panel.workspace_count(), 2)

        window.activate_workspace(first_workspace)
        self.assertIs(window.current_session, first_page)
        duplicate_workspace = self.service.select_directory(game_one)
        window.activate_workspace(duplicate_workspace)
        self.assertIs(window.current_session, first_page)
        self.assertEqual(window.workspace_panel.workspace_count(), 2)
        window.close()

    def test_restores_modifier_and_validation_hint_without_ai_turn(self) -> None:
        """检查启动会话即可恢复持久修改器和等待验证提示。"""
        window = MainWindow(
            self.store,
            self.service,
            self.settings,
            self.api_keys,
            build_experience_pack_service,
            fake_agent_factory,
            modifier_service_factory=fake_persistent_service_factory,
        )
        workspace = self.service.select_directory(self.temporary_directory.name)
        window.activate_workspace(workspace)
        panel = window.modifier_panel
        self.assertIsNotNone(panel.current_definition)
        self.assertIn("等待重启验证", panel.persistence_badge.text())
        self.assertFalse(panel.validate_button.isHidden())
        self.assertEqual(panel.validate_button.text(), "重启后验证并恢复")
        self.assertNotIn("地址", panel.persistence_badge.text())
        window.close()

    def test_model_dialog_uses_model_name_and_allows_skip(self) -> None:
        """检查模型名直接展示且密钥可跳过，并返回空。"""
        dialog = ModelSettingsDialog(api_keys={"deepseek-flash": "sk-测试密钥"})
        model_names = [dialog.model_combo.itemText(index) for index in range(dialog.model_combo.count())]
        self.assertEqual(model_names[0], "deepseek-flash")
        self.assertIn("deepseek-v4-flash", model_names)
        self.assertIn("deepseek-v4-pro", model_names)
        self.assertEqual(dialog.api_key_input.text(), "sk-测试密钥")
        self.assertFalse(dialog.api_key_was_skipped())
        dialog.skip_api_key()
        self.assertTrue(dialog.api_key_was_skipped())
        dialog.close()

        empty_dialog = ModelSettingsDialog()
        empty_dialog.accept_settings()
        self.assertTrue(empty_dialog.key_error.text())
        empty_dialog.skip_api_key()
        self.assertTrue(empty_dialog.api_key_was_skipped())
        empty_dialog.close()

    def test_custom_model_url_and_identifier(self) -> None:
        """检查自定义模型可填写名称和 URL，并返回空。"""
        dialog = ModelSettingsDialog()
        custom_index = next(
            index
            for index in range(dialog.model_combo.count())
            if dialog.model_combo.itemText(index) == "自定义模型"
        )
        dialog.model_combo.setCurrentIndex(custom_index)
        self.assertFalse(dialog.model_id_input.isReadOnly())
        dialog.model_id_input.setText("my-local-model")
        dialog.base_url_input.setText("http://127.0.0.1:8000/v1")
        dialog.api_key_input.setText("sk-local")
        settings = dialog.selected_settings()
        self.assertEqual(settings.model_name, "my-local-model")
        self.assertEqual(settings.base_url, "http://127.0.0.1:8000/v1")
        dialog.accept_settings()
        self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted)
        dialog.close()

    def test_session_dialog_only_asks_for_name(self) -> None:
        """检查添加游戏时不再询问肉鸽类型，并返回空。"""
        dialog = SessionDetailsDialog(default_name="Darkest Dungeon II.exe")
        self.assertFalse(hasattr(dialog, "roguelike_checkbox"))
        self.assertEqual(dialog.selected_name(), "Darkest Dungeon II.exe")
        dialog.close()

    def test_custom_session_name_running_tip_and_rename(self) -> None:
        """检查新建命名、全局运行提示和重命名同步，并返回空。"""
        window = MainWindow(
            self.store,
            self.service,
            self.settings,
            self.api_keys,
            build_experience_pack_service,
            fake_agent_factory,
        )
        workspace = self.service.select_directory(self.temporary_directory.name)
        with patch(
            "universal_modifier.ui.desktop.main_window.SessionDetailsDialog",
            FakeSessionDetailsDialog,
        ):
            window.add_game_workspace(workspace)
        self.assertEqual(window.current_workspace.name, "我的肉鸽存档")
        self.assertFalse(window.chat_panel.game_tip.isHidden())
        self.assertIn("局内货币数据", window.chat_panel.game_tip.text())
        self.assertIn("我开了新一局", window.chat_panel.new_run_button.text())

        with patch(
            "universal_modifier.ui.desktop.main_window.SessionDetailsDialog",
            FakeSessionDetailsDialog,
        ):
            window.rename_session(workspace.id)
        self.assertEqual(window.current_workspace.name, "我的肉鸽存档")
        self.assertIn("我的肉鸽存档", window.workspace_panel.session_list.item(0).text())
        window.close()

    def test_dynamic_modifier_values(self) -> None:
        """检查单项按钮只提交对应字段、空白值被拒绝，并返回空。"""
        panel = ModifierPanel()
        definition = ModifierDefinition(
            workspace_id="工作区-1",
            name="测试修改器",
            fields=(
                ModifierField(
                    key="gold",
                    label="金币",
                    value_type=ModifierValueType.INTEGER,
                    minimum=0,
                ),
                ModifierField(
                    key="diamond",
                    label="钻石",
                    value_type=ModifierValueType.INTEGER,
                    minimum=0,
                ),
            ),
        )
        submitted: list[dict] = []
        panel.apply_requested.connect(submitted.append)
        panel.show_definition(definition)
        editor = panel.editors["gold"]
        self.assertIsInstance(editor, ScalarInput)
        self.assertEqual(editor.text(), "")
        with self.assertRaises(ValueError):
            panel.collect_values()
        editor.setText("9999")
        panel.field_buttons["gold"].click()
        self.assertEqual(submitted, [{"gold": 9999}])
        panel.close()


if __name__ == "__main__":
    unittest.main()
