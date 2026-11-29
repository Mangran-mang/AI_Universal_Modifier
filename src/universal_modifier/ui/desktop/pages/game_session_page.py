"""单个游戏独立使用的聊天和修改器页面。"""

from collections.abc import Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QSplitter, QVBoxLayout, QWidget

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
    ) -> None:
        """为指定游戏创建独立页面，初始化后返回空。"""
        super().__init__(parent)
        self.workspace = workspace
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.chat_panel = ChatPanel()
        self.modifier_panel = ModifierPanel()
        self.splitter.addWidget(self.chat_panel)
        self.splitter.addWidget(self.modifier_panel)
        self.splitter.setSizes([720, 340])
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        layout.addWidget(self.splitter)
        if restored_messages:
            self.chat_panel.update_workspace_identity(workspace)
            self.chat_panel.restore_messages(restored_messages)
        else:
            self.chat_panel.set_workspace(workspace)
        self.chat_panel.new_run_requested.connect(self.forward_new_run)

    def forward_new_run(self) -> None:
        """把新对局请求连同当前页面发送给主窗口，完成后返回空。"""
        self.new_run_requested.emit(self)
