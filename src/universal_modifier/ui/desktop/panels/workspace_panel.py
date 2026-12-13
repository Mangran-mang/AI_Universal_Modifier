"""左侧游戏会话选择面板。"""

from PySide6.QtCore import QFileInfo, QPoint, QRect, QSignalBlocker, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QFrame,
    QFileIconProvider,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.ui.desktop.symbols import symbol
from universal_modifier.ui.desktop.theme import active_palette


PAGE_SIZE = 10


class SessionDelegate(QStyledItemDelegate):
    """用标题与副标题区分游戏名和会话来源，并跟随当前主题取色。"""

    def paint(self, painter, option, index) -> None:
        """绘制一个会话列表项，绘制完成后返回空。"""
        palette = active_palette()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect.adjusted(1, 1, -1, -1)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        if selected:
            painter.setPen(QColor(palette.accent_border))
            painter.setBrush(QColor(palette.accent_soft))
            painter.drawRoundedRect(rect, 10, 10)
            # 选中态左侧加一条强调色竖线，方便在长列表里快速定位。
            marker = QRect(rect.left() + 1, rect.top() + 12, 3, rect.height() - 24)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(palette.accent))
            painter.drawRoundedRect(marker, 1.5, 1.5)
        elif hovered:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(palette.surface_hover))
            painter.drawRoundedRect(rect, 10, 10)
        icon = index.data(Qt.ItemDataRole.DecorationRole)
        icon_rect = QRect(rect.x() + 11, rect.center().y() - 14, 28, 28)
        icon.paint(painter, icon_rect)
        left = icon_rect.right() + 11
        width = max(0, rect.right() - left - 8)
        title, _, source = index.data().rpartition("\n")
        title_color = palette.accent if selected else palette.text
        source_color = palette.text_secondary if selected else palette.text_tertiary
        for value, size, weight, y, height, color in (
            (title, 14, QFont.Weight.DemiBold, 6, 22, title_color),
            (source, 11, QFont.Weight.Normal, 28, 17, source_color),
        ):
            font = QFont(option.font)
            font.setPixelSize(size)
            font.setWeight(weight)
            painter.setFont(font)
            painter.setPen(QColor(color))
            label = QFontMetrics(font).elidedText(
                value, Qt.TextElideMode.ElideRight, width
            )
            painter.drawText(
                QRect(left, rect.top() + y, width, height),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                label,
            )
        painter.restore()


