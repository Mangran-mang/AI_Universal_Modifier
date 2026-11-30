"""中间引导式对话面板。"""

from collections.abc import Sequence

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from universal_modifier.domain.models.workspace import GameWorkspace

# 流式文本合并渲染间隔：模型每秒可能推送上百个片段，
# 逐个 setText 会让 QLabel 在 QScrollArea 里反复重排，严重时出现原生崩溃。
STREAM_RENDER_INTERVAL_MS = 60


class MessageInput(QPlainTextEdit):
    """支持回车发送、Shift 加回车换行的输入框。"""

    submitted = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """处理键盘事件，发送或换行后返回空。"""
        is_enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        is_shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if is_enter and not is_shift:
            self.submitted.emit()
            return
        super().keyPressEvent(event)


class ChatPanel(QFrame):
    """展示对话消息并收集用户的修改目标。"""

    message_sent = Signal(str)
    new_run_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        """构建消息区和输入区，初始化后返回空。"""
        super().__init__(parent)
        self.setObjectName("Panel")
        self.setMinimumWidth(420)
        self.workspace: GameWorkspace | None = None
        self._message_history: list[tuple[str, bool]] = []
        self._stream_row: QWidget | None = None
        self._stream_label: QLabel | None = None
        self._stream_text = ""
        self._pending_stream_text = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 22, 20, 18)
        layout.setSpacing(12)

        eyebrow = QLabel("02  AI 制作助手")
        eyebrow.setObjectName("PanelEyebrow")
        title = QLabel("告诉我你想修改什么")
        title.setObjectName("PanelTitle")
        self.hint = QLabel("当前游戏的独立会话")
        self.hint.setObjectName("Description")
        self.game_tip = QLabel()
        self.game_tip.setObjectName("GameTip")
        self.game_tip.setWordWrap(True)
        self.game_tip.hide()
        self.new_run_button = QPushButton("我开了新一局")
        self.new_run_button.setObjectName("SmallButton")
        self.new_run_button.setToolTip("重开对局后点击，清空上一局记录的数据和修改器")
        self.new_run_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_run_button.setFixedSize(112, 26)
        self.new_run_button.clicked.connect(self.new_run_requested.emit)
        self.new_run_button.hide()
        layout.addWidget(eyebrow)
        layout.addWidget(title)
        status_row = QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.addWidget(self.hint, 1)
        status_row.addWidget(self.new_run_button, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(status_row)
        layout.addWidget(self.game_tip)

        self.scroll_timer = QTimer(self)
        self.scroll_timer.setSingleShot(True)
        self.scroll_timer.timeout.connect(self.scroll_to_bottom)

        self.stream_timer = QTimer(self)
        self.stream_timer.setSingleShot(True)
        self.stream_timer.setInterval(STREAM_RENDER_INTERVAL_MS)
        self.stream_timer.timeout.connect(self.flush_stream)
        self.scroll_area = QScrollArea()
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.message_container = QWidget()
        self.messages_layout = QVBoxLayout(self.message_container)
        self.messages_layout.setContentsMargins(2, 6, 6, 6)
        self.messages_layout.setSpacing(12)
        self.messages_layout.addStretch(1)
        self.scroll_area.setWidget(self.message_container)
        layout.addWidget(self.scroll_area, 1)

        self.busy_label = QLabel()
        self.busy_label.setObjectName("GameTip")
        self.busy_label.setWordWrap(True)
        self.busy_label.hide()
        layout.addWidget(self.busy_label)

        input_frame = QFrame()
        input_layout = QHBoxLayout(input_frame)
        input_layout.setContentsMargins(0, 0, 0, 0)
        input_layout.setSpacing(10)
        self.input = MessageInput()
        self.input.setPlaceholderText("例如：我想修改金币，当前有 500 个……\n回车发送，Shift + 回车换行")
        self.input.setMaximumHeight(76)
        self.send_button = QPushButton("发送")
        self.send_button.setObjectName("SendButton")
        self.send_button.setFixedWidth(76)
        self.send_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_button.clicked.connect(self.send_current_message)
        self.input.submitted.connect(self.send_current_message)
        input_layout.addWidget(self.input, 1)
        input_layout.addWidget(self.send_button, 0, Qt.AlignmentFlag.AlignBottom)
        layout.addWidget(input_frame)

    def _create_message_row(self, text: str, is_user: bool) -> tuple[QWidget, QLabel]:
        """创建一条对齐后的消息气泡，返回消息行和内容标签。"""
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        bubble = QFrame()
        bubble.setObjectName("UserBubble" if is_user else "AssistantBubble")
        bubble.setMaximumWidth(560)
        bubble_layout = QVBoxLayout(bubble)
        bubble_layout.setContentsMargins(14, 10, 14, 12)
        bubble_layout.setSpacing(5)
        role = QLabel("你" if is_user else "AI 制作助手")
        role.setObjectName("BubbleRole")
        content = QLabel(text)
        content.setObjectName("BubbleText")
        content.setMinimumWidth(280 if is_user else 340)
        content.setWordWrap(True)
        content.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        bubble_layout.addWidget(role)
        bubble_layout.addWidget(content)
        if is_user:
            row_layout.addStretch(1)
            row_layout.addWidget(bubble)
        else:
            row_layout.addWidget(bubble)
            row_layout.addStretch(1)
        return row, content

    def add_message(self, text: str, is_user: bool) -> None:
        """追加一条用户或 AI 消息并记入历史，更新后返回空。"""
        row, _content = self._create_message_row(text, is_user)
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, row)
        self._message_history.append((text, is_user))
        self.scroll_timer.start(0)

    def history_snapshot(self) -> list[tuple[str, bool]]:
        """复制当前可见聊天记录，返回文字和用户标识列表。"""
        return list(self._message_history)

    def restore_messages(self, messages: Sequence[tuple[str, bool]]) -> None:
        """根据存档恢复聊天气泡和历史，完成后返回空。"""
        for text, is_user in messages:
            row, _content = self._create_message_row(str(text), bool(is_user))
            self.messages_layout.insertWidget(self.messages_layout.count() - 1, row)
            self._message_history.append((str(text), bool(is_user)))
        self.scroll_timer.start(0)

    def begin_stream(self) -> None:
        """创建一条空的 AI 流式消息气泡，创建后返回空。"""
        if self._stream_row is not None:
            return
        row, content = self._create_message_row("", is_user=False)
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, row)
        self._stream_row = row
        self._stream_label = content
        self._stream_text = ""
        self._pending_stream_text = ""
        self.scroll_timer.start(0)

    def append_stream(self, text: str) -> None:
        """缓存流式文本并按固定间隔刷新气泡，更新后返回空。"""
        if not text:
            return
        if self._stream_row is None:
            self.begin_stream()
        self._pending_stream_text += text
        if not self.stream_timer.isActive():
            self.stream_timer.start()

    def flush_stream(self) -> None:
        """把缓存的流式文本合并写入气泡，完成后返回空。"""
        if not self._pending_stream_text:
            return
        pending = self._pending_stream_text
        self._pending_stream_text = ""
        self._stream_text += pending
        if self._stream_label is not None:
            self._stream_label.setText(self._stream_text)
        self.scroll_timer.start(0)

    def finish_stream(self, final_text: str = "") -> None:
        """结束当前流式消息并用最终文本校准，完成后返回空。"""
        self.flush_stream()
        if self._stream_row is None:
            if final_text.strip():
                self.add_message(final_text, is_user=False)
            return
        complete_text = final_text.strip() or self._stream_text
        if self._stream_label is not None:
            self._stream_label.setText(complete_text)
        if complete_text:
            self._message_history.append((complete_text, False))
        self._stream_row = None
        self._stream_label = None
        self._stream_text = ""
        self._pending_stream_text = ""
        self.scroll_timer.start(0)

    def cancel_stream(self) -> None:
        """保留已收到的部分流式文本并结束消息，完成后返回空。"""
        self.flush_stream()
        self._stream_row = None
        self._stream_label = None
        self._stream_text = ""
        self._pending_stream_text = ""
        self.scroll_timer.start(0)

    def scroll_to_bottom(self) -> None:
        """把消息滚动条移动到最新位置，完成后返回空。"""
        scrollbar = self.scroll_area.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def update_workspace_identity(self, workspace: GameWorkspace) -> None:
        """同步游戏名称并显示游戏运行提示，更新完成后返回空。"""
        self.workspace = workspace
        self.hint.setText(f"当前游戏：{workspace.name} · 独立会话")
        self.game_tip.setText(
            "游戏运行提示：如果这是肉鸽类游戏，局外通常没有局内货币数据。"
            "重开一局后，上一局记录的数据和修改器会失效，请点击“我开了新一局”清空。"
        )
        self.game_tip.show()
        self.new_run_button.show()

    def set_workspace(self, workspace: GameWorkspace) -> None:
        """为当前游戏开启独立会话并发送首句引导，完成后返回空。"""
        self.update_workspace_identity(workspace)
        self.add_message(
            f"这里是「{workspace.name}」的独立会话，之后的对话都会保存于此。\n请告诉我：你想修改的物品或游戏币叫什么名字？\n例如“金币”“钻石”“木材”。如果知道当前数值，也可以一起发给我。",
            is_user=False,
        )

    def rename_workspace(self, workspace: GameWorkspace) -> None:
        """更新会话名称和类型并写入会话记录，完成后返回空。"""
        self.update_workspace_identity(workspace)
        self.add_message(f"会话名称已更新为「{workspace.name}」。", is_user=False)

    def send_current_message(self) -> None:
        """读取并发送非空输入，清空输入框后返回空。"""
        if not self.send_button.isEnabled():
            return
        text = self.input.toPlainText().strip()
        if not text:
            return
        self.input.clear()
        self.add_message(text, is_user=True)
        self.message_sent.emit(text)

    def set_busy(self, busy: bool, status_text: str = "") -> None:
        """切换等待状态并显示进度文字，更新完成后返回空。"""
        self.input.setEnabled(not busy)
        self.send_button.setEnabled(not busy)
        self.new_run_button.setEnabled(not busy)
        if busy:
            self.busy_label.setText(status_text or "正在处理，请稍等……")
            self.busy_label.show()
        else:
            self.busy_label.hide()
            self.input.setFocus()
