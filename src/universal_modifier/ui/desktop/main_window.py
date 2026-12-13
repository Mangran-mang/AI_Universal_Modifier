"""AI 万能修改器主窗口，按游戏管理独立会话。"""

import asyncio
import os
from collections.abc import Callable, Sequence
from dataclasses import replace

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent, QIcon, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from universal_modifier.application.services.experience_pack_service import ExperiencePackService
from universal_modifier.domain.models.write_manifest import WriteManifestEntry
from universal_modifier.application.services.game_selection_service import GameSelectionService
from universal_modifier.application.services.game_tool_service import GameToolService
from universal_modifier.application.services.session_archive_service import GameSessionArchiveService
from universal_modifier.infrastructure.config.api_key_store import ApiKeyStore
from universal_modifier.infrastructure.config.theme_store import load_orbit_limit, save_orbit_limit, save_theme
from universal_modifier.infrastructure.config.model_settings import (
    MODEL_PRESETS,
    ModelSettings,
    ModelSettingsStore,
)
from universal_modifier.application.services.write_confirmation import WritePreview
from universal_modifier.infrastructure.game.files.meme_mayhem_campaign import BUNDLE, require_campaign_closed
from universal_modifier.infrastructure.game.mods.meme_mayhem_gold import (
    MOD_FOLDER,
    default_mods_directory,
    DEFAULT_GOLD,
    MAX_GOLD,
    install_gold_mod,
    read_save_fingerprints,
    supports_gold_mod,
    user_data_directory,
)
from universal_modifier.domain.models.conversation import MessageRole
from universal_modifier.domain.models.modifier import (
    ModifierDefinition,
    ModifierScalar,
    ModifierValueType,
    PersistenceStatus,
)
from universal_modifier.domain.models.session_archive import (
    MAX_CONTEXT_MESSAGES,
    SavedGameSession,
    SessionMessage,
)
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.models.task_state import TurnContext
from universal_modifier.ui.desktop.dialogs.write_confirmation_dialog import confirm_write
from universal_modifier.ui.desktop.dialogs.backup_dialog import BackupDialog
from universal_modifier.domain.ports.modifier import ModificationResult, ModifierValidationResult
from universal_modifier.infrastructure.agent.runtime.game_agent import AgentTurnResult, GameAgentSession
from universal_modifier.ui.desktop.async_runtime import AsyncTaskRunner
from universal_modifier.ui.desktop.backend_client import BackendPacks, BackendSession, ProcessBackend
from universal_modifier.ui.desktop.dialogs.experience_pack_dialog import ExperiencePackDialog
from universal_modifier.ui.desktop.dialogs.model_dialog import ModelSettingsDialog
from universal_modifier.ui.desktop.dialogs.process_dialog import ProcessDialog
from universal_modifier.ui.desktop.dialogs.session_details_dialog import SessionDetailsDialog
from universal_modifier.ui.desktop.pages.game_session_page import GameSessionPage
from universal_modifier.ui.desktop.panels.chat_panel import ChatPanel
from universal_modifier.ui.desktop.panels.modifier_panel import ModifierPanel
from universal_modifier.ui.desktop.panels.workspace_panel import WorkspacePanel
from universal_modifier.ui.desktop.symbols import application_icon, symbol
from universal_modifier.ui.desktop.theme import application_stylesheet, is_dark
from universal_modifier.ui.desktop.workers import (
    AgentChatWorker,
    CampaignGoldWorker,
    ModifierApplyWorker,
    ModifierValidationWorker,
)


# 界面侧取用流式文本的间隔：足够跟手，又不会让每个 token 都触发一次重排。
TOKEN_DRAIN_INTERVAL_MS = 40
# 锁定数值的重写间隔：够快能压住游戏重置，又不会把 CPU 打满。
LOCK_REPEAT_INTERVAL_MS = 500


