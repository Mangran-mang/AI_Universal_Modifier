"""中间引导式对话面板。"""

from collections.abc import Sequence
from math import ceil
import time

from PySide6.QtCore import QEvent, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QInputMethodEvent, QKeyEvent, QTextCursor, QTextDocument, QTextOption, QWheelEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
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
from universal_modifier.domain.models.task_state import TaskState
from universal_modifier.ui.desktop.panels.activity_panel import ActivityPanel
from universal_modifier.ui.desktop.panels.live_analysis import LiveAnalysis
from universal_modifier.ui.desktop.symbols import symbol
from universal_modifier.ui.desktop.theme import active_palette

# 流式文本合并渲染间隔：模型每秒可能推送上百个片段，
# 逐个 setText 会让 QLabel 在 QScrollArea 里反复重排，严重时出现原生崩溃。
STREAM_RENDER_INTERVAL_MS = 60

# 等待模型产出正文期间显示的占位文案。模型的推理过程一律不外露。
THINKING_TEXT = "思考中…"
# 「思考中」气泡的计时刷新间隔：让玩家看到确实在等，而不是卡死了。
THINKING_TICK_MS = 1000

# 正文是否边生成边显示。关闭时全程只显示「思考中…」，等回复完整后一次性显示，
# 避免玩家看到半句话和中间过程的碎片。
RENDER_STREAM_LIVE = False
HISTORY_PAGE_SIZE = 24
GAME_TIP = "肉鸽游戏的局内货币通常每局重置。想跨局生效，可优先考虑道具基础价格、角色基础属性等固定规则。"

# AI 气泡的最大宽度：约 46 个汉字一行，长文本不至于频繁换行，
# 又不会在超宽屏上拉成一整行难以阅读的长条。
ASSISTANT_BUBBLE_MAX_WIDTH = 640
# 用户气泡按内容收缩，最长不超过这个宽度。
USER_BUBBLE_MAX_WIDTH = 520

# 测量正文高度时预留的余量：QTextEdit 内部会占用少量像素，
# 测量宽度必须比真实排版宽度略窄，否则会少算一行、最后一行被裁掉。
MEASURE_WIDTH_RESERVE = 8
MEASURE_HEIGHT_RESERVE = 4

# AI 回复里常见的轻量 Markdown 标记。整段交给 Qt 的 Markdown 渲染器处理，
# 渲染不了的内容会原样保留，不会丢失信息。
MARKDOWN_EXTENSIONS = "**bold** _italic_ `code` - list"


def _escape_markdown(text: str) -> str:
    """转义会被误当成 Markdown 的字符，返回安全的文本。"""
    return text.replace("\\", "\\\\").replace("`", "\\`").replace("*", "\\*").replace("_", "\\_")


def _preserve_line_breaks(text: str) -> str:
    """把 AI 回复里的单换行转成 Markdown 硬换行，返回处理后的文本。

    Markdown 规范会把段落内的单个换行合并成空格，而 AI 回复大量使用单换行分段，
    不处理的话多段文字会被挤成一整段。行尾补两个空格即可强制换行。
    """
    lines = text.split("\n")
    result = []
    for index, line in enumerate(lines):
        stripped = line.rstrip()
        # 空行本身就是段落分隔；最后一行不需要补空格。
        if not stripped or index == len(lines) - 1:
            result.append(line)
            continue
        # 已经是列表项、标题或引用行时交给 Markdown 自己处理。
        if stripped.startswith(("- ", "* ", "+ ", "#", ">", "|")):
            result.append(line)
            continue
        result.append(stripped + "  ")
    return "\n".join(result)


