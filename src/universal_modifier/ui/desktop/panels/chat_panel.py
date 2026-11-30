"""中间引导式对话面板。"""

from collections.abc import Sequence
from math import ceil

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QKeyEvent, QTextOption, QWheelEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from universal_modifier.domain.models.session_archive import MAX_ARCHIVE_MESSAGES
from universal_modifier.domain.models.workspace import GameWorkspace

# 流式文本合并渲染间隔：模型每秒可能推送上百个片段，
# 逐个 setText 会让 QLabel 在 QScrollArea 里反复重排，严重时出现原生崩溃。
STREAM_RENDER_INTERVAL_MS = 60
HISTORY_PAGE_SIZE = 24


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


class MessageText(QTextEdit):
    """按气泡宽度换行并保留可复制的原文。"""

    def __init__(self, text: str) -> None:
        super().__init__()
        self.setObjectName("BubbleText")
        self.setReadOnly(True)
        self.setTabChangesFocus(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDocumentMargin(0)
        policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setPlainText(text)

    def setPlainText(self, text: str) -> None:
        super().setPlainText(text)
        self.updateGeometry()

    def heightForWidth(self, width: int) -> int:
        document = self.document()
        document.setTextWidth(max(1, width))
        return ceil(document.size().height())

    def sizeHint(self) -> QSize:
        return QSize(0, self.fontMetrics().height())

    def minimumSizeHint(self) -> QSize:
        return QSize(0, 0)

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()


class ChatPanel(QFrame):
    """展示对话消息并收集用户的修改目标。"""

    message_sent = Signal(str)
    new_run_requested = Signal()
    reset_memory_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        """构建消息区和输入区，初始化后返回空。"""
        super().__init__(parent)
        self.setObjectName("Panel")
        self.setMinimumWidth(420)
        self.workspace: GameWorkspace | None = None
        self._message_history: list[tuple[str, bool]] = []
        self._history_start = 0
        self._history_expanded = False
        self._follow_latest = True
        self._stream_row: QWidget | None = None
        self._stream_body: MessageText | None = None
        self._stream_text = ""
        self._pending_stream_text = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 16)
        layout.setSpacing(10)

        title = QLabel("AI 制作助手")
        title.setObjectName("PanelTitle")
        self.hint = QLabel("当前游戏的独立会话")
        self.hint.setObjectName("Description")
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        self.hint.setWordWrap(True)
        self.game_tip = QLabel()
        self.game_tip.setObjectName("GameTip")
        self.game_tip.setWordWrap(True)
        self.game_tip.hide()
        self.reset_memory_button = QPushButton("重置 AI 记忆")
        self.reset_memory_button.setObjectName("SmallButton")
        self.reset_memory_button.setToolTip("让 AI 忘记此前的对话，聊天记录仍可查看")
        self.reset_memory_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.reset_memory_button.clicked.connect(self.reset_memory_requested.emit)
        self.new_run_button = QPushButton("我开了新一局")
        self.new_run_button.setObjectName("SmallButton")
        self.new_run_button.setToolTip("重开对局后点击，清空上一局记录的数据和修改器")
        self.new_run_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_run_button.clicked.connect(self.new_run_requested.emit)
        self.new_run_button.hide()
        header = QHBoxLayout()
        header.addWidget(title, 1)
        header.addWidget(self.reset_memory_button)
        header.addWidget(self.new_run_button)
        layout.addLayout(header)
        self.older_messages_button = QPushButton()
        self.older_messages_button.setObjectName("SmallButton")
        self.older_messages_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.older_messages_button.clicked.connect(self.show_older_messages)
        self.older_messages_button.hide()
        identity_row = QHBoxLayout()
        identity_row.addWidget(self.hint, 1)
        identity_row.addWidget(self.older_messages_button)
        layout.addLayout(identity_row)
        layout.addWidget(self.game_tip)

        self.stream_timer = QTimer(self)
        self.stream_timer.setSingleShot(True)
        self.stream_timer.setInterval(STREAM_RENDER_INTERVAL_MS)
        self.stream_timer.timeout.connect(self.flush_stream)
        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("ChatHistory")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.message_container = QWidget()
        self.message_container.setObjectName("ChatMessages")
        self.messages_layout = QVBoxLayout(self.message_container)
        self.messages_layout.setContentsMargins(12, 12, 12, 12)
        self.messages_layout.setSpacing(10)
        self.messages_layout.addStretch(1)
        self.scroll_area.setWidget(self.message_container)
        scrollbar = self.scroll_area.verticalScrollBar()
        scrollbar.rangeChanged.connect(self._scroll_range_changed)
        scrollbar.valueChanged.connect(self._scroll_value_changed)
        layout.addWidget(self.scroll_area, 1)

        self.busy_label = QLabel()
        self.busy_label.setObjectName("ChatStatus")
        self.busy_label.setWordWrap(True)
        self.busy_label.hide()
        layout.addWidget(self.busy_label)

        input_frame = QFrame()
        input_layout = QHBoxLayout(input_frame)
        input_layout.setContentsMargins(0, 0, 0, 0)
        input_layout.setSpacing(10)
        self.input = MessageInput()
        self.input.setPlaceholderText("例如：我想修改金币，当前有 500 个")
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
        shortcuts = QLabel("回车发送 · Shift + 回车换行")
        shortcuts.setObjectName("Description")
        layout.addWidget(shortcuts)

    def _create_message_row(self, text: str, is_user: bool) -> tuple[QWidget, MessageText]:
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
        content = MessageText(text)
        bubble_layout.addWidget(role)
        bubble_layout.addWidget(content)
        if is_user:
            row_layout.addStretch(1)
            row_layout.addWidget(bubble, 4)
        else:
            row_layout.addWidget(bubble, 4)
            row_layout.addStretch(1)
        return row, content

    def add_message(self, text: str, is_user: bool) -> None:
        """追加一条用户或 AI 消息并记入历史，更新后返回空。"""
        row, _content = self._create_message_row(text, is_user)
        index = self.messages_layout.count() - (2 if self._stream_row is not None else 1)
        self.messages_layout.insertWidget(index, row)
        self._record_message(text, is_user)

    def _record_message(self, text: str, is_user: bool) -> None:
        self._message_history.append((text, is_user))
        if len(self._message_history) > MAX_ARCHIVE_MESSAGES:
            del self._message_history[0]
            if self._history_start:
                self._history_start -= 1
            else:
                self._remove_oldest_row()
        if not self._history_expanded and len(self._message_history) - self._history_start > HISTORY_PAGE_SIZE:
            self._remove_oldest_row()
            self._history_start += 1
        self._update_history_button()
        self.scroll_to_bottom()

    def _remove_oldest_row(self) -> None:
        row = self.messages_layout.takeAt(0).widget()
        row.hide()
        row.deleteLater()

    def _update_history_button(self) -> None:
        self.older_messages_button.setText(f"查看更早的消息（还有 {self._history_start} 条）")
        self.older_messages_button.setVisible(self._history_start > 0)

    def history_snapshot(self) -> list[tuple[str, bool]]:
        """复制会话保留的聊天记录，包括尚未展开的消息。"""
        return list(self._message_history)

    def restore_messages(self, messages: Sequence[tuple[str, bool]]) -> None:
        """根据存档恢复聊天气泡和历史，完成后返回空。"""
        self._message_history = list(messages[-MAX_ARCHIVE_MESSAGES:])
        self._history_start = max(0, len(self._message_history) - HISTORY_PAGE_SIZE)
        for text, is_user in self._message_history[self._history_start:]:
            row, _content = self._create_message_row(text, is_user)
            self.messages_layout.insertWidget(self.messages_layout.count() - 1, row)
        self._update_history_button()
        self.scroll_to_bottom()

    def show_older_messages(self) -> None:
        """展开前一页消息并滚动到展开处。"""
        start = max(0, self._history_start - HISTORY_PAGE_SIZE)
        if start == self._history_start:
            return
        self._history_expanded = True
        self.scroll_area.verticalScrollBar().setValue(0)
        self._follow_latest = False
        for index, (text, is_user) in enumerate(self._message_history[start:self._history_start]):
            row, _content = self._create_message_row(text, is_user)
            self.messages_layout.insertWidget(index, row)
        self._history_start = start
        self._update_history_button()

    def begin_stream(self) -> None:
        """创建一条空的 AI 流式消息气泡，创建后返回空。"""
        if self._stream_row is not None:
            return
        row, content = self._create_message_row("", is_user=False)
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, row)
        self._stream_row = row
        self._stream_body = content
        self._stream_text = ""
        self._pending_stream_text = ""
        self.scroll_to_bottom()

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
        if self._stream_body is not None:
            self._stream_body.setPlainText(self._stream_text)
        self.scroll_to_bottom()

    def finish_stream(self, final_text: str = "") -> None:
        """结束当前流式消息并用最终文本校准，完成后返回空。"""
        self.flush_stream()
        if self._stream_row is None:
            if final_text.strip():
                self.add_message(final_text, is_user=False)
            return
        complete_text = final_text.strip() or self._stream_text
        if self._stream_body is not None:
            self._stream_body.setPlainText(complete_text)
        if complete_text:
            self._record_message(complete_text, False)
        else:
            self.cancel_stream()
            return
        self._stream_row = None
        self._stream_body = None
        self._stream_text = ""
        self._pending_stream_text = ""
        self.stream_timer.stop()

    def cancel_stream(self) -> None:
        """移除未完成的气泡，让错误提示显示在对话末尾。"""
        self.stream_timer.stop()
        if self._stream_row is not None:
            self.messages_layout.removeWidget(self._stream_row)
            self._stream_row.hide()
            self._stream_row.deleteLater()
        self._stream_row = None
        self._stream_body = None
        self._stream_text = ""
        self._pending_stream_text = ""
        self.scroll_to_bottom()

    def scroll_to_bottom(self) -> None:
        """把消息滚动条移动到最新位置，完成后返回空。"""
        self._follow_latest = True
        scrollbar = self.scroll_area.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _scroll_range_changed(self, _minimum: int, maximum: int) -> None:
        if self._follow_latest:
            self.scroll_area.verticalScrollBar().setValue(maximum)

    def _scroll_value_changed(self, value: int) -> None:
        self._follow_latest = value == self.scroll_area.verticalScrollBar().maximum()

    def update_workspace_identity(self, workspace: GameWorkspace) -> None:
        """同步游戏名称并显示游戏运行提示，更新完成后返回空。"""
        self.workspace = workspace
        self.hint.setText(workspace.name)
        self.game_tip.setText(
            "肉鸽类游戏通常要进入对局才有局内货币数据。重开后请点击“我开了新一局”。"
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
        self.reset_memory_button.setEnabled(not busy)
        if busy:
            self.busy_label.setText(status_text or "正在处理，请稍等……")
            self.busy_label.show()
        else:
            self.busy_label.hide()
            if self.isVisible():
                self.input.setFocus()