class MainWindow(QMainWindow):
    """左侧选择游戏，中部和右侧展示该游戏自己的独立会话。"""

    def __init__(
        self,
        settings_store: ModelSettingsStore,
        selection_service: GameSelectionService,
        settings: ModelSettings,
        api_key_store: ApiKeyStore,
        pack_service_factory: Callable[[GameWorkspace], ExperiencePackService | BackendPacks],
        agent_session_factory: Callable[[GameWorkspace], GameAgentSession | BackendSession],
        parent: QWidget | None = None,
        session_archive: GameSessionArchiveService | None = None,
        modifier_service_factory: Callable[[GameWorkspace], GameToolService] | None = None,
        write_manifest_reader: Callable[[], Sequence[WriteManifestEntry]] | None = None,
        data_directory_text: str = "",
        backend: ProcessBackend | None = None,
    ) -> None:
        """构建游戏会话容器并连接交互信号，初始化后返回空。"""
        super().__init__(parent)
        self._backend = backend
        self._page_jobs = set()
        self._closing = False
        self._settings_store = settings_store
        self._selection_service = selection_service
        self._settings = settings
        self._api_key_store = api_key_store
        self._pack_service_factory = pack_service_factory
        self._agent_session_factory = agent_session_factory
        self._session_archive = session_archive
        self._modifier_service_factory = modifier_service_factory
        self._write_manifest_reader = write_manifest_reader
        self._data_directory_text = data_directory_text
        self.current_workspace: GameWorkspace | None = None
        self._orbit_limit = load_orbit_limit()
        self._workspace_ids: dict[str, str] = {}
        self._unopened: dict[str, SavedGameSession] = {}
        self._sessions_by_workspace_id: dict[str, tuple[GameWorkspace, GameSessionPage]] = {}
        self._pack_services: dict[str, ExperiencePackService | BackendPacks] = {}
        self._agent_sessions: dict[str, GameAgentSession | BackendSession] = {}
        self._agent_worker: AgentChatWorker | None = None
        # 已请求停止、但工具线程还在收尾的上一轮，等它退出才允许开新一轮。
        self._cancelled_worker: AgentChatWorker | None = None
        self._campaign_worker: CampaignGoldWorker | None = None
        self._agent_page: GameSessionPage | None = None
        self._agent_input = ""
        self._confirming_write = False
        self._apply_worker: ModifierApplyWorker | None = None
        self._apply_page: GameSessionPage | None = None
        self._validation_worker: ModifierValidationWorker | None = None
        self._validation_page: GameSessionPage | None = None
        self._async_runner = AsyncTaskRunner()
        self._token_drain_timer = QTimer(self)
        self._token_drain_timer.setInterval(TOKEN_DRAIN_INTERVAL_MS)
        self._token_drain_timer.timeout.connect(self.drain_agent_tokens)
        self._apply_quiet = False
        self._lock_timer = QTimer(self)
        self._lock_timer.setInterval(LOCK_REPEAT_INTERVAL_MS)
        self._lock_timer.timeout.connect(self.apply_locked_values)
        self.setWindowTitle("AI 万能修改器")
        self.setWindowIcon(application_icon())
        self.setMinimumSize(700, 540)
        available = self.screen().availableGeometry()
        self.resize(min(1420, available.width() - 36), min(860, available.height() - 64))
        self._compact = self.width() < 1040

        central = QWidget()
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._create_header())

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(1)
        self.splitter.setChildrenCollapsible(False)
        self.workspace_panel = WorkspacePanel()
        self.session_stack = QStackedWidget()
        self.empty_page = self._create_empty_page()
        self.session_stack.addWidget(self.empty_page)
        self.splitter.addWidget(self.workspace_panel)
        self.splitter.addWidget(self.session_stack)
        self.splitter.setSizes([218, 1200])
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        content_layout.addWidget(self.splitter, 1)

        self.status_label = QLabel("就绪")
        self.status_label.setObjectName("Status")
        content_layout.addWidget(self.status_label)
        root_layout.addWidget(content, 1)
        self.setCentralWidget(central)

        self.workspace_panel.process_requested.connect(self.choose_process)
        self.workspace_panel.folder_requested.connect(self.choose_folder)
        self.workspace_panel.workspace_selected.connect(self.select_workspace)
        self.workspace_panel.rename_requested.connect(self.rename_session)
        self.workspace_panel.delete_requested.connect(self.delete_session)
        self.workspace_panel.message_requested.connect(self.reveal_chat_message)
        self.search_shortcut = QShortcut("Ctrl+K", self)
        self.search_shortcut.activated.connect(self.focus_game_search)
        self.restore_saved_sessions()
        self._arrange_panels()

    @property
    def current_session(self) -> GameSessionPage | None:
        """读取当前显示的游戏会话页，没有选中游戏时返回空值。"""
        widget = self.session_stack.currentWidget()
        return widget if isinstance(widget, GameSessionPage) else None

    @property
    def chat_panel(self) -> ChatPanel:
        """返回当前游戏的聊天面板，未选择游戏时抛出状态错误。"""
        session = self.current_session
        if session is None:
            raise RuntimeError("当前没有选中的游戏会话")
        return session.chat_panel

    @property
    def modifier_panel(self) -> ModifierPanel:
        """返回当前游戏的修改器面板，未选择游戏时抛出状态错误。"""
        session = self.current_session
        if session is None:
            raise RuntimeError("当前没有选中的游戏会话")
        return session.modifier_panel

    def _create_header(self) -> QFrame:
        """创建顶部品牌和模型设置区域，并返回顶部栏组件。"""
        header = QFrame()
        header.setObjectName("Header")
        header.setFixedHeight(58)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(18, 8, 18, 8)
        layout.setSpacing(10)

        self._sidebar_owner: ChatPanel | None = None
        self.sidebar_button = QPushButton()
        self.sidebar_button.setObjectName("IconButton")
        self.sidebar_button.setIcon(symbol("sidebar", 18))
        self.sidebar_button.setCheckable(True)
        self.sidebar_button.setChecked(True)
        self.sidebar_button.setShortcut("Ctrl+B")
        self.sidebar_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.sidebar_button.toggled.connect(self.set_sidebar_visible)
        self._sidebar_label(True)
        layout.addWidget(self.sidebar_button)
        mark = QLabel()
        mark.setPixmap(symbol("app", 30))
        layout.addWidget(mark)
        brand_box = QVBoxLayout()
        brand_box.setSpacing(0)
        brand = QLabel("AI 万能修改器")
        brand.setObjectName("Brand")
        brand_box.addWidget(brand)
        layout.addLayout(brand_box)
        layout.addStretch(1)

        self.panel_tabs = QTabBar()
        self.panel_tabs.setObjectName("PanelTabs")
        self.panel_tabs.setAccessibleName("工作区视图")
        self.panel_tabs.setDrawBase(False)
        self.panel_tabs.setExpanding(False)
        self.panel_tabs.addTab("对话")
        self.panel_tabs.addTab("修改器")
        self.panel_tabs.currentChanged.connect(self._arrange_panels)
        layout.addWidget(self.panel_tabs, 0, Qt.AlignmentFlag.AlignVCenter)

        self.model_chip = QLabel(self._settings.display_name)
        self.model_chip.setObjectName("ModelChip")
        layout.addWidget(self.model_chip, 0, Qt.AlignmentFlag.AlignVCenter)

        self.pack_button = QPushButton("经验库")
        self.pack_button.setIcon(QIcon(symbol("library", 16)))
        self.pack_button.setObjectName("SettingsButton")
        self.pack_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pack_button.setEnabled(False)
        self.pack_button.clicked.connect(self.open_experience_packs)
        self.settings_button = QPushButton("模型设置")
        self.settings_button.setIcon(QIcon(symbol("sliders", 16)))
        self.settings_button.setObjectName("SettingsButton")
        self.settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_button.clicked.connect(self.open_model_settings)
        self.theme_button = QPushButton()
        self.theme_button.setObjectName("IconButton")
        self.theme_button.setIcon(QIcon(symbol("moon" if not is_dark() else "sun", 17)))
        self.theme_button.setAccessibleName("切换深浅色主题")
        self.theme_button.setToolTip("切换深色 / 浅色主题")
        self.theme_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_button.clicked.connect(self.toggle_theme)
        layout.addWidget(self.pack_button)
        layout.addWidget(self.settings_button)
        layout.addWidget(self.theme_button)
        return header

    def _sidebar_label(self, visible: bool) -> None:
        label = "收起我的游戏" if visible else "展开我的游戏"
        self.sidebar_button.setToolTip(f"{label}  Ctrl+B")
        self.sidebar_button.setAccessibleName(label)

    def _live_view_changed(self, panel: ChatPanel, opened: bool) -> None:
        if opened:
            if self.current_session and self.chat_panel is panel and self.sidebar_button.isChecked():
                self.sidebar_button.setChecked(False)
                self._sidebar_owner = panel
        elif self._sidebar_owner is panel:
            self.sidebar_button.setChecked(True)

    def set_sidebar_visible(self, visible: bool) -> None:
        # 用户手动操作侧栏后，关闭实况时不再强制改变其选择。
        self._sidebar_owner = None
        self.workspace_panel.setVisible(visible)
        self._sidebar_label(visible)

    def focus_game_search(self) -> None:
        self.sidebar_button.setChecked(True)
        self.workspace_panel.search.setFocus()
        self.workspace_panel.search.selectAll()

    def toggle_theme(self) -> None:
        """在深色与浅色主题之间切换并重建图标，切换完成后返回空。"""
        theme = "dark" if not is_dark() else "light"
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(application_stylesheet(theme))
        self.theme_button.setIcon(QIcon(symbol("sun" if theme == "dark" else "moon", 17)))
        self._refresh_icons()
        save_theme(theme)
        self.status_label.setText("已切换到深色主题" if theme == "dark" else "已切换到浅色主题")

    def _change_orbit_limit(self, limit: int) -> None:
        self._orbit_limit = limit
        for _, page in self._sessions_by_workspace_id.values():
            page.chat_panel.live.set_orbit_limit(limit)
        if not save_orbit_limit(limit):
            self.status_label.setText("轨道上限已调整，外观设置写入失败，重启后将还原")

    def _refresh_icons(self) -> None:
        """按当前主题重建所有内嵌图标，避免图标停留在旧主题的颜色上。"""
        self.pack_button.setIcon(QIcon(symbol("library", 16)))
        self.settings_button.setIcon(QIcon(symbol("sliders", 16)))
        for _, page in self._sessions_by_workspace_id.values():
            page.chat_panel.refresh_icons()
            page.modifier_panel.refresh_icons()
        self.sidebar_button.setIcon(symbol("sidebar", 18))
        self.workspace_panel.refresh_icons()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        compact = event.size().width() < 1040
        if compact != self._compact:
            self._compact = compact
            self._arrange_panels()

    def _arrange_panels(self) -> None:
        self.model_chip.setVisible(not self._compact)
        self.panel_tabs.setVisible(self._compact and self.current_session is not None)
        chat_selected = self.panel_tabs.currentIndex() == 0
        for _, page in self._sessions_by_workspace_id.values():
            page.chat_panel.setVisible(not self._compact or chat_selected)
            page.modifier_panel.setVisible(not self._compact or not chat_selected)

    def _create_empty_page(self) -> QFrame:
        """创建未选择游戏时的中部提示页，并返回页面组件。"""
        page = QFrame()
        page.setObjectName("Panel")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(40, 32, 40, 32)
        layout.addStretch(1)
        mark = QLabel()
        mark.setPixmap(symbol("app", 72))
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(mark)
        layout.addSpacing(20)
        title = QLabel("添加你的第一个游戏")
        title.setObjectName("WelcomeTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        description = QLabel(
            "游戏已经启动时可以直接选进程，也可以从安装目录创建会话。\n"
            "添加后，在对话里说出想改的数值即可。"
        )
        description.setObjectName("Muted")
        description.setAlignment(Qt.AlignmentFlag.AlignCenter)
        description.setWordWrap(True)
        layout.addWidget(title)
        layout.addSpacing(10)
        layout.addWidget(description)
        layout.addSpacing(24)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        actions.addStretch()
        for label, style, icon_name, handler in (
            ("选择运行中的游戏", "PrimaryButton", "process", self.choose_process),
            ("打开游戏文件夹", "SecondaryButton", "folder", self.choose_folder),
        ):
            button = QPushButton(label)
            button.setObjectName(style)
            button.setIcon(
                QIcon(symbol(icon_name, 16, "#ffffff" if style == "PrimaryButton" else None))
            )
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(handler)
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)

        steps = QHBoxLayout()
        steps.setSpacing(10)
        steps.addStretch()
        for number, text in (
            ("1", "添加游戏"),
            ("2", "说出想改的数值"),
            ("3", "右侧填入目标值并应用"),
        ):
            chip = QFrame()
            chip.setObjectName("NoteCard")
            chip_layout = QHBoxLayout(chip)
            chip_layout.setContentsMargins(12, 7, 14, 7)
            chip_layout.setSpacing(8)
            badge = QLabel(number)
            badge.setObjectName("StepNumber")
            chip_layout.addWidget(badge)
            label = QLabel(text)
            label.setObjectName("Muted")
            chip_layout.addWidget(label)
            steps.addWidget(chip)
        steps.addStretch()
        layout.addSpacing(18)
        layout.addLayout(steps)
        layout.addStretch(1)
        return page

    def choose_process(self) -> None:
        """打开进程选择器并激活选中的游戏，完成后返回空。"""
        dialog = ProcessDialog(self._selection_service, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        process = dialog.selected_process()
        if process is None:
            return
        try:
            workspace = self._selection_service.select_process(process)
            self.add_game_workspace(workspace)
        except ValueError as error:
            QMessageBox.warning(self, "无法选择进程", str(error))

    def choose_folder(self) -> None:
        """打开文件夹选择器并激活游戏目录，完成后返回空。"""
        directory = QFileDialog.getExistingDirectory(self, "选择游戏本体所在文件夹")
        if not directory:
            return
        try:
            workspace = self._selection_service.select_directory(directory)
            self.add_game_workspace(workspace)
        except ValueError as error:
            QMessageBox.warning(self, "无法选择文件夹", str(error))

    def add_game_workspace(self, workspace: GameWorkspace) -> None:
        """为新游戏询问会话名称，已有游戏则直接打开原会话。"""
        if self.session_key(workspace) in self._workspace_ids:
            self.activate_workspace(workspace)
            return
        dialog = SessionDetailsDialog(default_name=workspace.name, parent=self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.activate_workspace(replace(workspace, name=dialog.selected_name()))

    def session_key(self, workspace: GameWorkspace) -> str:
        """根据游戏目录生成会话键，并返回用于同一游戏去重的字符串。"""
        return str(workspace.directory).casefold()

    def create_session_page(
        self,
        workspace: GameWorkspace,
        restored_messages: list[tuple[str, bool]] | None = None,
        context_messages: tuple[SessionMessage, ...] = (),
    ) -> GameSessionPage:
        """创建并登记一个游戏会话页面，返回页面组件。"""
        page = GameSessionPage(
            workspace, restored_messages=restored_messages, context_messages=context_messages
        )
        page.chat_panel.live.set_orbit_limit(self._orbit_limit)
        page.chat_panel.live.orbit_limit_changed.connect(self._change_orbit_limit)
        page.chat_panel.message_sent.connect(self.handle_user_message)
        page.chat_panel.reset_memory_requested.connect(lambda: self.reset_conversation_memory(page))
        page.chat_panel.new_goal_action.triggered.connect(lambda: self.handle_new_run(page, new_goal=True))
        page.chat_panel.stop_requested.connect(self.cancel_agent_turn)
        page.chat_panel.live_view_changed.connect(
            lambda opened: self._live_view_changed(page.chat_panel, opened)
        )
        panel = page.modifier_panel
        panel.modifier_selected.connect(lambda key: self.manage_modifier(page, "select", key))
        panel.rename_requested.connect(lambda: self.manage_modifier(page, "rename"))
        panel.delete_requested.connect(lambda: self.manage_modifier(page, "delete"))
        panel.backups_requested.connect(lambda: self.open_backups(page))
        page.modifier_panel.apply_requested.connect(self.apply_modifier_values)
        page.modifier_panel.validation_requested.connect(self.validate_persistent_modifier)
        page.modifier_panel.effect_reported.connect(
            lambda effective: self.record_modifier_effect(page, effective)
        )
        page.modifier_panel.lock_changed.connect(self.handle_lock_changed)
        if supports_gold_mod(workspace.directory):
            page.chat_panel.save_compare_action.setVisible(True)
            page.chat_panel.save_compare_action.triggered.connect(lambda: self.compare_game_saves(page))
            page.modifier_panel.enable_gold_mod(DEFAULT_GOLD, MAX_GOLD)
            page.modifier_panel.campaign_gold_requested.connect(
                lambda amount: self.prepare_campaign_gold(page, amount)
            )
            page.modifier_panel.gold_mod_requested.connect(
                lambda amount: self.prepare_gold_mod(page, amount)
            )
        page.new_run_requested.connect(self.handle_new_run)
        self._workspace_ids[self.session_key(workspace)] = workspace.id
        self._sessions_by_workspace_id[workspace.id] = (workspace, page)
        self.session_stack.addWidget(page)
        self.load_persisted_modifier(page)
        return page

    def compare_game_saves(self, page: GameSessionPage) -> None:
        """按玩家操作对照普通对局保存前后的本地文件。"""
        action = page.chat_panel.save_compare_action

        def finish(message):
            page.chat_panel.add_message(message, is_user=False)
            page.chat_panel.scroll_to_bottom()
            self.save_session_page(page)

        def compared(current):
            baseline = page.save_baseline
            if baseline is None:
                page.save_baseline = current
                page.save_observation = ""
                action.setText("对照购买后的存档")
                message = (
                    "已记录当前存档。记下普通对局的金币数，买一件商品，等游戏保存后，"
                    "在「会话操作」中点击「对照购买后的存档」。"
                )
            else:
                changes = []
                for name in sorted(current.keys() | baseline.keys()):
                    if name not in baseline:
                        changes.append(f"{name} 已新增")
                    elif name not in current:
                        changes.append(f"{name} 已移除")
                    elif current[name] != baseline[name]:
                        changes.append(f"{name} 内容有变化")
                if changes:
                    page.save_observation = "；".join(changes)
                    message = f"本地存档对照：{page.save_observation}。请再核对重新加载后余额能否保留。"
                    page.save_baseline = None
                    action.setText("记录普通对局存档")
                else:
                    page.save_observation = "两次读取的存档内容相同"
                    message = page.save_observation + "。等下一个自动保存点，可再次点击对照。"
            finish(message)

        def read():
            if self._backend is not None:
                return self._backend.call("saves", None)
            return read_save_fingerprints(user_data_directory())

        self._page_action(page, read, compared, lambda error: finish(f"存档对照未完成：{error}"))

    def prepare_campaign_gold(self, page: GameSessionPage, amount: int | None) -> None:
        if self._campaign_worker is not None:
            return
        panel = page.modifier_panel
        detail = "恢复原始资源包" if amount is None else f"把普通对局的开局基础金币设为 {amount:,}"
        if not confirm_write(self, WritePreview(
            page.workspace.name, "更新普通对局资源", page.workspace.directory / BUNDLE, detail,
        )):
            return
        panel.gold_mod_card.setEnabled(False)
        panel.gold_mod_help.setText("正在核对游戏资源……")
        worker = CampaignGoldWorker(page.workspace.directory, amount, self, self._backend)
        self._campaign_worker = worker

        def finished() -> None:
            panel.gold_mod_card.setEnabled(True)
            panel.gold_mod_help.setText(worker.message)
            page.chat_panel.add_message(worker.message, is_user=False)
            self.save_session_page(page)
            self._campaign_worker = None
            worker.deleteLater()

        worker.finished.connect(finished, Qt.ConnectionType.QueuedConnection)
        worker.start()

    def prepare_gold_mod(self, page: GameSessionPage, amount: int) -> None:
        """将金币设置交给游戏自己的模组加载器。"""
        panel = page.modifier_panel
        if not confirm_write(self, WritePreview(
            page.workspace.name, "安装或更新金币模组", default_mods_directory() / MOD_FOLDER,
            f"将金币训练角色的局内金币下限设为 {amount:,}。",
        )):
            return
        workspace = page.workspace

        def install():
            if self._backend is not None:
                return self._backend.call("gold_mod", workspace, amount)
            require_campaign_closed(workspace.directory)
            install_gold_mod(workspace.directory, amount)

        self._page_action(
            page, install,
            lambda _: panel.gold_mod_help.setText(
                f"已生成，金币下限 {amount:,}。请启动游戏。"
                "然后选择「玩MOD」→「金币训练」开局。"
            ),
            lambda error: panel.gold_mod_help.setText(f"生成失败：{error}"),
        )

    def _page_action(self, page, work, done, failed):
        """后台往返期间允许其他页面和动画运行，回调只在 Qt 主线程执行。"""
        if self._backend is None:
            try:
                done(work())
            except (OSError, RuntimeError, ValueError) as error:
                failed(error)
            return
        if page in self._page_jobs:
            return
        self._page_jobs.add(page)
        page.setEnabled(False)
        future = self._async_runner.submit(asyncio.to_thread(work))

        def poll():
            if not future.done():
                QTimer.singleShot(25, self, poll)
                return
            self._page_jobs.discard(page)
            if not self._page_is_alive(page):
                return
            page.setEnabled(True)
            try:
                result = future.result()
            except Exception as error:
                failed(error)
            else:
                done(result)

        QTimer.singleShot(0, self, poll)

    @staticmethod
    def _session_service(session):
        return session if isinstance(session, BackendSession) else session.toolkit.service

    def _workspace_service(self, page: GameSessionPage) -> GameToolService | BackendSession:
        session = self._agent_sessions.get(page.workspace.id)
        if session is not None:
            return self._session_service(session)
        if self._modifier_service_factory is None:
            raise ValueError("当前会话未配置本地修改器服务")
        return self._modifier_service_factory(page.workspace)

    def load_persisted_modifier(self, page: GameSessionPage) -> None:
        if self._backend is not None:
            session = self._agent_session_factory(page.workspace)
            session.restore_visible_history([
                (message.content, message.role is MessageRole.USER)
                for message in page.context_messages
            ])
            self._agent_sessions[page.workspace.id] = session
        if self._backend is not None or self._modifier_service_factory is not None:
            self.manage_modifier(page, "load")

    def manage_modifier(self, page: GameSessionPage, action: str, key: str = "") -> None:
        """统一处理首次加载、切换和列表维护，操作绑定 ID 而非名称。"""
        panel = page.modifier_panel
        old = panel.current_definition
        if action != "load" and page in (self._agent_page, self._validation_page, self._apply_page):
            if old:
                panel.selector.setCurrentIndex(panel.selector.findData(old.id))
            panel.status_label.setText("请等待当前操作结束再管理修改器")
            return
        if action == "select" and old and key == old.id:
            return
        if action in ("rename", "delete"):
            panel.unlock()
        name = ""
        if action == "rename" and old:
            name, ok = QInputDialog.getText(self, "重命名修改器", "新名称", text=old.name)
            if not ok:
                return
            key = old.id
        elif action == "delete" and old:
            if QMessageBox.question(
                self, "删除修改器", f"确定删除「{old.name}」？只删除本地定义，游戏中的改动会保留。",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            ) != QMessageBox.StandardButton.Yes:
                return
            key = old.id

        try:
            service = self._workspace_service(page)
        except (OSError, RuntimeError, ValueError) as error:
            self.status_label.setText(f"修改器操作失败：{error}")
            return

        def load():
            if isinstance(service, BackendSession):
                return service, *service.library(action, key, name)
            if action == "rename" and old:
                service.rename_modifier(old.id, name)
            elif action == "delete" and old:
                service.delete_modifier(old.id)
            items = service.list_modifiers()
            try:
                status = service.game_status() if items else None
            except (OSError, RuntimeError, ValueError):
                status = None
            return service, items, status

        def loaded(result):
            service, items, status = result
            if action == "load" and isinstance(service, BackendSession):
                page.chat_panel.show_task_progress(service.task_state)
                self._append_resume_hint(page, service)
            if not items:
                panel.show_empty()
                return
            selected = next((item for item in items if item.id == key), None)
            if selected is None:
                selected = max(items, key=lambda item: item.created_at)
            if (status and status.running and status.executable_sha256 and selected.executable_sha256
                    and status.executable_sha256.casefold() != selected.executable_sha256.casefold()):
                selected = replace(selected, persistence_status=PersistenceStatus.EXPIRED)
            if action != "delete":
                panel.remember_draft()
            panel.set_library(items, selected.id)
            panel.show_definition(selected)
            pending = getattr(service, "pending_effect_check_id", None)
            if callable(pending):
                panel.show_effect_check(pending(selected.id))

        def failed(error):
            if old:
                panel.selector.setCurrentIndex(panel.selector.findData(old.id))
            self.status_label.setText(f"修改器操作失败：{error}")

        self._page_action(page, load, loaded, failed)

    def activate_workspace(self, workspace: GameWorkspace) -> None:
        """打开游戏已有会话或新建独立会话，完成后返回空。"""
        existing_id = self._workspace_ids.get(self.session_key(workspace))
        if existing_id is not None:
            self.select_workspace(existing_id)
            return
        page = self.create_session_page(workspace)
        self.workspace_panel.add_workspace(workspace)
        self.show_session(workspace, page)
        self.save_session_page(page)

    def restore_saved_sessions(self) -> None:
        """仅为当前会话构建页面，其他游戏保留可搜索的存档。"""
        if self._session_archive is None:
            return
        entries = []
        for saved in self._session_archive.load_sessions():
            workspace = self._session_archive.workspace_from_saved(saved)
            key = self.session_key(workspace)
            if key in self._workspace_ids or workspace.id in self._unopened:
                continue
            self._workspace_ids[key] = workspace.id
            self._unopened[workspace.id] = saved
            entries.append((workspace, tuple(message.content for message in saved.messages)))
        self.workspace_panel.restore_workspaces(entries)
        if entries:
            first = entries[0][0]
            self.select_workspace(first.id)
            self.status_label.setText(f"已恢复上次会话：{first.name}")

    def session_messages(self, page: GameSessionPage) -> tuple[SessionMessage, ...]:
        """把界面聊天记录转换为存档消息，返回消息元组。"""
        return tuple(
            SessionMessage(
                role=MessageRole.USER if is_user else MessageRole.ASSISTANT,
                content=text,
            )
            for text, is_user in page.chat_panel.history_snapshot()
        )

    def save_session_page(self, page: GameSessionPage) -> None:
        """保存一个游戏会话的当前聊天记录，完成后返回空。"""
        session = self._agent_sessions.get(page.workspace.id)
        if isinstance(session, (GameAgentSession, BackendSession)):
            page.chat_panel.show_task_progress(session.task_state)
        messages = self.session_messages(page)
        self.workspace_panel.update_history(page.workspace.id, tuple(item.content for item in messages))
        if self._session_archive is None:
            return
        try:
            self._session_archive.save_session(
                page.workspace,
                messages,
                page.context_messages,
            )
        except (OSError, RuntimeError) as error:
            self.status_label.setText(f"会话未保存：{error}")

    def show_session(self, workspace: GameWorkspace, page: GameSessionPage) -> None:
        """切换到指定游戏会话并同步左侧选中状态，完成后返回空。"""
        previous = self.current_session
        if previous is not None and previous is not page and previous.modifier_panel.is_locked:
            previous.modifier_panel.unlock()
            previous.modifier_panel.set_apply_busy(False, "已切换游戏，锁定已停止。需要时请重新锁定。")
        self.current_workspace = workspace
        self.session_stack.setCurrentWidget(page)
        self._arrange_panels()
        page.chat_panel.scroll_to_bottom()
        self.workspace_panel.select_workspace(workspace.id)
        self.pack_button.setEnabled(True)
        self.status_label.setText(f"当前游戏：{workspace.name} · 独立会话")

    def select_workspace(self, workspace_id: str) -> None:
        """响应左侧列表切换并显示对应游戏会话，完成后返回空。"""
        saved = self._unopened.get(workspace_id)
        if saved is not None and self._session_archive is not None:
            workspace = self._session_archive.workspace_from_saved(saved)
            messages = [(item.content, item.role is MessageRole.USER) for item in saved.messages]
            self.create_session_page(
                workspace, messages or None, self._session_archive.context_from_saved(saved)
            )
            del self._unopened[workspace_id]
        record = self._sessions_by_workspace_id.get(workspace_id)
        if record is not None:
            self.show_session(*record)

    def reveal_chat_message(self, query: str) -> None:
        if self.current_session is not None:
            self.panel_tabs.setCurrentIndex(0)
            self.chat_panel.reveal_message(query)

    def delete_session(self, workspace_id: str) -> None:
        """确认并删除本地聊天，先写入存档，成功后再移除界面。"""
        record = self._sessions_by_workspace_id.get(workspace_id)
        if record is None:
            return
        workspace, page = record
        if (page in self._page_jobs or page in (self._agent_page, self._validation_page, self._apply_page)
                or self._campaign_worker is not None or self._cancelled_worker is not None):
            self.status_label.setText("请等后台任务结束后再删除游戏会话")
            return
        if page.modifier_panel.is_locked:
            self.status_label.setText("请先取消锁定，再删除游戏会话")
            return
        answer = QMessageBox.question(
            self, "删除游戏会话",
            f"确定从「我的游戏」删除「{workspace.name}」及其聊天记录吗？此操作无法撤销。\n\n"
            "游戏文件、存档、备份和修改器文件都会保留。重新添加会建立新会话，不会自动关联旧备份和修改器。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        if self._session_archive is not None:
            try:
                self._session_archive.delete_session(workspace_id)
            except (OSError, RuntimeError, ValueError) as error:
                self.status_label.setText(f"删除失败，已保留会话：{error}")
                return
        active = page is self.current_session
        self._workspace_ids.pop(self.session_key(workspace))
        del self._sessions_by_workspace_id[workspace_id]
        self._agent_sessions.pop(workspace_id, None)
        if self._backend is not None:
            self._async_runner.submit(asyncio.to_thread(self._backend.call, "release", workspace))
        self._pack_services.pop(workspace_id, None)
        if active:
            self.current_workspace = None
            self.session_stack.setCurrentWidget(self.empty_page)
            self.pack_button.setEnabled(False)
        self.session_stack.removeWidget(page)
        page.deleteLater()
        next_id = self.workspace_panel.remove_workspace(workspace_id)
        if active and next_id:
            self.select_workspace(next_id)
        elif active:
            self.workspace_panel.search.clear()
            self._arrange_panels()
        self.status_label.setText(f"已删除「{workspace.name}」的本地会话")

    def rename_session(self, workspace_id: str) -> None:
        """打开重命名对话框并同步会话名称和类型，完成后返回空。"""
        record = self._sessions_by_workspace_id.get(workspace_id)
        if record is None:
            return
        workspace, page = record
        dialog = SessionDetailsDialog(
            default_name=workspace.name,
            rename=True,
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        updated = replace(workspace, name=dialog.selected_name())
        self._sessions_by_workspace_id[workspace.id] = (updated, page)
        page.workspace = updated
        page.chat_panel.rename_workspace(updated)
        self.workspace_panel.update_workspace(updated)
        self._pack_services.pop(workspace.id, None)
        if self.current_session is page:
            self.show_session(updated, page)
        self.save_session_page(page)

    def _ensure_modification_intent(self, page: GameSessionPage, text: str = "") -> str | None:
        """第一次修改前问玩家要持久还是单次，返回选择或空值表示取消。"""
        # 旧任务的单次选择不能静默覆盖新的持久要求。只重新展示选择，
        # 聊天内容本身不能授权修改游戏文件。
        review = page.modification_intent == "single" and any(
            phrase in text for phrase in ("持久", "永久", "长期保留", "重启后还能用", "跨局生效")
        )
        if page.modification_intent and not review:
            return page.modification_intent
        if not review and os.environ.get("QT_QPA_PLATFORM", "") == "offscreen":
            # 离屏运行（自动化测试、无界面环境）时不做交互，按持久化处理
            page.modification_intent = "persistent"
            return page.modification_intent
        box = QMessageBox(self)
        box.setWindowTitle("这次要怎么做？")
        box.setText("先确认一次，后面就不用反复说明了")
        box.setInformativeText(
            "肉鸽游戏的局内货币通常每局重置。想跨局生效，建议优先考虑道具基础价格或角色基础属性。\n\n"
            "做成持久修改器：只生成可复用规则，不会退回单次修改。写入文件前逐项确认。\n"
            "只改这一次：AI 只改当前数值，不改游戏文件。游戏自身仍可能自动存档。"
        )
        persistent = box.addButton("做成持久修改器", QMessageBox.ButtonRole.AcceptRole)
        single = box.addButton("只改这一次", QMessageBox.ButtonRole.ActionRole)
        box.addButton("先不改", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is persistent:
            page.modification_intent = "persistent"
        elif clicked is single:
            page.modification_intent = "single"
        else:
            return None
        return page.modification_intent

    def handle_user_message(self, text: str) -> None:
        """在后台启动当前游戏的 AI 对话，更新完成后返回空。"""
        page = self.current_session
        workspace = self.current_workspace
        if page is None or workspace is None:
            self.status_label.setText("请先从左侧添加并选择游戏")
            return
        if page in self._page_jobs or page is self._validation_page or (page is self._apply_page and not self._apply_quiet):
            page.chat_panel.add_message("修改器仍在处理，请等操作完成后再发。", is_user=False)
            return
        if self._agent_worker is not None:
            page.chat_panel.add_message("上一条还在处理中，请稍等几秒。", is_user=False)
            self.save_session_page(page)
            return
        if self._cancelled_worker is not None and self._cancelled_worker.isRunning():
            page.chat_panel.add_message("上一轮正在停止，请稍等一秒再发。", is_user=False)
            return
        self.save_session_page(page)

        api_keys = self._api_key_store.load_all([self._settings.preset_id])
        api_key = api_keys.get(self._settings.preset_id, "")
        if not api_key:
            message = "还没有配置当前模型的 API Key。请点击右上角“模型设置”填写后再继续。"
            page.chat_panel.add_message(message, is_user=False)
            page.modifier_panel.show_waiting_result(message)
            self.status_label.setText("等待配置模型 API Key")
            self.save_session_page(page)
            return

        agent_session = self._agent_sessions.get(workspace.id)
        if agent_session is None:
            try:
                agent_session = self._agent_session_factory(workspace)
                agent_session.restore_visible_history([
                    (message.content, message.role is MessageRole.USER)
                    for message in page.context_messages
                ])
            except (ValueError, RuntimeError, OSError) as error:
                page.chat_panel.add_message(f"暂时无法开始分析：{error}", is_user=False)
                self.status_label.setText("AI 初始化失败")
                self.save_session_page(page)
                return
            self._agent_sessions[workspace.id] = agent_session
            self._append_resume_hint(page, agent_session)

        state = getattr(agent_session, "task_state", None)
        if not page.modification_intent and state and state.intent in ("persistent", "single"):
            page.modification_intent = state.intent
        intent = self._ensure_modification_intent(page, text)
        if intent is None:
            self.status_label.setText("已取消本次修改")
            return

        if page.modifier_panel.current_definition is None:
            page.modifier_panel.show_pending(text)
        page.chat_panel.usage_label.hide()
        page.chat_panel.set_busy(True)
        if isinstance(agent_session, (GameAgentSession, BackendSession)):
            page.chat_panel.show_task_progress(
                agent_session.task_state.with_input(text, TurnContext(intent))
            )
        self.status_label.setText(f"当前游戏：{workspace.name} · AI 正在分析")

        worker = AgentChatWorker(
            session=agent_session,
            user_input=text,
            turn_context=TurnContext(intent, page.save_observation),
            settings=self._settings,
            api_key=api_key,
            async_runner=self._async_runner,
            parent=self,
        )
        worker.completed.connect(
            self.finish_agent_turn,
            Qt.ConnectionType.QueuedConnection,
        )
        worker.failed.connect(
            self.fail_agent_turn,
            Qt.ConnectionType.QueuedConnection,
        )
        worker.cancelled.connect(
            self.finish_cancelled_turn,
            Qt.ConnectionType.QueuedConnection,
        )
        worker.finished.connect(worker.deleteLater)
        self._agent_worker = worker
        self._agent_page = page
        self._agent_input = text
        # 先把「思考中」占位显示出来，模型的推理过程不会出现在对话里
        if self._page_is_alive(page):
            page.chat_panel.begin_stream()
        self._start_token_drain()
        worker.start()

    def _append_resume_hint(
        self,
        page: GameSessionPage,
        agent_session: GameAgentSession | BackendSession,
    ) -> None:
        """把上次没做完的扫描提示补进对话和 AI 记忆，完成后返回空。

        这条提示必须同时进入界面、页面存档和 Agent 历史。只显示在界面上时，
        模型下一轮根本不知道上次的扫描还在，只能重新扫一遍。
        """
        service = self._session_service(agent_session)
        reader = getattr(service, "latest_scan_summary", None)
        if not callable(reader):
            return
        try:
            summary = reader()
        except (ValueError, RuntimeError, OSError):
            return
        if not summary:
            return
        history = page.chat_panel.history_snapshot()
        if not (history and not history[-1][1] and history[-1][0] == summary):
            page.chat_panel.add_message(summary, is_user=False)
            page.chat_panel.set_busy(False)
        already_known = any(
            message.role is MessageRole.ASSISTANT and message.content == summary
            for message in page.context_messages
        )
        if not already_known:
            page.context_messages = (
                *page.context_messages,
                SessionMessage(MessageRole.ASSISTANT, summary),
            )[-MAX_CONTEXT_MESSAGES:]
            try:
                agent_session.restore_visible_history([
                    (message.content, message.role is MessageRole.USER)
                    for message in page.context_messages
                ])
            except (ValueError, RuntimeError, OSError):
                # 记忆恢复失败不能挡住用户继续对话，界面上的提示已经显示。
                pass
        self.save_session_page(page)

    def reset_conversation_memory(self, page: GameSessionPage) -> None:
        """重置当前游戏的 AI 对话记忆并保留可见聊天记录。"""
        if self._agent_page is page:
            return
        session = self._agent_sessions.get(page.workspace.id)
        try:
            if session is None:
                session = self._agent_session_factory(page.workspace)
                self._agent_sessions[page.workspace.id] = session
            if isinstance(session, BackendSession):
                self._page_action(
                    page, lambda: session.reset("reset"), lambda _: self._memory_cleared(page),
                    lambda error: self.status_label.setText(f"无法重置对话：{error}"),
                )
                return
            session.reset_dialogue()
        except (ValueError, RuntimeError, OSError) as error:
            self.status_label.setText(f"无法重置对话：{error}")
            return
        self._memory_cleared(page)

    def _memory_cleared(self, page):
        page.context_messages = ()
        page.chat_panel.add_message("已重置对话记忆。保留当前扫描进度、修改模式和聊天记录。", is_user=False)
        self.save_session_page(page)

    def handle_new_run(self, page: GameSessionPage, *, new_goal: bool = False) -> None:
        """清空上一局数据并提示用户重新描述目标，完成后返回空。"""
        agent_busy = self._agent_worker is not None
        apply_busy = self._apply_worker is not None
        if agent_busy or apply_busy or self._validation_worker is not None:
            page.chat_panel.add_message(
                "当前还有一个操作正在进行，请等它结束后再切换到新对局。",
                is_user=False,
            )
            return
        workspace = page.workspace
        session = self._agent_sessions.get(workspace.id)
        if session is None:
            try:
                session = self._agent_session_factory(workspace)
                self._agent_sessions[workspace.id] = session
            except (ValueError, RuntimeError, OSError) as error:
                page.chat_panel.add_message(f"无法切换到新对局：{error}", is_user=False)
                return
        page.modifier_panel.unlock()
        if isinstance(session, BackendSession):
            self._page_action(
                page, lambda: session.reset("goal" if new_goal else "run"),
                lambda _: self._run_cleared(page, session, new_goal),
                lambda error: self.status_label.setText(f"无法清理上一任务：{error}"),
            )
            return
        try:
            if new_goal:
                session.start_new_goal()
            else:
                session.start_new_run()
        except (OSError, RuntimeError, ValueError) as error:
            self.status_label.setText(f"无法清理上一任务：{error}")
            return
        self._run_cleared(page, session, new_goal)

    def _run_cleared(self, page, session, new_goal):
        latest = None
        page.modification_intent = ""
        page.chat_panel.usage_label.hide()
        page.chat_panel.hide_live_view()
        page.chat_panel.live_button.hide()
        page.chat_panel.activity.hide()
        page.save_baseline = None
        page.save_observation = ""
        page.chat_panel.save_compare_action.setText("记录普通对局存档")
        page.context_messages = ()
        if new_goal:
            page.chat_panel.add_message(
                "已清空上个目标的扫描和对话记忆，本局修改器仍然保留。请告诉我新的修改目标。",
                is_user=False,
            )
            self.save_session_page(page)
            self.status_label.setText("等待新的修改目标")
            return
        page.modifier_panel.discard_drafts()
        lister = getattr(self._session_service(session), "list_modifiers", None)
        if callable(lister):
            try:
                modifiers = lister()
                if modifiers:
                    latest = max(modifiers, key=lambda item: item.created_at)
            except (OSError, RuntimeError, ValueError):
                latest = None
        if latest is not None:
            page.modifier_panel.set_library(modifiers, latest.id)
            page.modifier_panel.show_definition(latest)
        else:
            page.modifier_panel.show_empty()
        if latest is not None:
            message = (
                "已记录：你开始了新的一局。上一局的临时地址已经失效，"
                "但可重复使用的定位规则已经保留。请先确认右侧当前数值，再重新验证或应用。"
            )
        else:
            message = (
                "已记录：你开始了新的一局。\n"
                "上一局记录的数据和修改器已经失效，我也不会再使用上一局的旧数据。"
                "请重新告诉我当前想修改的数值。"
            )
        page.chat_panel.add_message(message, is_user=False)
        if self.current_session is page:
            self.status_label.setText("已切换到新对局，等待你重新描述目标")
        self.save_session_page(page)

    @staticmethod
    def _page_is_alive(page: GameSessionPage | None) -> bool:
        """判断会话页面底层控件是否仍然存在，返回布尔值。"""
        return page is not None and isValid(page)

    def _start_token_drain(self) -> None:
        """启动界面侧的流式文本取用定时器，完成后返回空。"""
        self._token_drain_timer.start()

    def _stop_token_drain(self) -> None:
        """停止流式文本取用定时器并清空残留，完成后返回空。"""
        self._token_drain_timer.stop()

    def drain_agent_tokens(self) -> None:
        """从后台工作线程取走缓存的流式文本并显示，完成后返回空。"""
        worker = self._agent_worker
        if worker is None:
            self._token_drain_timer.stop()
            return
        text = worker.drain_tokens()
        page = self._agent_page
        if self._page_is_alive(page):
            page.chat_panel.activity.consume(worker.activity.drain())
            if text:
                page.chat_panel.append_stream(text)
        if self._confirming_write:
            return
        request = worker.next_write_prompt()
        if request is not None:
            preview, response = request
            self._confirming_write = True
            approved = False
            try:
                if page is self.current_session:
                    page.chat_panel.activity.set_notice("等待你确认改动")
                    approved = confirm_write(self, preview)
            finally:
                if worker is self._agent_worker and self._page_is_alive(page):
                    page.chat_panel.activity.set_notice("")
                response.set_result(approved and worker is self._agent_worker)
                self._confirming_write = False

    def finish_agent_turn(self, result: AgentTurnResult) -> None:
        """结束流式回复并显示生成结果，完成后返回空。"""
        self.drain_agent_tokens()
        self._stop_token_drain()
        page = self._agent_page if self._page_is_alive(self._agent_page) else None
        if page is not None:
            page.chat_panel.finish_stream(result.reply)
            if result.metrics is not None:
                label = page.chat_panel.usage_label
                label.setText(result.metrics.summary())
                label.setToolTip(result.metrics.details())
                label.show()
            page.remember_exchange(self._agent_input.strip(), result.reply)
            page.chat_panel.set_busy(False)
            if result.modifier is not None:
                session = self._agent_sessions.get(page.workspace.id)
                if session is not None and hasattr(self._session_service(session), "list_modifiers"):
                    page.modifier_panel.remember_draft()
                    page.modifier_panel.set_library(self._session_service(session).list_modifiers(), result.modifier.id)
                page.modifier_panel.show_definition(result.modifier)
                if self.current_session is page:
                    if result.modifier.persistence_status is PersistenceStatus.CANDIDATE:
                        self.status_label.setText("已保存待验证规则，请先试用，再完成两次重启验证")
                    elif result.modifier.persistence_status in (PersistenceStatus.VERIFYING, PersistenceStatus.STABLE):
                        self.status_label.setText(result.modifier.persistence_text())
                    else:
                        self.status_label.setText("修改器已生成，请在右侧输入新数值并应用")
            elif page.modifier_panel.current_definition is None:
                page.modifier_panel.show_waiting_result(
                    "这一轮还没有生成修改器，请根据左侧对话继续补充当前数值。"
                )
                if self.current_session is page:
                    self.status_label.setText("AI 正在继续引导你完成修改器")
            elif self.current_session is page:
                self.status_label.setText(f"当前游戏：{page.workspace.name} · 本轮已完成")
        if page is not None:
            definition = page.modifier_panel.current_definition
            session = self._agent_sessions.get(page.workspace.id)
            if definition is not None and session is not None:
                reader = getattr(self._session_service(session), "pending_effect_check_id", None)
                if callable(reader):
                    check_id = reader(definition.id)
                    page.modifier_panel.show_effect_check(check_id)
                    if check_id and isinstance(session, GameAgentSession):
                        session.note_effect("等待玩家确认效果")
            self.save_session_page(page)
        self._agent_page = None
        self._agent_worker = None
        self._agent_input = ""

    def fail_agent_turn(self, message: str) -> None:
        """结束流式回复、显示失败原因并恢复输入，完成后返回空。"""
        self.drain_agent_tokens()
        self._stop_token_drain()
        page = self._agent_page if self._page_is_alive(self._agent_page) else None
        if page is not None:
            page.chat_panel.cancel_stream()
            page.chat_panel.set_busy(False, "本轮未完成 · 操作记录")
            page.chat_panel.add_message(message, is_user=False)
            if page.modifier_panel.current_definition is None:
                page.modifier_panel.show_waiting_result("分析没有完成，右侧暂未生成修改器。")
        if page is not None:
            # 这一轮没做成，必须让下一轮知道，否则模型会重新开始、重复同样的调用。
            self._note_interrupted(page)
            self.save_session_page(page)
        self._agent_page = None
        self._agent_worker = None
        self._agent_input = ""
        self.status_label.setText("AI 分析未完成")

    def cancel_agent_turn(self) -> None:
        """请求停止当前一轮 AI 分析，完成后返回空。"""
        worker = self._agent_worker
        if worker is None:
            return
        worker.cancel()
        self.status_label.setText("正在停止本轮分析")

    def finish_cancelled_turn(self) -> None:
        """结束被中止的一轮并记录中断状态，完成后返回空。"""
        self.drain_agent_tokens()
        self._stop_token_drain()
        page = self._agent_page if self._page_is_alive(self._agent_page) else None
        if page is not None:
            page.chat_panel.cancel_stream()
            page.chat_panel.set_busy(False, "已停止 · 操作记录")
            page.chat_panel.add_message(
                "已停止本轮分析。已经完成的步骤记下来了，你可以直接接着说。",
                is_user=False,
            )
            self._note_interrupted(page)
            self.save_session_page(page)
        worker = self._agent_worker
        self._agent_page = None
        self._agent_worker = None
        self._agent_input = ""
        if worker is not None and worker.isRunning():
            # 工具线程可能还在收尾，等它真正退出再放开下一轮。
            self._cancelled_worker = worker
            worker.finished.connect(self._release_cancelled_worker)
        self.status_label.setText("本轮分析已停止")

    def _release_cancelled_worker(self) -> None:
        """被取消的线程真正结束后放开下一轮，避免并发改写共享会话状态。"""
        worker = self._cancelled_worker
        self._cancelled_worker = None
        if worker is not None:
            worker.deleteLater()
        page = self.current_session
        if page is not None:
            page.chat_panel.set_busy(False)

    def _note_interrupted(self, page: GameSessionPage) -> None:
        """把中断记进该游戏的任务状态，失败时不影响界面，完成后返回空。"""
        session = self._agent_sessions.get(page.workspace.id)
        recorder = getattr(session, "note_interrupted", None)
        if not callable(recorder):
            return
        try:
            recorder()
        except (ValueError, RuntimeError, OSError):
            return

    def open_experience_packs(self) -> None:
        """打开当前游戏的经验包管理窗口，完成后返回空。"""
        workspace = self.current_workspace
        if workspace is None:
            return
        service = self._pack_services.get(workspace.id)
        if service is None:
            try:
                service = self._pack_service_factory(workspace)
            except (ValueError, RuntimeError, OSError) as error:
                QMessageBox.warning(self, "无法打开经验包", str(error))
                return
            self._pack_services[workspace.id] = service
        dialog = ExperiencePackDialog(service, workspace.name, self)
        dialog.exec()

    def open_backups(self, page: GameSessionPage) -> None:
        if not self._write_manifest_reader:
            self.status_label.setText("未配置写入记录")
            return
        if any((self._agent_worker, self._validation_worker, self._apply_worker, self._campaign_worker)):
            self.status_label.setText("当前还有操作正在进行，请结束后打开备份")
            return
        page.modifier_panel.unlock()
        try:
            service = self._workspace_service(page)
            dialog = BackupDialog(page.workspace, self._write_manifest_reader, service.restore_file_backup, self)
            dialog.exec()
            dialog.deleteLater()
        except (ValueError, RuntimeError, OSError) as error:
            self.status_label.setText(f"无法打开备份：{error}")

    def open_model_settings(self) -> None:
        """打开模型设置并保存模型及密钥，完成后返回空。"""
        api_keys = self._api_key_store.load_all(preset.preset_id for preset in MODEL_PRESETS)
        dialog = ModelSettingsDialog(
            current=self._settings,
            api_keys=api_keys,
            parent=self,
            manifest_reader=self._write_manifest_reader,
            data_directory_text=self._data_directory_text,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self._settings = dialog.selected_settings()
        self._settings_store.save(self._settings)
        self.model_chip.setText(self._settings.display_name)
        if not dialog.api_key_was_skipped() and dialog.selected_api_key():
            try:
                self._api_key_store.save_key(self._settings.preset_id, dialog.selected_api_key())
            except RuntimeError as error:
                QMessageBox.warning(self, "API Key 保存失败", str(error))
        self.status_label.setText(f"当前模型：{self._settings.display_name}")

    def validate_persistent_modifier(self) -> None:
        """询问当前画面数值并在后台验证持久定位，完成后返回空。"""
        page = self.current_session
        workspace = self.current_workspace
        if page is None or workspace is None:
            return
        definition = page.modifier_panel.current_definition
        if definition is None:
            page.modifier_panel.set_apply_busy(False, "没有可验证的修改器")
            return
        if page is self._agent_page:
            self.status_label.setText("请等 AI 完成本轮操作再验证")
            return
        if self._validation_worker is not None and self._validation_worker.isRunning():
            page.modifier_panel.set_apply_busy(False, "上一次验证仍在进行，请稍等")
            return
        if self._apply_worker is not None:
            page.modifier_panel.set_apply_busy(False, "正在写入游戏，请稍后再验证")
            return
        current_values = self._ask_current_values(definition)
        if current_values is None:
            return

        session = self._agent_sessions.get(workspace.id)
        if session is None:
            try:
                session = self._agent_session_factory(workspace)
            except (ValueError, RuntimeError, OSError) as error:
                page.modifier_panel.set_apply_busy(False, f"无法验证：{error}")
                return
            self._agent_sessions[workspace.id] = session
        page.modifier_panel.unlock()
        page.modifier_panel.remember_draft()
        page.modifier_panel.set_apply_busy(True, "正在核对当前数值和定位结果……")
        worker = ModifierValidationWorker(
            service=self._session_service(session),
            modifier_id=definition.id,
            current_values=current_values,
            async_runner=self._async_runner,
            parent=self,
        )
        worker.completed.connect(
            self.finish_persistent_validation,
            Qt.ConnectionType.QueuedConnection,
        )
        worker.failed.connect(
            self.fail_persistent_validation,
            Qt.ConnectionType.QueuedConnection,
        )
        worker.finished.connect(worker.deleteLater)
        self._validation_worker = worker
        self._validation_page = page
        worker.start()

    def _ask_current_values(
        self,
        definition: ModifierDefinition,
    ) -> dict[str, ModifierScalar] | None:
        """逐项询问游戏当前显示值，取消时返回空值。"""
        values: dict[str, ModifierScalar] = {}
        for field in definition.fields:
            prompt = (
                f"请输入游戏画面中当前显示的{field.label}，"
                "这是用于核对的旧数值，不是你想改成的新数值。"
            )
            if field.value_type is ModifierValueType.BOOLEAN:
                options = ["否", "是"]
                choice, accepted = QInputDialog.getItem(
                    self,
                    "核对当前数值",
                    prompt,
                    options,
                    0,
                    False,
                )
                if not accepted:
                    return None
                value: ModifierScalar = choice == "是"
            else:
                text, accepted = QInputDialog.getText(
                    self,
                    "核对当前数值",
                    prompt,
                )
                if not accepted:
                    return None
                try:
                    value = (
                        int(text.strip())
                        if field.value_type is ModifierValueType.INTEGER
                        else (
                            float(text.strip())
                            if field.value_type is ModifierValueType.FLOAT
                            else text
                        )
                    )
                    field.validate(value)
                except ValueError as error:
                    QMessageBox.warning(self, "数值格式不正确", str(error))
                    return None
            values[field.key] = value
        return values

    def finish_persistent_validation(self, result: ModifierValidationResult) -> None:
        """显示验证结果并刷新右侧持久状态，完成后返回空。"""
        page = self._validation_page
        if page is not None:
            page.modifier_panel.show_definition(result.modifier)
            page.modifier_panel.set_apply_busy(False, result.message)
            page.chat_panel.add_message(result.message, is_user=False)
            self.status_label.setText("持久化验证完成")
            self.save_session_page(page)
        self._validation_page = None
        self._validation_worker = None

    def fail_persistent_validation(self, message: str) -> None:
        """显示验证失败原因并恢复按钮，完成后返回空。"""
        page = self._validation_page
        if page is not None:
            page.modifier_panel.set_apply_busy(False, message)
            page.chat_panel.add_message(message, is_user=False)
            self.save_session_page(page)
        self.status_label.setText("持久化验证未通过")
        self._validation_page = None
        self._validation_worker = None

    def apply_modifier_values(
        self,
        values: dict[str, ModifierScalar],
        quiet: bool = False,
    ) -> None:
        """在后台把右侧数值真正写入游戏，更新完成后返回空。"""
        page = self.current_session
        workspace = self.current_workspace
        if page is None or workspace is None:
            return
        definition = page.modifier_panel.current_definition
        if definition is None:
            if not quiet:
                page.modifier_panel.set_apply_busy(False, "没有可应用的修改器")
            return
        if page is self._agent_page and not quiet:
            self.status_label.setText("请等 AI 完成本轮操作再应用")
            return
        if self._apply_worker is not None:
            if not quiet:
                page.modifier_panel.set_apply_busy(False, "上一次修改仍在执行，请稍等")
            return
        if self._validation_worker is not None and self._validation_worker.isRunning():
            if not quiet:
                page.modifier_panel.set_apply_busy(False, "正在验证修改器，请稍等")
            return

        agent_session = self._agent_sessions.get(workspace.id)
        if agent_session is None:
            try:
                agent_session = self._agent_session_factory(workspace)
            except (ValueError, RuntimeError, OSError) as error:
                page.modifier_panel.set_apply_busy(False, f"无法应用：{error}")
                return
            self._agent_sessions[workspace.id] = agent_session

        labels = "、".join(
            field.label for field in definition.fields if field.key in values
        )
        if not quiet:
            page.modifier_panel.unlock()
            page.modifier_panel.show_effect_check(None)
            page.modifier_panel.set_apply_busy(True, "正在写入游戏并读回验证……")
        self._apply_quiet = quiet
        worker = ModifierApplyWorker(
            service=self._session_service(agent_session),
            modifier_id=definition.id,
            values=values,
            intent=f"修改 {labels or definition.name}",
            async_runner=self._async_runner,
            quiet=quiet,
            parent=self,
        )
        worker.completed.connect(
            self.finish_modifier_apply,
            Qt.ConnectionType.QueuedConnection,
        )
        worker.failed.connect(
            self.fail_modifier_apply,
            Qt.ConnectionType.QueuedConnection,
        )
        worker.finished.connect(worker.deleteLater)
        self._apply_worker = worker
        self._apply_page = page
        worker.start()

    def record_modifier_effect(self, page: GameSessionPage, effective: bool) -> None:
        """用玩家在游戏中的观察完成试用。"""
        panel = page.modifier_panel
        definition = panel.current_definition
        check_id = panel.effect_check_id
        session = self._agent_sessions.get(page.workspace.id)
        if definition is None or check_id is None or session is None:
            return
        def finished(result):
            if isinstance(session, GameAgentSession):
                session.note_effect("玩家已确认生效" if effective else "玩家已确认无效果")
            panel.current_definition = result.modifier
            panel.show_effect_check(None)
            panel.set_apply_busy(False, result.message)
            page.chat_panel.add_message(result.message, is_user=False)
            self.save_session_page(page)

        self._page_action(
            page, lambda: self._session_service(session).record_modifier_effect(definition.id, check_id, effective),
            finished, lambda error: panel.set_apply_busy(False, str(error)),
        )

    def finish_modifier_apply(self, result: ModificationResult) -> None:
        """显示实际写入结果并恢复修改器按钮，完成后返回空。"""
        page = self._apply_page
        quiet = self._apply_quiet
        self._apply_quiet = False
        if quiet:
            if not result.success and page is not None:
                page.modifier_panel.unlock()
                page.modifier_panel.set_apply_busy(False, result.message)
                page.chat_panel.add_message(
                    f"锁定写入没有成功，已经自动取消锁定：{result.message}",
                    is_user=False,
                )
                self.status_label.setText("锁定写入失败")
                self.save_session_page(page)
            self._apply_page = None
            self._apply_worker = None
            return
        message = result.message
        status = "写入已读回" if result.success else "修改失败"
        if result.effect_check_id is not None:
            message = "已写入并读回。请回到游戏检查实际效果，再点击右侧的确认按钮。"
            status = "等待确认游戏内效果"
        if page is not None:
            page.modifier_panel.show_effect_check(result.effect_check_id)
            session = self._agent_sessions.get(page.workspace.id)
            if result.effect_check_id and isinstance(session, GameAgentSession):
                session.note_effect("等待玩家确认效果")
            page.modifier_panel.set_apply_busy(False, message)
            page.chat_panel.add_message(message, is_user=False)
        self.status_label.setText(status)
        if page is not None:
            self.save_session_page(page)
        self._apply_page = None
        self._apply_worker = None

    def fail_modifier_apply(self, message: str) -> None:
        """显示写入失败原因并恢复按钮，完成后返回空。"""
        page = self._apply_page
        quiet = self._apply_quiet
        self._apply_quiet = False
        if quiet:
            if page is not None:
                page.modifier_panel.unlock()
                page.modifier_panel.set_apply_busy(False, message)
                page.chat_panel.add_message(
                    f"锁定写入没有成功，已经自动取消锁定：{message}",
                    is_user=False,
                )
                self.save_session_page(page)
            self.status_label.setText("锁定写入失败")
            self._apply_page = None
            self._apply_worker = None
            return
        if page is not None:
            page.modifier_panel.set_apply_busy(False, message)
            page.chat_panel.add_message(message, is_user=False)
        self.status_label.setText("修改没有完成")
        if page is not None:
            self.save_session_page(page)
        self._apply_page = None
        self._apply_worker = None

    def handle_lock_changed(self, checked: bool) -> None:
        """按锁定开关启动或停止周期重写，完成后返回空。"""
        if checked:
            self._lock_timer.start()
            self.status_label.setText("已锁定，游戏把数值改回去时会自动重写")
            return
        self._lock_timer.stop()
        self.status_label.setText("已取消锁定")

    def apply_locked_values(self) -> None:
        """按固定间隔把锁定的数值重新写回游戏，完成后返回空。"""
        page = self.current_session
        if page is None or not page.modifier_panel.is_locked:
            self._lock_timer.stop()
            return
        if page.modifier_panel.current_definition is None:
            page.modifier_panel.unlock()
            self._lock_timer.stop()
            return
        if self._apply_worker is not None:
            return
        try:
            values = page.modifier_panel.collect_values()
        except ValueError as error:
            page.modifier_panel.unlock()
            page.modifier_panel.set_apply_busy(False, f"锁定已取消：{error}")
            self._lock_timer.stop()
            return
        self.apply_modifier_values(values, quiet=True)

    def closeEvent(self, event: QCloseEvent) -> None:
        """保存全部会话并等待后台线程结束，完成后返回空。"""
        self._stop_token_drain()
        self._lock_timer.stop()
        if not self._closing and self._agent_worker is not None and self._agent_worker.isRunning():
            # 关闭窗口时正在分析的这一轮同样算「没做完」，要让下次启动知道。
            self._agent_worker.cancel()
            if self._agent_page is not None:
                self._note_interrupted(self._agent_page)
        workers = (
            self._agent_worker, self._cancelled_worker, self._apply_worker,
            self._validation_worker, self._campaign_worker,
        )
        if self._page_jobs or any(worker is not None and worker.isRunning() for worker in workers):
            # 在事件循环里等取消回执或已确认的写入收尾，不阻塞重绘或反复保存会话。
            event.ignore()
            self._closing = True
            self.setEnabled(False)
            self.status_label.setText("正在完成后台操作，稍后自动关闭")
            QTimer.singleShot(100, self, self.close)
            return
        active_page = self.current_session
        for _workspace, page in self._sessions_by_workspace_id.values():
            if page is not active_page:
                self.save_session_page(page)
        if active_page is not None:
            self.save_session_page(active_page)
        self._async_runner.shutdown()
        event.accept()
        super().closeEvent(event)
