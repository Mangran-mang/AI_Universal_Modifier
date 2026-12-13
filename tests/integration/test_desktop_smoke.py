"""桌面窗口的离屏交互冒烟测试。"""

import os
import sqlite3
import time
import tempfile
import unittest
from dataclasses import replace
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QInputMethodEvent
from PySide6.QtTest import QTest
from shiboken6 import isValid
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPushButton

from universal_modifier.application.services.game_selection_service import GameSelectionService
from universal_modifier.application.services.session_archive_service import GameSessionArchiveService
from universal_modifier.infrastructure.persistence.sessions.session_repository import JsonSessionArchiveRepository
from universal_modifier.infrastructure.config.model_settings import MODEL_PRESETS, ModelSettings, ModelSettingsStore
from universal_modifier.domain.models.game_process import GameProcess
from universal_modifier.domain.models.conversation import MessageRole
from universal_modifier.domain.models.session_archive import SessionMessage
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.config.paths import resource_path
from universal_modifier.domain.models.modifier import (
    EffectStatus,
    ModifierDefinition,
    ModifierField,
    ModifierValueType,
    PersistenceStatus,
)
from universal_modifier.domain.ports.modifier import ModificationResult, ModifierValidationResult
from universal_modifier.infrastructure.agent.runtime.game_agent import AgentTurnResult
from universal_modifier.infrastructure.game.mods.meme_mayhem_gold import MOD_FOLDER, install_gold_mod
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
        self.reviews: list[tuple[str, str, bool]] = []

    async def apply_modifier(self, modifier_id: str, values, **_kwargs) -> ModificationResult:
        """记录修改值并返回成功结果。"""
        self.applied_values.append(dict(values))
        return ModificationResult(success=True, message="已写入并读回", effect_check_id="test-review")

    def record_modifier_effect(self, modifier_id, check_id, effective) -> ModifierValidationResult:
        self.reviews.append((modifier_id, check_id, effective))
        updated = replace(self.definition, effect_status=EffectStatus.CONFIRMED)
        return ModifierValidationResult(effective, "已确认游戏内生效", updated)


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

    def reset_dialogue(self) -> None:
        self.restore_visible_history(())

    def restore_visible_history(self, messages) -> None:
        """记录从界面恢复的历史消息，完成后返回空。"""
        self.restored_messages = list(messages)

    async def send(
        self,
        user_input: str,
        settings,
        api_key: str,
        on_token=None,
        turn_context=None,
        activity_callback=None,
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
        self.toolkit.service.definition = modifier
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

    def test_backup_dialog_confirms_then_restores_and_refreshes(self) -> None:
        from universal_modifier.bootstrap.tool_container import build_modifier_service
        from universal_modifier.application.services.write_confirmation import write_confirmation
        from universal_modifier.infrastructure.persistence.audit.jsonl_write_audit import JsonlWriteAuditLog
        from universal_modifier.ui.desktop.dialogs.backup_dialog import BackupDialog
        root = Path(self.temporary_directory.name)
        game = root / "game"
        game.mkdir()
        workspace = self.service.select_directory(game)
        data = root / "data"
        service = build_modifier_service(workspace, data)
        save = game / "state.ini"
        save.write_bytes(b"coins=30\n")
        with write_confirmation(lambda preview: True):
            service.apply_file_change(save.name, "ini", "coins", "40", "30")
        log = JsonlWriteAuditLog(data / "日志" / "写入审计.jsonl")
        dialog = BackupDialog(workspace, log.read_recent, service.restore_file_backup)
        self.addCleanup(dialog.close)
        self.assertEqual(dialog.history.count(), 1)
        with patch("universal_modifier.ui.desktop.dialogs.backup_dialog.confirm_write", return_value=False) as ask:
            dialog.restore_button.click()
            self.assertEqual(save.read_bytes(), b"coins=40\n")
            ask.return_value = True
            dialog.restore_button.click()
            self.assertFalse(dialog.restore_button.isEnabled())
            deadline = time.monotonic() + 5
            while dialog._future is not None and time.monotonic() < deadline:
                self.app.processEvents()
                time.sleep(0.01)
        self.assertIn("已恢复并校验", dialog.status.text())
        self.assertEqual(dialog.history.count(), 2)
        self.assertEqual(save.read_bytes(), b"coins=30\n")

    def test_modifier_library_select_rename_delete_and_reopen(self) -> None:
        from universal_modifier.bootstrap.tool_container import build_modifier_service
        from PySide6.QtWidgets import QMessageBox
        root = Path(self.temporary_directory.name)
        game = root / "game"
        game.mkdir()
        workspace = self.service.select_directory(game)
        factory = lambda ws: build_modifier_service(ws, root / "data")
        service = factory(workspace)
        first = FakePersistentModifierService(workspace).modifier
        second = replace(first, id="second", name="另一项")
        for item in (first, second):
            service._modifiers.save(item)
        window = MainWindow(self.store, self.service, self.settings, self.api_keys,
                            build_experience_pack_service, fake_agent_factory,
                            modifier_service_factory=factory)
        self.addCleanup(window.close)
        window.activate_workspace(workspace)
        panel = window.modifier_panel
        self.assertEqual(panel.selector.count(), 2)
        panel.editors["gold"].setText("333")
        panel.selector.activated.emit(panel.selector.findData(second.id))
        self.assertEqual(panel.current_definition.id, second.id)
        self.assertEqual(panel.editors["gold"].text(), "")
        with patch("universal_modifier.ui.desktop.main_window.QInputDialog.getText", return_value=("改名", True)):
            panel.rename_action.trigger()
        self.assertEqual(panel.selector.currentText(), "改名")
        panel.selector.activated.emit(panel.selector.findData(first.id))
        self.assertEqual(panel.editors["gold"].text(), "333")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            panel.delete_action.trigger()
        self.assertEqual(panel.selector.count(), 2)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            panel.delete_action.trigger()
        self.assertEqual(panel.selector.count(), 1)
        self.assertEqual(panel.current_definition.id, second.id)
        reopened = factory(replace(workspace, name="新的会话名"))
        self.assertEqual([i.name for i in reopened.list_modifiers()], ["改名"])

    def test_switching_workspaces_releases_lock(self) -> None:
        root = Path(self.temporary_directory.name)
        (root / "other").mkdir()
        window = MainWindow(self.store, self.service, self.settings, self.api_keys,
                            build_experience_pack_service, fake_agent_factory)
        self.addCleanup(window.close)
        first = self.service.select_directory(root)
        window.activate_workspace(first)
        window.handle_user_message("修改金币")
        self.wait_for_agent(window)
        panel = window.modifier_panel
        panel.show_definition(replace(panel.current_definition, effect_status=EffectStatus.CONFIRMED))
        panel.lock_button.click()
        self.assertTrue(window._lock_timer.isActive())
        window.activate_workspace(self.service.select_directory(root / "other"))
        window.activate_workspace(first)
        self.assertFalse(panel.is_locked)
        self.assertFalse(window._lock_timer.isActive())

    def test_confirmation_dialog_requires_deliberate_acceptance(self) -> None:
        from PySide6.QtCore import QTimer, Qt
        from universal_modifier.application.services.write_confirmation import WritePreview
        from universal_modifier.ui.desktop.dialogs.write_confirmation_dialog import confirm_write

        parent = QDialog()
        self.addCleanup(parent.close)
        preview = WritePreview("Test", "修改存档", Path("test.ini"), "100 → 200")
        for key in (Qt.Key.Key_Escape, Qt.Key.Key_Return):
            QTimer.singleShot(0, lambda: QTest.keyClick(self.app.activeModalWidget(), key))
            self.assertFalse(confirm_write(parent, preview))
        QTimer.singleShot(0, lambda: self.app.activeModalWidget().accept())
        self.assertTrue(confirm_write(parent, preview))

    def test_persistent_request_reopens_single_mode_choice(self):
        from PySide6.QtCore import QTimer

        window = MainWindow(self.store, self.service, self.settings, self.api_keys,
                            build_experience_pack_service, fake_agent_factory)
        self.addCleanup(window.close)
        window.activate_workspace(self.service.select_directory(self.temporary_directory.name))
        page = window.current_session
        page.modification_intent = "single"
        self.assertEqual(window._ensure_modification_intent(page, "现在是 100"), "single")
        QTimer.singleShot(0, lambda: self.app.activeModalWidget().reject())
        self.assertIsNone(window._ensure_modification_intent(page, "我想做持久化修改器"))
        self.assertEqual(page.modification_intent, "single")

        def choose_persistent():
            buttons = self.app.activeModalWidget().buttons()
            next(button for button in buttons if button.text() == "做成持久修改器").click()

        QTimer.singleShot(0, choose_persistent)
        self.assertEqual(window._ensure_modification_intent(page, "我想做持久化修改器"), "persistent")
        self.assertEqual(page.modification_intent, "persistent")

    def test_desktop_write_approval_round_trip(self) -> None:
        from universal_modifier.bootstrap.tool_container import build_game_toolkit
        from universal_modifier.infrastructure.agent.runtime.game_agent import GameAgentSession
        from langchain_core.messages import AIMessage

        root = Path(self.temporary_directory.name)
        game = root / "game"
        game.mkdir()
        save = game / "test.ini"
        workspace = self.service.select_directory(game)
        toolkit = build_game_toolkit(workspace, root / "test-data")
        change = next(tool for tool in toolkit.tools if tool.name == "apply_file_change")
        replies = []

        class OfflineAgent:
            async def ainvoke(self, payload, config):
                result = await change.ainvoke(dict(
                    relative_path="test.ini", file_format="ini", selector="gold",
                    expected_current="100", new_value="200",
                ), config=config)
                replies.append(result)
                return {"messages": [AIMessage(content=result)]}

        session = GameAgentSession(toolkit, agent_builder=lambda *args: OfflineAgent())
        window = MainWindow(self.store, self.service, self.settings, self.api_keys,
                            build_experience_pack_service, lambda _: session)
        self.addCleanup(window.close)
        window.activate_workspace(workspace)
        for mode, approve in (("single", True), ("persistent", False), ("persistent", True)):
            save.write_bytes(b"gold=100\n")
            window.current_session.modification_intent = mode
            with patch("universal_modifier.ui.desktop.main_window.confirm_write", return_value=approve) as prompt:
                window.handle_user_message("把金币改成 200")
                deadline = time.monotonic() + 5
                while window._agent_worker is not None and time.monotonic() < deadline:
                    self.app.processEvents()
                    time.sleep(0.01)
                self.assertIsNone(window._agent_worker, (mode, approve, replies, prompt.call_count))
                self.assertIn("金币 → 200", window.chat_panel.game_tip.text())
                activity = window.chat_panel.activity
                self.assertEqual(activity.steps.count(), 1)
                step = activity.steps.item(0).text()
                self.assertIn("test.ini", step)
                self.assertNotIn(str(root), step)
                self.assertNotIn("gold", step)
                self.assertEqual("完成" in step, approve and mode == "persistent")
                self.assertFalse(activity.header.timer.isActive())
                self.assertEqual(prompt.call_count, int(mode == "persistent"))
                if prompt.called:
                    preview = prompt.call_args.args[1]
                    self.assertEqual(preview.path, save.resolve())
                    self.assertIn("100 → 200", preview.detail)
                applied = approve and mode == "persistent"
                self.assertEqual(save.read_bytes(), b"gold=200\n" if applied else b"gold=100\n")
                self.assertEqual(replies[-1].startswith("状态：ok"), applied)

    def test_scan_resume_hint_reaches_agent_history(self) -> None:
        """检查恢复扫描的提示会进入页面存档和 Agent 历史，而不只是显示在界面。"""

        class ScanAgentSession(FakeAgentSession):
            """带未完成扫描摘要的测试会话。"""

            def __init__(self, workspace) -> None:
                """挂上可读取扫描摘要的测试服务，初始化后返回空。"""
                super().__init__(workspace)
                self.restored_messages: list[tuple[str, bool]] = []
                self.toolkit.service.latest_scan_summary = (
                    lambda: "上次的扫描还留着：int32 数值 500，候选 37 个。"
                )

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
        page = window.current_session
        session = ScanAgentSession(workspace)

        window._append_resume_hint(page, session)

        self.assertTrue(
            any("上次的扫描还留着" in message.content for message in page.context_messages)
        )
        self.assertTrue(
            any("上次的扫描还留着" in text for text, _is_user in session.restored_messages)
        )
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

    def test_meme_mayhem_gold_mod_is_generated_and_updated_without_api_key(self) -> None:
        self.api_keys.keys.clear()
        root = Path(self.temporary_directory.name)
        game = root / "Meme Mayhem"
        app_data = game / "Meme Mayhem_Data"
        app_data.mkdir(parents=True)
        (game / "Meme Mayhem.exe").touch()
        (app_data / "app.info").write_text("Cr3 Studio\nMeme Mayhem\n", encoding="utf-8")
        mods = root / "Mods"
        window = MainWindow(
            self.store,
            self.service,
            self.settings,
            self.api_keys,
            build_experience_pack_service,
            fake_agent_factory,
        )
        self.addCleanup(window.close)
        window.activate_workspace(self.service.select_directory(game))
        panel = window.modifier_panel
        self.assertFalse(panel.gold_mod_card.isHidden())
        trigger = mods / MOD_FOLDER / "additions/scripts/Trigger.lua.txt"

        def install_for_test(directory, amount):
            return install_gold_mod(directory, amount, mods_directory=mods)

        with (
            patch("universal_modifier.ui.desktop.main_window.install_gold_mod", install_for_test),
            patch("universal_modifier.ui.desktop.main_window.confirm_write", return_value=False) as confirm,
        ):
            panel.gold_mod_action.trigger()
            self.assertFalse(trigger.exists())
            confirm.return_value = True
            panel.gold_mod_amount.setValue(6789)
            panel.gold_mod_action.trigger()
            self.assertIn("local gold_target = 6789", trigger.read_text(encoding="utf-8"))
            self.assertIn("玩MOD", panel.gold_mod_help.text())
            panel.gold_mod_amount.setValue(2345)
            panel.gold_mod_action.trigger()
            self.assertIn("local gold_target = 2345", trigger.read_text(encoding="utf-8"))
            self.assertIsNone(window._agent_worker)

    def test_compare_local_run_with_changed_database_and_unchanged_file(self) -> None:
        root = Path(self.temporary_directory.name)
        game = root / "Meme Mayhem"
        app_data = game / "Meme Mayhem_Data"
        app_data.mkdir(parents=True)
        (app_data / "app.info").write_text("Cr3 Studio\nMeme Mayhem", encoding="utf-8")
        (game / "Meme Mayhem.exe").touch()
        window = MainWindow(
            self.store, self.service, self.settings, self.api_keys,
            build_experience_pack_service, fake_agent_factory,
        )
        self.addCleanup(window.close)
        window.activate_workspace(self.service.select_directory(game))
        action = window.chat_panel.save_compare_action
        self.assertTrue(action.isVisible())
        with patch("universal_modifier.ui.desktop.main_window.user_data_directory", return_value=root):
            action.trigger()
            self.assertIsNone(window.current_session.save_baseline)
            (root / "save.dat").write_bytes(b"original")
            with closing(sqlite3.connect(root / "database.dat")) as db:
                db.execute("CREATE TABLE FileData(Name TEXT PRIMARY KEY, Data BLOB)")
                db.execute("INSERT INTO FileData VALUES ('save.dat', x'01')")
                db.commit()
                action.trigger()
                action.trigger()
                self.assertIn("相同", window.current_session.save_observation)
                db.execute("UPDATE FileData SET Data = x'02'")
                db.commit()
                action.trigger()
        self.assertEqual(window.current_session.save_observation, "database.dat 中的 save.dat 内容有变化")
        self.assertIsNone(window.current_session.save_baseline)
        self.assertIn("记录", action.text())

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
        self.assertIn("检查实际效果", page.modifier_panel.status_label.text())
        self.assertFalse(page.modifier_panel.lock_button.isEnabled())
        confirm = next(
            button for button in page.modifier_panel.effect_check.findChildren(QPushButton)
            if button.text() == "游戏内已生效"
        )
        confirm.click()
        self.assertEqual(apply_service.reviews, [(page.modifier_panel.current_definition.id, "test-review", True)])
        self.assertTrue(page.modifier_panel.lock_button.isEnabled())
        self.assertTrue(page.modifier_panel.effect_check.isHidden())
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

    def _library_window(self, archive):
        window = MainWindow(
            self.store, self.service, self.settings, self.api_keys,
            build_experience_pack_service, fake_agent_factory, session_archive=archive,
        )
        self.addCleanup(window.close)
        return window

    def test_live_animation_uses_a_cached_background_and_reduced_motion(self):
        from universal_modifier.ui.desktop.theme import FRAME_INTERVAL_MS, application_stylesheet, active_palette

        before = self.app.styleSheet()
        original_theme = active_palette().name
        self.addCleanup(self.app.setStyleSheet, before)
        self.addCleanup(application_stylesheet, original_theme)
        self.app.setStyleSheet(application_stylesheet("light"))
        panel = ChatPanel()
        self.addCleanup(panel.close)
        panel.resize(920, 640)
        panel.show()
        panel.set_busy(True)
        QTest.qWait(65)
        live = panel.live
        self.assertEqual(live.timer.timerType(), Qt.TimerType.PreciseTimer)
        self.assertLessEqual(live.timer.interval(), 17)
        self.assertEqual(live.timer.interval(), FRAME_INTERVAL_MS)
        self.assertFalse(live._glass.isNull())
        cached = live._glass.cacheKey()
        QTest.qWait(65)
        self.assertEqual(live._glass.cacheKey(), cached)
        self.app.setStyleSheet(application_stylesheet("dark"))
        panel.refresh_icons()
        QTest.qWait(65)
        self.assertNotEqual(live._glass.cacheKey(), cached)
        panel.motion_action.setChecked(False)
        self.assertEqual(live.timer.interval(), 1000)
        panel.set_busy(False)
        self.assertFalse(live.timer.isActive())
        self.assertTrue(live._glass.isNull())

    def test_narrow_chat_wraps_bubbles_in_the_visible_width(self):
        panel = ChatPanel()
        self.addCleanup(panel.close)
        panel.resize(860, 590)
        panel.show()
        for is_user in (True, False):
            panel.add_message("这是一段很长的测试消息。" * 12, is_user)
        QTest.qWait(40)
        panel.resize(430, 540)
        QTest.qWait(60)
        self.assertLessEqual(panel.message_container.width(), panel.scroll_area.viewport().width())
        for body in panel.message_container.findChildren(MessageText):
            self.assertLessEqual(body.document().size().height(), body.viewport().height() + 1)

    def test_orbit_limit_menu_and_theme_share_appearance_settings(self):
        from universal_modifier.infrastructure.config import theme_store

        path = Path(self.temporary_directory.name) / "appearance.json"
        with patch.object(theme_store, "_theme_path", return_value=path):
            self.assertEqual(theme_store.load_orbit_limit(), 7)
            window = self._library_window(None)
            window.activate_workspace(self.service.select_directory(self.temporary_directory.name))
            live = window.chat_panel.live
            actions = live.orbit_button.menu().actions()
            self.assertTrue(actions[6].isChecked())
            actions[2].trigger()
            self.assertTrue(actions[2].isChecked())
            self.assertIn("3", live.orbit_button.text())
            self.assertTrue(theme_store.save_theme("dark"))
            self.assertEqual(theme_store.load_orbit_limit(), 3)
            actions[-1].trigger()
            self.assertEqual(theme_store.load_theme(), "dark")
            self.assertEqual(theme_store.load_orbit_limit(), 12)
            self.assertFalse(theme_store.save_orbit_limit(0))
            path.write_text('{"orbit_limit":true}', encoding="utf8")
            self.assertEqual(theme_store.load_orbit_limit(), 7)

    def test_live_overlay_sidebar_and_recap(self):
        from universal_modifier.ui.desktop.activity_feed import ActivityFeed
        from uuid import uuid4

        window = self._library_window(None)
        window.activate_workspace(self.service.select_directory(self.temporary_directory.name))
        window.resize(900, 600)
        window.show()
        panel = window.chat_panel
        panel.set_busy(True)
        panel.begin_stream()
        QTest.qWait(55)
        self.assertTrue(window.workspace_panel.isHidden())
        self.assertTrue(panel.live.timer.isActive())
        self.assertTrue(panel.live.isVisible())
        self.assertTrue(panel.stop_button.isVisible())
        self.assertLess(panel.live.geometry().bottom(), panel._composer.y())
        feed = ActivityFeed()
        key = uuid4()
        feed.on_tool_start({"name": "read_file_field"}, "", run_id=key)
        feed.on_tool_end("状态：ok（成功）\n摘要：config.ini 里 price 的当前值是 120", run_id=key)
        panel.activity.consume(feed.drain())
        self.assertIn("120", panel.activity.record(0)[4])
        panel.live.dismiss.click()
        self.assertTrue(window.workspace_panel.isVisible())
        self.assertTrue(panel.activity.isVisible())
        self.assertFalse(panel.live.timer.isActive())
        panel.live_button.click()
        panel.finish_stream("已核对。")
        panel.set_busy(False)
        self.assertTrue(window.workspace_panel.isVisible())
        self.assertFalse(panel.live.isVisible())
        self.assertTrue(panel.live._backdrop.isNull())
        self.assertTrue(panel.live._glass.isNull())
        panel.live_button.click()
        self.assertTrue(panel.live.isVisible())
        self.assertFalse(panel.live.timer.isActive())
        panel.live.dismiss.click()
        window.sidebar_button.click()
        panel.set_busy(True)
        panel.set_busy(False, "已取消")
        self.assertTrue(window.workspace_panel.isHidden())
        window.sidebar_button.click()
        panel.set_busy(True)
        window.sidebar_button.click()
        window.sidebar_button.click()
        panel.set_busy(False)
        self.assertTrue(window.workspace_panel.isHidden())
        panel.auto_live.setChecked(False)
        panel.set_busy(True)
        self.assertFalse(panel.live.isVisible())
        self.assertTrue(panel.activity.isVisible())
        panel.set_busy(False)

    def test_game_library_pages_search_and_lazy_restore(self) -> None:
        root = Path(self.temporary_directory.name)
        archive = GameSessionArchiveService(JsonSessionArchiveRepository(root))
        for i in range(23):
            game = GameWorkspace(f"游戏{i:02d}", None, root / f"Folder-{i:02d}")
            messages = (SessionMessage(MessageRole.USER, f"测试道具{i:02d}价格"),)
            if i == 0:
                messages += (SessionMessage(MessageRole.ASSISTANT, "后续消息"),) * HISTORY_PAGE_SIZE
            archive.save_session(game, messages, ())
        window = self._library_window(archive)
        window.show()
        self.app.processEvents()
        panel = window.workspace_panel
        self.assertEqual(window.session_stack.count(), 2)  # 欢迎页和最近会话
        self.assertEqual(panel.workspace_count(), 23)
        self.assertEqual(panel.session_list.count(), 10)
        initial = window.current_workspace
        panel.next_button.click()
        panel.next_button.click()
        self.assertEqual(panel.session_list.count(), 3)
        self.assertFalse(panel.next_button.isEnabled())
        self.assertFalse(panel.delete_button.isEnabled())
        self.assertIs(window.current_workspace, initial)
        panel.search.setText("不存在")
        self.assertTrue(panel.empty_label.isVisible())
        panel.search.setText("folder-02")
        self.assertEqual(panel.session_list.count(), 1)
        panel.search.setText("游戏1")
        self.assertEqual(panel.session_list.count(), 10)
        panel.search.setText("道具00")
        self.assertIn("道具00", panel.session_list.item(0).text())
        window.sidebar_button.click()
        self.assertTrue(panel.isHidden())
        window.focus_game_search()
        self.assertFalse(panel.isHidden())
        self.assertEqual(panel.search.text(), "道具00")
        QTest.keyClick(panel.search, Qt.Key.Key_Return)
        self.app.processEvents()
        self.assertEqual(window.current_workspace.name, "游戏00")
        self.assertEqual(window.chat_panel._history_start, 0)
        self.assertEqual(window.session_stack.count(), 3)
        panel.search.clear()
        self.assertIn("游戏00", panel.session_list.currentItem().text())
        self.assertFalse(panel.next_button.isEnabled())
        window.activate_workspace(GameWorkspace("同一目录", None, root / "Folder-03"))
        self.assertEqual(window.current_workspace.name, "游戏03")
        self.assertEqual(panel.workspace_count(), 23)
        icon = QIcon(str(resource_path("assets", "app.ico")))
        self.assertFalse(window.windowIcon().isNull())
        self.assertEqual(window.windowIcon().pixmap(32).toImage(), icon.pixmap(32).toImage())

    def test_delete_game_checks_confirmation_and_persistence(self) -> None:
        root = Path(self.temporary_directory.name)
        game = root / "game"
        game.mkdir()
        save = game / "save.json"
        save.write_text("{}", encoding="utf8")
        archive = GameSessionArchiveService(JsonSessionArchiveRepository(root))
        archive.save_session(GameWorkspace("其他游戏", None, root / "other"), (), ())
        window = self._library_window(archive)
        window.activate_workspace(self.service.select_directory(game))
        panel = window.workspace_panel
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No):
            panel.delete_button.click()
        self.assertEqual(panel.workspace_count(), 2)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            with patch.object(archive, "delete_session", side_effect=OSError("只读")):
                panel.delete_button.click()
                self.assertIn("删除失败", window.status_label.text())
                self.assertEqual(panel.workspace_count(), 2)
            panel.search.setText("game")
            removed = window.current_session
            panel.delete_button.click()
            QTest.qWait(10)  # 让 Qt 处理 deleteLater 后再检查页面是否已释放
            self.assertFalse(isValid(removed))
            self.assertEqual(window.current_workspace.name, "其他游戏")
            self.assertEqual(panel.workspace_count(), 1)
            self.assertEqual(save.read_text(encoding="utf8"), "{}")
            removed = window.current_session
            panel.delete_button.click()
            QTest.qWait(10)  # 让 Qt 处理 deleteLater 后再检查页面是否已释放
            self.assertFalse(isValid(removed))
        self.assertIsNone(window.current_session)
        self.assertIsNone(window.current_workspace)
        self.assertFalse(window.pack_button.isEnabled())
        self.assertEqual(panel.workspace_count(), 0)
        window.close()
        self.assertEqual(archive.load_sessions(), [])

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
        self.assertEqual(len(session.restored_messages), 2)
        self.assertEqual(session.restored_messages[0], ("我想修改金币", True))
        self.assertIn("我想修改金币", session.restored_messages[1][0])
        second_window.chat_panel.reset_memory_action.trigger()
        self.assertEqual(session.restored_messages, [])
        second_window.close()
        saved = archive.load_sessions()[0]
        self.assertEqual(archive.context_from_saved(saved), ())
        self.assertIn("现在有 500", [message.content for message in saved.messages])

    def test_input_hides_placeholder_while_ime_is_composing(self) -> None:
        """检查输入法组词时占位提示立即收起，取消组词后恢复。"""
        panel = ChatPanel()
        self.addCleanup(panel.close)
        panel.show()
        QTest.qWait(20)
        original = panel.input.placeholderText()
        self.assertTrue(original)
        app = QApplication.instance()
        self.assertIsNotNone(app)

        app.sendEvent(panel.input, QInputMethodEvent("jinbi", []))
        self.assertEqual(panel.input.placeholderText(), "")

        app.sendEvent(panel.input, QInputMethodEvent("", []))
        self.assertEqual(panel.input.placeholderText(), original)

        committed = QInputMethodEvent("", [])
        committed.setCommitString("金币", 0, 0)
        app.sendEvent(panel.input, committed)
        self.assertEqual(panel.input.toPlainText(), "金币")

    def test_thinking_bubble_shows_elapsed_seconds(self) -> None:
        """检查「思考中」气泡每秒刷新等待时长，结束后停止计时。"""
        panel = ChatPanel()
        self.addCleanup(panel.close)
        panel.show()
        panel.begin_stream()
        body = panel._stream_body
        self.assertIsNotNone(body)
        self.assertIn("0 秒", body.toPlainText())
        self.assertTrue(panel.thinking_timer.isActive())
        panel.append_stream("后台已收到的片段")
        QTest.qWait(1200)
        self.assertIn("1 秒", body.toPlainText())
        panel.finish_stream("已经完成")
        self.assertFalse(panel.thinking_timer.isActive())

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

    def test_reading_history_during_stream_and_drafting_next_message(self) -> None:
        panel = ChatPanel()
        self.addCleanup(panel.close)
        panel.resize(480, 520)
        panel.restore_messages([("历史消息" * 24, False)] * 32)
        panel.show()
        QTest.qWait(30)
        panel.set_busy(True)
        panel.input.setPlainText("下一条问题")
        panel.input.submitted.emit()
        self.assertEqual(panel.input.toPlainText(), "下一条问题")
        self.assertFalse(panel.send_button.isEnabled())

        bar = panel.scroll_area.verticalScrollBar()
        bar.setValue(0)
        panel.append_stream("新回复" * 100)
        QTest.qWait(100)
        panel.finish_stream()
        self.assertEqual(bar.value(), 0)
        self.assertTrue(panel.latest_button.isVisible())
        panel.latest_button.click()
        self.assertEqual(bar.value(), bar.maximum())
        panel.set_busy(False)
        self.assertTrue(panel.send_button.isEnabled())
        panel.send_button.click()
        self.assertEqual(panel.history_snapshot()[-1], ("下一条问题", True))
        self.assertFalse(panel.send_button.isEnabled())

    def test_model_drafts_survive_preset_switches(self) -> None:
        dialog = ModelSettingsDialog(current=self.settings)
        self.addCleanup(dialog.close)
        custom_index = dialog.model_combo.findText("自定义模型")
        dialog.model_combo.setCurrentIndex(custom_index)
        dialog.model_id_input.setText("local-model")
        dialog.base_url_input.setText("http://localhost:8080/v1")
        dialog.api_key_input.setText("test-custom")
        dialog.model_combo.setCurrentIndex(0)
        self.assertEqual(dialog.api_key_input.text(), "")
        dialog.model_combo.setCurrentIndex(custom_index)
        self.assertEqual(dialog.selected_settings().model_name, "local-model")
        self.assertEqual(dialog.selected_settings().base_url, "http://localhost:8080/v1")
        self.assertEqual(dialog.selected_api_key(), "test-custom")

    def test_narrow_window_switches_panels_and_preserves_draft(self) -> None:
        window = MainWindow(self.store, self.service, self.settings, self.api_keys,
                            build_experience_pack_service, fake_agent_factory)
        self.addCleanup(window.close)
        window.activate_workspace(self.service.select_directory(self.temporary_directory.name))
        window.resize(740, 600)
        window.show()
        QTest.qWait(60)
        self.assertTrue(window.panel_tabs.isVisible())
        self.assertTrue(window.chat_panel.isVisible())
        window.chat_panel.input.setPlainText("测试草稿")
        window.panel_tabs.setCurrentIndex(1)
        self.assertTrue(window.modifier_panel.isVisible())
        self.assertFalse(window.chat_panel.isVisible())
        window.resize(1240, 760)
        QTest.qWait(60)
        self.assertFalse(window.panel_tabs.isVisible())
        self.assertTrue(window.modifier_panel.isVisible())
        self.assertTrue(window.chat_panel.isVisible())
        self.assertEqual(window.chat_panel.input.toPlainText(), "测试草稿")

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
        self.assertIn("局内货币", window.chat_panel.game_tip.text())
        self.assertIn("道具基础价格", window.chat_panel.game_tip.text())
        self.assertIn("角色基础属性", window.chat_panel.game_tip.text())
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
