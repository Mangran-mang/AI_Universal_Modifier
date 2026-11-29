"""运行中游戏进程的搜索和选择对话框。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from universal_modifier.application.services.game_selection_service import GameSelectionService
from universal_modifier.domain.models.game_process import GameProcess


class ProcessDialog(QDialog):
    """以可搜索列表展示进程，隐藏进程枚举细节。"""

    def __init__(self, service: GameSelectionService, parent: QWidget | None = None) -> None:
        """构建进程列表并加载数据，初始化后返回空。"""
        super().__init__(parent)
        self._service = service
        self._processes: list[GameProcess] = []
        self.setWindowTitle("选择运行中的游戏进程")
        self.resize(610, 590)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 22)
        layout.setSpacing(12)

        title = QLabel("你的游戏是哪个进程？")
        title.setObjectName("PanelTitle")
        description = QLabel("通常与游戏名称相同。选中后即可自动定位游戏文件位置。")
        description.setObjectName("Description")
        layout.addWidget(title)
        layout.addWidget(description)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("搜索进程名称或 PID……")
        self.search_input.textChanged.connect(self.filter_processes)
        layout.addWidget(self.search_input)

        self.process_list = QListWidget()
        self.process_list.setAlternatingRowColors(True)
        self.process_list.itemDoubleClicked.connect(self.accept_selection)
        layout.addWidget(self.process_list, 1)

        buttons = QHBoxLayout()
        self.refresh_button = QPushButton("刷新列表")
        self.refresh_button.setObjectName("SecondaryButton")
        self.refresh_button.clicked.connect(self.reload_processes)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("SecondaryButton")
        self.cancel_button.clicked.connect(self.reject)
        self.confirm_button = QPushButton("选择这个进程")
        self.confirm_button.setObjectName("PrimaryButton")
        self.confirm_button.clicked.connect(self.accept_selection)
        buttons.addWidget(self.refresh_button)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.confirm_button)
        layout.addLayout(buttons)
        self.reload_processes()

    def reload_processes(self) -> None:
        """重新读取进程并刷新列表，完成后返回空。"""
        try:
            self._processes = self._service.list_processes()
            self.populate_list(self._processes)
        except Exception as error:
            QMessageBox.critical(self, "读取失败", f"无法读取进程列表：{error}")

    def populate_list(self, processes: list[GameProcess]) -> None:
        """把进程候选填充到列表，刷新完成后返回空。"""
        self.process_list.clear()
        for process in processes:
            path_text = str(process.executable_path) if process.executable_path else "文件位置不可读取"
            item = QListWidgetItem(f"{process.name}    PID {process.pid}\n{path_text}")
            item.setData(Qt.ItemDataRole.UserRole, process)
            item.setToolTip(path_text)
            self.process_list.addItem(item)
        if self.process_list.count():
            self.process_list.setCurrentRow(0)

    def filter_processes(self, text: str) -> None:
        """按名称或进程号过滤候选，刷新完成后返回空。"""
        query = text.strip().lower()
        filtered = [
            process
            for process in self._processes
            if query in process.name.lower() or query in str(process.pid)
        ]
        self.populate_list(filtered)

    def selected_process(self) -> GameProcess | None:
        """读取当前选中项，并返回游戏进程或空值。"""
        item = self.process_list.currentItem()
        if item is None:
            return None
        process = item.data(Qt.ItemDataRole.UserRole)
        return process if isinstance(process, GameProcess) else None

    def accept_selection(self) -> None:
        """确认当前进程选择，未选择时提示并返回空。"""
        if self.selected_process() is None:
            QMessageBox.information(self, "尚未选择", "请先从列表中选择一个游戏进程。")
            return
        self.accept()