class WorkspacePanel(QFrame):
    """只展示游戏会话列表，并负责添加和切换游戏。"""

    process_requested = Signal()
    folder_requested = Signal()
    workspace_selected = Signal(str)
    rename_requested = Signal(str)
    delete_requested = Signal(str)
    message_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        """构建游戏列表和添加按钮，初始化后返回空。"""
        super().__init__(parent)
        self._workspaces: dict[str, GameWorkspace] = {}
        self._history: dict[str, tuple[str, ...]] = {}
        self._icons: dict[str, QIcon] = {}
        self._matches: dict[str, str] = {}
        self._active_id = ""
        self._page = 0
        self.setObjectName("Sidebar")
        self.setMinimumWidth(196)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 20, 12, 14)
        layout.setSpacing(12)

        title = QLabel("我的游戏")
        title.setObjectName("SidebarTitle")
        heading = QHBoxLayout()
        heading.setContentsMargins(8, 0, 2, 0)
        heading.addWidget(title, 1)
        self.add_button = QPushButton()
        self.add_button.setAccessibleName("添加游戏")
        self.add_button.setToolTip("添加游戏")
        self.add_button.setObjectName("AddButton")
        self.add_button.setFixedSize(28, 28)
        self.add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_button.clicked.connect(self.show_add_menu)
        heading.addWidget(self.add_button)
        layout.addLayout(heading)

        self.search = QLineEdit()
        self.search.setAccessibleName("搜索游戏或聊天记录")
        self.search.setPlaceholderText("搜索游戏或对话")
        self.search.setToolTip("搜索游戏名、目录或聊天内容  Ctrl+K")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._search_changed)
        self.search.returnPressed.connect(self._open_first)
        layout.addWidget(self.search)

        self.empty_label = QLabel("还没有游戏会话\n点右上角加号添加")
        self.empty_label.setObjectName("Hint")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label, 1)

        self.session_list = QListWidget()
        self.session_list.setObjectName("SessionList")
        self.session_list.setIconSize(QSize(24, 24))
        self.session_list.setItemDelegate(SessionDelegate(self.session_list))
        self.session_list.setMouseTracking(True)
        self.session_list.setSpacing(4)
        self.session_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.session_list.currentItemChanged.connect(self.emit_selected_workspace)
        self.session_list.itemClicked.connect(self._jump_to_match)
        self.session_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.session_list.customContextMenuRequested.connect(self.show_session_menu)
        self.session_list.hide()
        layout.addWidget(self.session_list, 1)

        self.pager = QWidget()
        pages = QHBoxLayout(self.pager)
        pages.setContentsMargins(0, 0, 0, 0)
        self.previous_button = self._icon_button("上一页")
        self.next_button = self._icon_button("下一页")
        self.previous_button.clicked.connect(lambda: self._show_page(self._page - 1))
        self.next_button.clicked.connect(lambda: self._show_page(self._page + 1))
        self.page_label = QLabel()
        self.page_label.setObjectName("Hint")
        self.page_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pages.addWidget(self.previous_button)
        pages.addWidget(self.page_label, 1)
        pages.addWidget(self.next_button)
        layout.addWidget(self.pager)
        self.pager.hide()

        actions = QHBoxLayout()
        self.rename_button = QPushButton("重命名会话")
        self.rename_button.setObjectName("SecondaryButton")
        self.rename_button.setEnabled(False)
        self.rename_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rename_button.clicked.connect(self.request_rename_current)
        actions.addWidget(self.rename_button, 1)
        self.delete_button = self._icon_button("删除游戏会话")
        self.delete_button.setEnabled(False)
        self.delete_button.clicked.connect(self.request_delete_current)
        actions.addWidget(self.delete_button)
        layout.addLayout(actions)
        self.refresh_icons()

    @staticmethod
    def _icon_button(label: str) -> QPushButton:
        button = QPushButton()
        button.setAccessibleName(label)
        button.setToolTip(label)
        button.setObjectName("IconButton")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        return button

    def show_add_menu(self) -> None:
        """弹出游戏来源菜单，展示完成后返回空。"""
        menu = QMenu(self)
        process_action = menu.addAction(symbol("process", 16), "选择运行中的游戏进程")
        folder_action = menu.addAction(symbol("folder", 16), "选择游戏本体所在文件夹")
        process_action.triggered.connect(self.request_process)
        folder_action.triggered.connect(self.request_folder)
        menu.exec(self.add_button.mapToGlobal(self.add_button.rect().bottomLeft()))

    def request_process(self) -> None:
        """请求添加运行中的游戏，信号发出后返回空。"""
        self.process_requested.emit()

    def request_folder(self) -> None:
        """请求从文件夹添加游戏，信号发出后返回空。"""
        self.folder_requested.emit()

    def session_item_text(self, workspace: GameWorkspace) -> str:
        """生成游戏会话列表的两行文字，并返回显示文本。"""
        source = f"运行进程 · PID {workspace.process_id}" if workspace.process_id else "游戏文件夹"
        return f"{workspace.name}\n{source}"

    def restore_workspaces(self, entries: list[tuple[GameWorkspace, tuple[str, ...]]]) -> None:
        """批量登记历史会话，仅为第一页创建列表项。"""
        for workspace, messages in entries:
            self._workspaces[workspace.id] = workspace
            self._history[workspace.id] = messages
        self._filter()

    def add_workspace(self, workspace: GameWorkspace) -> None:
        self._workspaces[workspace.id] = workspace
        self._filter()

    def update_workspace(self, workspace: GameWorkspace) -> None:
        self._workspaces[workspace.id] = workspace
        self._filter()

    def update_history(self, workspace_id: str, messages: tuple[str, ...]) -> None:
        self._history[workspace_id] = messages
        if self.search.text().strip():
            self._filter()

    def remove_workspace(self, workspace_id: str) -> str | None:
        """移除条目，返回适合接替当前会话的游戏。"""
        row = max(0, self.session_list.currentRow())
        self._workspaces.pop(workspace_id, None)
        self._history.pop(workspace_id, None)
        self._icons.pop(workspace_id, None)
        if self._active_id == workspace_id:
            self._active_id = ""
        self._filter()
        if self.session_list.count():
            item = self.session_list.item(min(row, self.session_list.count() - 1))
            return item.data(Qt.ItemDataRole.UserRole)
        return next(iter(self._workspaces), None)

    def _open_first(self) -> None:
        if self.session_list.count():
            self.session_list.setCurrentRow(0)
            self._jump_to_match(self.session_list.item(0))

    def _jump_to_match(self, item: QListWidgetItem) -> None:
        key = item.data(Qt.ItemDataRole.UserRole)
        query = self.search.text().strip()
        if key == self._active_id and query and self._matches.get(key):
            self.message_requested.emit(query)

    def _search_changed(self) -> None:
        self._page = 0
        self._filter(reveal_active=not self.search.text().strip())

    def _filter(self, *, reveal_active: bool = False) -> None:
        query = self.search.text().strip().casefold()
        self._matches.clear()
        for key, workspace in self._workspaces.items():
            if not query or query in workspace.name.casefold():
                self._matches[key] = ""
            elif query in str(workspace.directory).casefold():
                self._matches[key] = str(workspace.directory)
            else:
                for message in reversed(self._history.get(key, ())):
                    pos = message.casefold().find(query)
                    if pos >= 0:
                        start = max(0, pos - 4)
                        snippet = " ".join(message[start:start + 80].split())
                        self._matches[key] = ("…" if start else "") + snippet
                        break
        if reveal_active and self._active_id in self._matches:
            self._page = list(self._matches).index(self._active_id) // PAGE_SIZE
        self._show_page(self._page)

    def _show_page(self, page: int) -> None:
        count = len(self._matches)
        pages = max(1, (count + PAGE_SIZE - 1) // PAGE_SIZE)
        self._page = max(0, min(page, pages - 1))
        start = self._page * PAGE_SIZE
        with QSignalBlocker(self.session_list):
            self.session_list.clear()
            for key in list(self._matches)[start:start + PAGE_SIZE]:
                workspace = self._workspaces[key]
                detail = self._matches[key]
                text = f"{workspace.name}\n{detail}" if detail else self.session_item_text(workspace)
                item = QListWidgetItem(text)
                item.setIcon(self._icon(workspace))
                item.setData(Qt.ItemDataRole.UserRole, key)
                item.setToolTip(str(workspace.directory) + (f"\n{detail}" if detail else ""))
                item.setSizeHint(QSize(0, 56))
                self.session_list.addItem(item)
                if key == self._active_id:
                    self.session_list.setCurrentItem(item)
            self.session_list.scrollToTop()
        self.empty_label.setText("没有匹配的会话\n试试其他关键词" if self._workspaces
                                 else "还没有游戏会话\n点右上角加号添加")
        self.empty_label.setVisible(not count)
        self.session_list.setVisible(bool(count))
        self.pager.setVisible(pages > 1)
        self.previous_button.setEnabled(self._page > 0)
        self.next_button.setEnabled(self._page + 1 < pages)
        self.page_label.setText(f"{self._page + 1} / {pages}  ·  {count} 个")
        self._sync_actions()

    def _sync_actions(self) -> None:
        selected = self.session_list.currentItem() is not None
        self.rename_button.setEnabled(selected)
        self.delete_button.setEnabled(selected)

    def _icon(self, workspace: GameWorkspace) -> QIcon:
        if workspace.id not in self._icons:
            executable = workspace.executable_path or workspace.directory / (workspace.directory.name + ".exe")
            info = QFileInfo(str(executable))
            icon = QFileIconProvider().icon(info) if info.isFile() and info.size() else QIcon()
            if icon.isNull():
                icon = QIcon(symbol("game", 24, active_palette().accent))
            self._icons[workspace.id] = icon
        return self._icons[workspace.id]

    def find_workspace_item(self, workspace_id: str) -> QListWidgetItem | None:
        """按工作区标识查找列表项，返回列表项或空值。"""
        for index in range(self.session_list.count()):
            item = self.session_list.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == workspace_id:
                return item
        return None

    def select_workspace(self, workspace_id: str) -> None:
        """选中指定游戏的会话项，选中后返回空。"""
        if workspace_id not in self._workspaces:
            return
        self._active_id = workspace_id
        if workspace_id not in self._matches:
            self.search.clear()
        item = self.find_workspace_item(workspace_id)
        if item is None:
            self._show_page(list(self._matches).index(workspace_id) // PAGE_SIZE)
            item = self.find_workspace_item(workspace_id)
        with QSignalBlocker(self.session_list):
            self.session_list.setCurrentItem(item)
            self.session_list.scrollToItem(item)
        self._sync_actions()

    def show_session_menu(self, position: QPoint) -> None:
        """显示会话右键菜单，显示完成后返回空。"""
        item = self.session_list.itemAt(position)
        if item is None:
            return
        self.session_list.setCurrentItem(item)
        key = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        menu.addAction("重命名会话").triggered.connect(lambda: self.rename_requested.emit(key))
        menu.addAction("删除游戏会话…").triggered.connect(lambda: self.delete_requested.emit(key))
        menu.exec(self.session_list.viewport().mapToGlobal(position))

    def request_delete_current(self) -> None:
        item = self.session_list.currentItem()
        if item is not None:
            self.delete_requested.emit(item.data(Qt.ItemDataRole.UserRole))

    def request_rename_current(self) -> None:
        """请求重命名当前游戏会话，信号发出后返回空。"""
        item = self.session_list.currentItem()
        if item is None:
            return
        workspace_id = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(workspace_id, str):
            self.rename_requested.emit(workspace_id)

    def emit_selected_workspace(self, item: QListWidgetItem | None) -> None:
        """鼠标和键盘选择均激活对应的会话。"""
        if item is None:
            return
        workspace_id = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(workspace_id, str):
            self.workspace_selected.emit(workspace_id)

    def workspace_count(self) -> int:
        """返回全部游戏数，不受搜索和分页影响。"""
        return len(self._workspaces)

    def refresh_icons(self) -> None:
        self.add_button.setIcon(symbol("plus", 14, active_palette().accent))
        self.rename_button.setIcon(symbol("pencil", 14))
        self.previous_button.setIcon(symbol("previous", 16))
        self.next_button.setIcon(symbol("next", 16))
        self.delete_button.setIcon(symbol("trash", 16))
        self._icons.clear()
        self._show_page(self._page)
