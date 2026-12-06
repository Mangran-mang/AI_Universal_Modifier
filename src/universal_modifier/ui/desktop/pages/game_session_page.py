"""单个游戏独立使用的聊天和修改器页面。"""

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QSplitter, QVBoxLayout, QWidget

from universal_modifier.domain.models.conversation import MessageRole
from universal_modifier.domain.models.session_archive import (
    MAX_CONTEXT_MESSAGE_CHARS,
    MAX_CONTEXT_MESSAGES,
    SessionMessage,
)
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.ui.desktop.panels.chat_panel import ChatPanel
from universal_modifier.ui.desktop.panels.modifier_panel import ModifierPanel


class GameSessionPage(QWidget):
    """保存一个游戏自己的对话和修改器界面状态。"""

    new_run_requested = Signal(object)

    def __init__(
        self,
        workspace: GameWorkspace,
        restored_messages: Sequence[tuple[str, bool]] | None = None,
        parent: QWidget | None = None,
        *,
        context_messages: tuple[SessionMessage, ...] = (),
    ) -> None:
        """为指定游戏创建独立页面，初始化后返回空。"""
        super().__init__(parent)
        self.workspace = workspace
        self.save_baseline: dict[str, str] | None = None
        self.save_observation = ""
        # 本次任务的修改意图：persistent（做成可复用修改器）/ single（只改一次）。
        # 由界面在第一次修改前问一次，之后一直沿用，避免反复口头解释。
        self.modification_intent = ""
        self.context_messages = context_messages
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setHandleWidth(1)
        self.splitter.setChildrenCollapsible(False)
        self.chat_panel = ChatPanel()
        self.modifier_panel = ModifierPanel()
        self.splitter.addWidget(self.chat_panel)
        self.splitter.addWidget(self.modifier_panel)
        self.splitter.setSizes([820, 312])
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        layout.addWidget(self.splitter)
        if restored_messages:
            self.chat_panel.update_workspace_identity(workspace)
            self.chat_panel.restore_messages(restored_messages)
        else:
            self.chat_panel.set_workspace(workspace)
        self.chat_panel.new_run_requested.connect(self.forward_new_run)

    def remember_exchange(self, user_input: str, reply: str) -> None:
        """保留最近完成的问答，供重启后恢复 AI 记忆。"""
        self.context_messages = (
            *self.context_messages,
            SessionMessage(MessageRole.USER, user_input[:MAX_CONTEXT_MESSAGE_CHARS]),
            SessionMessage(MessageRole.ASSISTANT, reply[:MAX_CONTEXT_MESSAGE_CHARS]),
        )[-MAX_CONTEXT_MESSAGES:]

    def forward_new_run(self) -> None:
        """把新对局请求连同当前页面发送给主窗口，完成后返回空。"""
        self.new_run_requested.emit(self)
