"""左侧游戏会话选择面板。"""

from PySide6.QtCore import QFileInfo, QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QIcon, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QFrame,
    QFileIconProvider,
    QHBoxLayout,
    QLabel,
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

    def __init__(self, parent: QWidget | None = None) -> None:
        """构建游戏列表和添加按钮，初始化后返回空。"""
        super().__init__(parent)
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
        self.add_button.setIcon(symbol("plus", 14))
        self.add_button.setFixedSize(28, 28)
        self.add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_button.clicked.connect(self.show_add_menu)
        heading.addWidget(self.add_button)
        layout.addLayout(heading)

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
        self.session_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.session_list.customContextMenuRequested.connect(self.show_session_menu)
        self.session_list.hide()
        layout.addWidget(self.session_list, 1)

        self.rename_button = QPushButton("重命名会话")
        self.rename_button.setObjectName("SecondaryButton")
        self.rename_button.setIcon(symbol("pencil", 14))
        self.rename_button.setEnabled(False)
        self.rename_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rename_button.clicked.connect(self.request_rename_current)
        layout.addWidget(self.rename_button)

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

    def add_workspace(self, workspace: GameWorkspace) -> None:
        """向会话列表添加一个游戏，添加完成后返回空。"""
        if self.find_workspace_item(workspace.id) is not None:
            return
        item = QListWidgetItem(self.session_item_text(workspace))
        executable = workspace.executable_path or workspace.directory / (workspace.directory.name + ".exe")
        icon = QIcon()
        info = QFileInfo(str(executable))
        if info.isFile() and info.size():
            icon = QFileIconProvider().icon(info)
        used_fallback = icon.isNull()
        item.setIcon(icon if not used_fallback else QIcon(symbol("game", 24, active_palette().accent)))
        item.setData(Qt.ItemDataRole.UserRole, workspace.id)
        item.setData(Qt.ItemDataRole.UserRole + 1, used_fallback)
        item.setToolTip(str(workspace.directory))
        item.setSizeHint(QSize(0, 56))
        self.session_list.addItem(item)
        self.empty_label.hide()
        self.session_list.show()
        self.rename_button.setEnabled(True)

    def update_workspace(self, workspace: GameWorkspace) -> None:
        """刷新游戏会话的名称和类型显示，更新完成后返回空。"""
        item = self.find_workspace_item(workspace.id)
        if item is None:
            return
        item.setText(self.session_item_text(workspace))
        item.setToolTip(str(workspace.directory))

    def find_workspace_item(self, workspace_id: str) -> QListWidgetItem | None:
        """按工作区标识查找列表项，返回列表项或空值。"""
        for index in range(self.session_list.count()):
            item = self.session_list.item(index)
            if item.data(Qt.ItemDataRole.UserRole) == workspace_id:
                return item
        return None

    def select_workspace(self, workspace_id: str) -> None:
        """选中指定游戏的会话项，选中后返回空。"""
        item = self.find_workspace_item(workspace_id)
        if item is None:
            return
        self.session_list.blockSignals(True)
        self.session_list.setCurrentItem(item)
        self.session_list.blockSignals(False)
        self.rename_button.setEnabled(True)

    def show_session_menu(self, position: QPoint) -> None:
        """显示会话右键菜单，显示完成后返回空。"""
        item = self.session_list.itemAt(position)
        if item is None:
            return
        self.session_list.setCurrentItem(item)
        menu = QMenu(self)
        rename_action = menu.addAction("重命名会话")
        rename_action.triggered.connect(self.request_rename_current)
        menu.exec(self.session_list.mapToGlobal(position))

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
        """读取游戏会话数量，并返回当前列表项数。"""
        return self.session_list.count()

    def refresh_icons(self) -> None:
        """按当前主题重绘没有真实游戏图标的列表项，刷新完成后返回空。"""
        fallback = QIcon(symbol("game", 24, active_palette().accent))
        for index in range(self.session_list.count()):
            item = self.session_list.item(index)
            if item.icon().isNull() or item.data(Qt.ItemDataRole.UserRole + 1):
                item.setIcon(fallback)
                item.setData(Qt.ItemDataRole.UserRole + 1, True)
