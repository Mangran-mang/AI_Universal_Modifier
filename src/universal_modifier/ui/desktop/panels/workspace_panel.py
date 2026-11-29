"""左侧游戏会话选择面板。"""

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from universal_modifier.domain.models.workspace import GameWorkspace


class WorkspacePanel(QFrame):
    """只展示游戏会话列表，并负责添加和切换游戏。"""

    process_requested = Signal()
    folder_requested = Signal()
    workspace_selected = Signal(str)
    rename_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        """构建游戏列表和添加按钮，初始化后返回空。"""
        super().__init__(parent)
        self.setObjectName("Panel")
        self.setMinimumWidth(250)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 22, 20, 18)
        layout.setSpacing(12)

        eyebrow = QLabel("01  游戏会话")
        eyebrow.setObjectName("PanelEyebrow")
        title = QLabel("我的游戏")
        title.setObjectName("PanelTitle")
        description = QLabel("每个游戏拥有独立对话和修改器，选择后在中部继续交流。")
        description.setObjectName("Description")
        description.setWordWrap(True)
        layout.addWidget(eyebrow)
        layout.addWidget(title)
        layout.addWidget(description)

        self.add_button = QPushButton("+  添加游戏")
        self.add_button.setObjectName("PrimaryButton")
        self.add_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_button.clicked.connect(self.show_add_menu)
        layout.addWidget(self.add_button)

        self.empty_label = QLabel("还没有游戏会话\n\n点击上方按钮添加游戏，\n每个游戏会单独保存对话。")
        self.empty_label.setObjectName("Muted")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label)

        self.session_list = QListWidget()
        self.session_list.setObjectName("SessionList")
        self.session_list.setSpacing(3)
        self.session_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.session_list.itemClicked.connect(self.emit_selected_workspace)
        self.session_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.session_list.customContextMenuRequested.connect(self.show_session_menu)
        self.session_list.hide()
        layout.addWidget(self.session_list, 1)

        self.rename_button = QPushButton("重命名当前会话")
        self.rename_button.setObjectName("SecondaryButton")
        self.rename_button.setEnabled(False)
        self.rename_button.clicked.connect(self.request_rename_current)
        layout.addWidget(self.rename_button)

        footer = QLabel("对话分别保存在各自的游戏会话中，不会混在一起。")
        footer.setObjectName("Muted")
        footer.setWordWrap(True)
        layout.addWidget(footer)

    def show_add_menu(self) -> None:
        """弹出游戏来源菜单，展示完成后返回空。"""
        menu = QMenu(self)
        process_action = menu.addAction("选择运行中的游戏进程")
        folder_action = menu.addAction("选择游戏本体所在文件夹")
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
        item.setData(Qt.ItemDataRole.UserRole, workspace.id)
        item.setToolTip(str(workspace.directory))
        item.setSizeHint(QSize(0, 62))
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

    def emit_selected_workspace(self, item: QListWidgetItem) -> None:
        """读取被点击游戏的标识并发送信号，完成后返回空。"""
        workspace_id = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(workspace_id, str):
            self.workspace_selected.emit(workspace_id)

    def workspace_count(self) -> int:
        """读取游戏会话数量，并返回当前列表项数。"""
        return self.session_list.count()