class MessageInput(QPlainTextEdit):
    """支持回车发送、Shift 加回车换行的输入框。

    Qt 只在文档为空时隐藏占位提示，而中文输入法组词阶段的拼音还在预编辑里、
    没有进入文档，提示会和拼音叠在一起。这里在组词期间主动收起占位提示。
    """

    submitted = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        """初始化输入框并记录被临时收起的占位提示，初始化后返回空。"""
        super().__init__(parent)
        self._suspended_placeholder = ""

    def inputMethodEvent(self, event: QInputMethodEvent) -> None:
        """输入法组词时收起占位提示，组词结束后按内容恢复，返回空。"""
        composing = bool(event.preeditString())
        if composing and self.placeholderText():
            self._suspended_placeholder = self.placeholderText()
            self.setPlaceholderText("")
        elif not composing and self._suspended_placeholder:
            suspended = self._suspended_placeholder
            self._suspended_placeholder = ""
            if not self.toPlainText():
                self.setPlaceholderText(suspended)
        super().inputMethodEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        """处理键盘事件，发送或换行后返回空。"""
        is_enter = event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
        is_shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        if is_enter and not is_shift:
            self.submitted.emit()
            return
        super().keyPressEvent(event)


class MessageText(QTextEdit):
    """按气泡宽度换行并保留可复制的原文，支持渲染轻量 Markdown。"""

    def __init__(self, text: str, *, markdown: bool = False) -> None:
        """按是否渲染 Markdown 初始化正文控件，初始化后返回空。"""
        super().__init__()
        self._markdown = markdown
        self.setObjectName("BubbleText")
        self.setReadOnly(True)
        self.setTabChangesFocus(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        self.document().setDocumentMargin(0)
        # Qt 会在一次布局中试算多种宽度。测量用文档不能改变屏幕上正文的换行。
        self._measure = QTextDocument(self)
        self._measure.setDocumentMargin(0)
        self._measure.setDefaultTextOption(self.document().defaultTextOption())
        policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.set_content(text)

    def set_content(self, text: str) -> None:
        """写入正文并同步测量文档，写入后返回空。"""
        if self._markdown:
            prepared = _preserve_line_breaks(text)
            self.setMarkdown(prepared)
            self._measure.setMarkdown(prepared)
        else:
            self.setPlainText(text)
            self._measure.setPlainText(text)
        self.updateGeometry()

    def plain_text(self) -> str:
        """读取正文纯文本内容，返回不含格式的字符串。"""
        return self.toPlainText()

    def heightForWidth(self, width: int) -> int:
        """按给定宽度返回正文所需高度，返回像素高度。

        QTextEdit 自身会占用少量像素（边框、滚动条槽位），
        测量宽度必须比外部宽度略窄，否则会少算一行、最后一行被裁掉。
        """
        self._measure.setDefaultFont(self.font())
        self._measure.setTextWidth(max(1, width - MEASURE_WIDTH_RESERVE))
        return ceil(self._measure.size().height()) + MEASURE_HEIGHT_RESERVE

    def sizeHint(self) -> QSize:
        """返回尺寸提示：宽度不参与决策，高度按当前宽度下的真实内容计算。"""
        return QSize(0, self.heightForWidth(max(1, self.width())))

    def minimumSizeHint(self) -> QSize:
        """返回最小尺寸提示：高度必须覆盖全部正文，否则视口会被压扁导致裁字。"""
        return QSize(0, self.heightForWidth(max(1, self.width())))

    def wheelEvent(self, event: QWheelEvent) -> None:
        event.ignore()


class BubbleFrame(QFrame):
    """按内容宽度收缩的气泡容器。

    气泡里的正文控件宽度提示固定为 0（换行完全交给布局），
    所以容器必须自己给出宽度，并在宽度变化时重新计算高度，
    否则气泡会被压成细条，或者文字被上下裁掉。
    """

    def __init__(self, content_width: int, parent: QWidget | None = None) -> None:
        """记录期望的内容宽度，初始化后返回空。"""
        super().__init__(parent)
        self._content_width = content_width
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def hasHeightForWidth(self) -> bool:
        """声明高度随宽度变化，返回真。"""
        return True

    def heightForWidth(self, width: int) -> int:
        """按给定宽度计算气泡高度，返回像素高度。"""
        layout = self.layout()
        if layout is None:
            return super().heightForWidth(width)
        margins = layout.contentsMargins()
        inner = max(1, width - margins.left() - margins.right())
        height = margins.top() + margins.bottom()
        widgets = [
            layout.itemAt(index).widget() for index in range(layout.count())
        ]
        visible = [item for item in widgets if item is not None]
        for widget in visible:
            if widget.hasHeightForWidth():
                height += widget.heightForWidth(inner)
            else:
                height += widget.sizeHint().height()
        # 间距只存在于相邻控件之间，最后一个控件后面不能再加。
        if len(visible) > 1:
            height += layout.spacing() * (len(visible) - 1)
        return height

    def sizeHint(self) -> QSize:
        """返回带内容宽度的尺寸提示，宽度由内容长度决定。"""
        return QSize(self._content_width, self.heightForWidth(self._content_width))

    def minimumSizeHint(self) -> QSize:
        """允许气泡在窄窗口中收缩，由行容器按实际宽度计算高度。"""
        return QSize(1, self.heightForWidth(self._content_width))


class MessageRow(QWidget):
    """承载单个气泡的行容器，按可用宽度把高度算准。

    外层滚动区域的布局只会向行询问「给定宽度下你有多高」，
    行必须把这个宽度继续传给气泡，否则气泡会按旧宽度排版，
    出现文字被上下裁切的情况。
    """

    def __init__(self, bubble: QWidget, parent: QWidget | None = None) -> None:
        """把气泡放进水平布局，初始化后返回空。"""
        super().__init__(parent)
        self._bubble = bubble
        policy = QSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def hasHeightForWidth(self) -> bool:
        """声明高度随宽度变化，返回真。"""
        return True

    def heightForWidth(self, width: int) -> int:
        """按给定行宽计算所需高度，返回像素高度。"""
        bubble_width = min(self._bubble.sizeHint().width(), max(1, width))
        return max(1, self._bubble.heightForWidth(bubble_width))

    def sizeHint(self) -> QSize:
        """返回行的尺寸提示，高度取气泡在自身宽度下的高度。"""
        width = self._bubble.sizeHint().width()
        return QSize(width, self._bubble.heightForWidth(width))

    def minimumSizeHint(self) -> QSize:
        """不能以气泡的首选宽度撑开滚动区，否则窄窗口右侧会被截断。"""
        return QSize(1, self.heightForWidth(max(1, self.width())))


class ChatPanel(QFrame):
    """展示对话消息并收集用户的修改目标。"""

    message_sent = Signal(str)
    new_run_requested = Signal()
    reset_memory_requested = Signal()
    stop_requested = Signal()
    live_view_changed = Signal(bool)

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
        self._busy = False
        self._stream_row: QWidget | None = None
        self._stream_body: MessageText | None = None
        self._stream_text = ""
        self._pending_stream_text = ""
        self._thinking_started_at = 0.0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 22, 26, 20)
        layout.setSpacing(12)

        title = QLabel("AI 制作助手")
        title.setObjectName("PanelEyebrow")
        self.hint = QLabel("当前游戏的独立会话")
        self.hint.setObjectName("PanelTitle")
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        self.hint.setWordWrap(True)
        self.game_tip = QLabel()
        self.game_tip.setObjectName("GameTip")
        self.game_tip.setTextFormat(Qt.TextFormat.PlainText)
        self.game_tip.setWordWrap(True)
        self.game_tip.hide()
        more = QPushButton()
        more.setObjectName("IconButton")
        more.setIcon(symbol("more", 18))
        more.setAccessibleName("会话操作")
        more.setToolTip("会话操作")
        more.setCursor(Qt.CursorShape.PointingHandCursor)
        menu = QMenu(more)
        self.save_compare_action = menu.addAction("记录普通对局存档")
        self.save_compare_action.setVisible(False)
        self.new_goal_action = menu.addAction("更换修改目标")
        self.new_goal_action.setToolTip("清空当前扫描，保留本局修改器，重新选择修改模式")
        self.reset_memory_action = menu.addAction("重置对话记忆")
        self.reset_memory_action.setToolTip("让 AI 忘记此前的对话，聊天记录仍可查看")
        self.reset_memory_action.triggered.connect(self.reset_memory_requested.emit)
        more.setMenu(menu)
        self.new_run_button = QPushButton("我开了新一局")
        self.new_run_button.setObjectName("SmallButton")
        self.new_run_button.setIcon(symbol("refresh", 14))
        self.new_run_button.setToolTip("重开对局后点击，清空上一局记录的数据和修改器")
        self.new_run_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.new_run_button.clicked.connect(self.new_run_requested.emit)
        self.new_run_button.hide()
        header = QHBoxLayout()
        header.setSpacing(8)
        identity = QVBoxLayout()
        identity.setSpacing(3)
        identity.addWidget(title)
        identity.addWidget(self.hint)
        header.addLayout(identity, 1)
        self.live_button = QPushButton("展开实况")
        self.live_button.setObjectName("SmallButton")
        self.live_button.clicked.connect(self.show_live_view)
        self.live_button.hide()
        header.addWidget(self.live_button, 0, Qt.AlignmentFlag.AlignTop)
        header.addWidget(self.new_run_button, 0, Qt.AlignmentFlag.AlignTop)
        header.addWidget(more, 0, Qt.AlignmentFlag.AlignTop)
        self.transcript = QWidget()
        transcript_layout = QVBoxLayout(self.transcript)
        transcript_layout.setContentsMargins(0, 0, 0, 0)
        transcript_layout.setSpacing(12)
        transcript_layout.addLayout(header)
        layout.addWidget(self.transcript, 1)
        self.older_messages_button = QPushButton()
        self.older_messages_button.setObjectName("OlderButton")
        self.older_messages_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.older_messages_button.clicked.connect(self.show_older_messages)
        self.older_messages_button.hide()
        transcript_layout.addWidget(self.game_tip)
        transcript_layout.addWidget(self.older_messages_button, 0, Qt.AlignmentFlag.AlignHCenter)

        self.stream_timer = QTimer(self)
        self.stream_timer.setSingleShot(True)
        self.stream_timer.setInterval(STREAM_RENDER_INTERVAL_MS)
        self.stream_timer.timeout.connect(self.flush_stream)
        self.thinking_timer = QTimer(self)
        self.thinking_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.thinking_timer.setInterval(THINKING_TICK_MS)
        self.thinking_timer.timeout.connect(self._tick_thinking)
        self.scroll_area = QScrollArea()
        self.scroll_area.setObjectName("ChatHistory")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.message_container = QWidget()
        self.message_container.setObjectName("ChatMessages")
        self.messages_layout = QVBoxLayout(self.message_container)
        self.messages_layout.setContentsMargins(0, 14, 8, 14)
        self.messages_layout.setSpacing(16)
        self.messages_layout.addStretch(1)
        self.scroll_area.setWidget(self.message_container)
        scrollbar = self.scroll_area.verticalScrollBar()
        scrollbar.rangeChanged.connect(self._scroll_range_changed)
        scrollbar.valueChanged.connect(self._scroll_value_changed)
        transcript_layout.addWidget(self.scroll_area, 1)

        self.usage_label = QLabel()
        self.usage_label.setObjectName("Hint")
        self.usage_label.setWordWrap(True)
        self.usage_label.hide()
        layout.addWidget(self.usage_label)
        self.activity = ActivityPanel()
        self.auto_live = menu.addAction("自动展开分析实况")
        self.auto_live.setCheckable(True)
        self.auto_live.setChecked(True)
        self.motion_action = menu.addAction("显示操作动效")
        self.motion_action.setCheckable(True)
        self.motion_action.setChecked(True)
        self.motion_action.toggled.connect(self.activity.set_motion)
        layout.addWidget(self.activity)

        input_frame = QFrame()
        input_frame.setObjectName("Composer")
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(14, 10, 10, 9)
        input_layout.setSpacing(4)
        self.input = MessageInput()
        self.input.installEventFilter(self)
        self.input.setObjectName("ComposerInput")
        self.input.setAccessibleName("消息")
        self.input.setPlaceholderText("描述你想修改的内容，例如“金币，现在有 500 个”")
        self.input.setFixedHeight(48)
        self.send_button = QPushButton("发送")
        self.send_button.setObjectName("SendButton")
        self.send_button.setIcon(symbol("send", 14, active_palette().on_accent))
        self.send_button.setFixedWidth(78)
        self.send_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_button.clicked.connect(self.send_current_message)
        self.input.submitted.connect(self.send_current_message)
        input_layout.addWidget(self.input)
        shortcuts = QLabel("回车发送 · Shift + 回车换行")
        shortcuts.setObjectName("Hint")
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        footer.addWidget(shortcuts, 1)
        self.latest_button = QPushButton("回到最新消息")
        self.latest_button.setObjectName("SmallButton")
        self.latest_button.clicked.connect(self.scroll_to_bottom)
        self.latest_button.hide()
        footer.addWidget(self.latest_button)
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("SmallButton")
        self.stop_button.setToolTip("停止本轮分析，已完成的步骤会保留")
        self.stop_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.stop_button.clicked.connect(self._request_stop)
        self.stop_button.hide()
        footer.addWidget(self.stop_button)
        footer.addWidget(self.send_button)
        input_layout.addLayout(footer)
        layout.addWidget(input_frame)
        self._composer = input_frame
        self.live = LiveAnalysis(self.activity, self)
        self.live.minimized.connect(self.hide_live_view)
        self.motion_action.toggled.connect(self.live.set_motion)
        self._composer.installEventFilter(self)
        self.input.textChanged.connect(self._update_send_button)
        self._update_send_button()

    def _place_live_view(self):
        self.live.setGeometry(12, 12, self.width() - 24, max(0, self._composer.y() - 24))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "live"):
            self._place_live_view()

    def show_live_view(self):
        if not self.live.isHidden() or (not self._busy and not self.activity.steps.count()):
            return
        self.activity.hide()
        self.live.capture_backdrop(self.transcript)
        self.transcript.setEnabled(False)
        self._place_live_view()
        self.live.show()
        self.live.raise_()
        self.live_view_changed.emit(True)

    def hide_live_view(self):
        if self.live.isHidden():
            return
        self.live.hide()
        self.live.release_backdrop()
        self.transcript.setEnabled(True)
        self.activity.setVisible(self._busy or bool(self.activity.steps.count()))
        self.live_view_changed.emit(False)

    def eventFilter(self, watched, event) -> bool:
        if watched is getattr(self, "_composer", None) and event.type() in (QEvent.Type.Move, QEvent.Type.Resize):
            self._place_live_view()
        if watched is self.input and event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            frame = self.input.parentWidget()
            if frame is not None:
                frame.setProperty("editing", event.type() == QEvent.Type.FocusIn)
                frame.style().unpolish(frame)
                frame.style().polish(frame)
                frame.update()
        return super().eventFilter(watched, event)

    def _create_message_row(self, text: str, is_user: bool) -> tuple[QWidget, MessageText]:
        """创建一条对齐后的消息气泡，返回消息行和内容控件。"""
        row = QWidget()
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(10)
        content = MessageText(text, markdown=not is_user)
        content.ensurePolished()
        content.setAccessibleName("你的消息" if is_user else "AI 制作助手的回复")
        if is_user:
            # 用户消息按内容收缩，短消息不会被拉成一整条。
            longest = max(
                (content.fontMetrics().horizontalAdvance(line[:100]) for line in text.splitlines()),
                default=0,
            )
            width = min(USER_BUBBLE_MAX_WIDTH, max(72, longest + 30 + MEASURE_WIDTH_RESERVE + 4))
            bubble = BubbleFrame(width)
            bubble.setObjectName("UserBubble")
            bubble_layout = QVBoxLayout(bubble)
            bubble_layout.setContentsMargins(15, 11, 15, 13)
            bubble_layout.setSpacing(5)
            bubble_layout.addWidget(content)
            row_layout.addStretch(1)
            row_layout.addWidget(bubble, 0, Qt.AlignmentFlag.AlignTop)
        else:
            # AI 消息给足阅读宽度，靠左对齐，右边自然留白。
            bubble = BubbleFrame(ASSISTANT_BUBBLE_MAX_WIDTH)
            bubble.setObjectName("AssistantBubble")
            bubble_layout = QVBoxLayout(bubble)
            bubble_layout.setContentsMargins(15, 11, 15, 13)
            bubble_layout.setSpacing(5)
            bubble_layout.addWidget(content)
            row_layout.addWidget(bubble, 0, Qt.AlignmentFlag.AlignTop)
            row_layout.addStretch(1)
        # 用能按宽度算高度的行包一层，保证气泡不被裁切。
        wrapper = MessageRow(bubble)
        wrapper_layout = QHBoxLayout(wrapper)
        wrapper_layout.setContentsMargins(0, 0, 0, 0)
        wrapper_layout.setSpacing(0)
        wrapper_layout.addWidget(row)
        return wrapper, content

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
        if is_user or self._follow_latest:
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

    def reveal_message(self, query: str) -> None:
        """展开历史并定位到最近一条匹配消息。"""
        keyword = query.casefold()
        for index in range(len(self._message_history) - 1, -1, -1):
            if keyword not in self._message_history[index][0].casefold():
                continue
            while index < self._history_start:
                self.show_older_messages()
            self._follow_latest = False
            row = self.messages_layout.itemAt(index - self._history_start).widget()
            content = row.findChild(MessageText)
            content.moveCursor(QTextCursor.MoveOperation.Start)
            content.find(query)
            # 等待新加入的气泡完成布局，滚动到命中文本所在位置。
            def reveal() -> None:
                y = content.mapTo(self.message_container, content.cursorRect().center()).y()
                self.scroll_area.verticalScrollBar().setValue(y - self.scroll_area.viewport().height() // 3)

            QTimer.singleShot(0, content, reveal)
            return

    def begin_stream(self) -> None:
        """创建「思考中」气泡，持续计时直到正文显示或本轮取消。"""
        if self._stream_row is not None:
            return
        row, content = self._create_message_row(f"{THINKING_TEXT} 0 秒", is_user=False)
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, row)
        self._stream_row = row
        self._stream_body = content
        self._stream_text = ""
        self._pending_stream_text = ""
        self._thinking_started_at = time.monotonic()
        self.thinking_timer.start()

    def _tick_thinking(self) -> None:
        """每秒刷新「思考中」气泡里的等待时长，更新后返回空。"""
        if self._stream_body is None or (RENDER_STREAM_LIVE and self._stream_text):
            self.thinking_timer.stop()
            return
        elapsed = int(time.monotonic() - self._thinking_started_at)
        self._stream_body.set_content(f"{THINKING_TEXT} {elapsed} 秒")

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
        self._stream_text += self._pending_stream_text
        self._pending_stream_text = ""
        if self._stream_body is not None and RENDER_STREAM_LIVE:
            # 仅缓存片段时占位仍然可见，计时要持续到 finish_stream。
            self.thinking_timer.stop()
            self._stream_body.set_content(self._stream_text)

    def finish_stream(self, final_text: str = "") -> None:
        """结束当前流式消息并用最终文本校准，完成后返回空。"""
        self.flush_stream()
        self.thinking_timer.stop()
        if self._stream_row is None:
            if final_text.strip():
                self.add_message(final_text, is_user=False)
            return
        complete_text = final_text.strip() or self._stream_text
        if self._stream_body is not None:
            self._stream_body.set_content(complete_text)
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
        self.thinking_timer.stop()
        if self._stream_row is not None:
            self.messages_layout.removeWidget(self._stream_row)
            self._stream_row.hide()
            self._stream_row.deleteLater()
        self._stream_row = None
        self._stream_body = None
        self._stream_text = ""
        self._pending_stream_text = ""

    def scroll_to_bottom(self) -> None:
        """把消息滚动条移动到最新位置，完成后返回空。"""
        self._follow_latest = True
        self.latest_button.hide()
        scrollbar = self.scroll_area.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _scroll_range_changed(self, _minimum: int, maximum: int) -> None:
        if self._follow_latest:
            self.scroll_area.verticalScrollBar().setValue(maximum)

    def _scroll_value_changed(self, value: int) -> None:
        self._follow_latest = value == self.scroll_area.verticalScrollBar().maximum()
        self.latest_button.setVisible(not self._follow_latest)

    def update_workspace_identity(self, workspace: GameWorkspace) -> None:
        """同步游戏名称并显示游戏运行提示，更新完成后返回空。"""
        self.workspace = workspace
        self.hint.setText(workspace.name)
        self.game_tip.setText(GAME_TIP)
        self.game_tip.show()
        self.new_run_button.show()

    def show_task_progress(self, state: TaskState) -> None:
        """只显示用户能核对的目标和状态，不显示工具名或内部参数。"""
        if state.is_empty():
            self.game_tip.setText(GAME_TIP)
            return
        parts = []
        if state.intent:
            parts.append("只改这一次" if state.intent == "single" else "持久修改器")
        if state.subject:
            parts.append(f"{state.subject} → {state.target_value}" if state.target_value else state.subject)
        if state.last_observation:
            parts.append(f"上次报数 {state.last_observation}")
        parts.append(state.stage)
        self.game_tip.setText("  ·  ".join(parts))

    def refresh_icons(self) -> None:
        """按当前主题重建按钮图标，刷新完成后返回空。"""
        if not self.live.isHidden():
            self.live.capture_backdrop(self.transcript)
            self.live.update()
        self.activity.header.refresh_icon()
        self.new_run_button.setIcon(symbol("refresh", 14))
        self.send_button.setIcon(symbol("send", 14, active_palette().on_accent))
        for button in self.findChildren(QPushButton):
            if button.objectName() == "IconButton":
                button.setIcon(symbol("more", 18))

    def set_workspace(self, workspace: GameWorkspace) -> None:
        """为当前游戏开启独立会话并发送首句引导，完成后返回空。"""
        self.update_workspace_identity(workspace)
        self.add_message(
            f"你想在「{workspace.name}」里修改什么？可以发来物品名称和当前数值，例如“金币，现在有 500 个”。",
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
        if not busy and not self._busy:
            return
        self.hide_live_view()
        self._busy = busy
        self._update_send_button()
        self.new_run_button.setEnabled(not busy)
        self.reset_memory_action.setEnabled(not busy)
        self.new_goal_action.setEnabled(not busy)
        self.stop_button.setVisible(busy)
        self.stop_button.setEnabled(busy)
        if busy:
            self.live_button.setText("展开实况")
            self.live_button.show()
            self.activity.start()
            self.live.start(self.hint.text())
            if self.auto_live.isChecked() and self.motion_action.isChecked():
                self.show_live_view()
        else:
            self.live.finish()
            self.activity.finish(status_text or "本轮操作记录")
            self.live_button.setText("回看实况")
            self.live_button.setVisible(bool(self.activity.steps.count()))
            if self.isVisible():
                self.input.setFocus()

    def _request_stop(self) -> None:
        """请求停止本轮分析并给出即时反馈，完成后返回空。"""
        self.stop_button.setEnabled(False)
        self.activity.set_notice("正在停止本轮分析…")
        self.stop_requested.emit()

    def _update_send_button(self) -> None:
        self.send_button.setEnabled(not self._busy and bool(self.input.toPlainText().strip()))
