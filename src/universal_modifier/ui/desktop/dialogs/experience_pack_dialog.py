"""当前游戏的经验包导入和启用管理对话框。"""

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QThread, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from universal_modifier.application.services.experience_pack_service import ExperiencePackService
from universal_modifier.domain.models.experience_pack import ExperiencePackSummary


class PackListWorker(QThread):
    """在后台读取游戏指纹和经验包列表。"""

    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, service: ExperiencePackService, parent=None) -> None:
        """保存经验包服务，初始化线程后返回空。"""
        super().__init__(parent)
        self._service = service

    def run(self) -> None:
        """读取经验包并发送结果，结束后返回空。"""
        try:
            packs = self._service.list_packs()
        except (ValueError, RuntimeError, OSError) as error:
            self.failed.emit(str(error))
            return
        self.completed.emit(packs)


class ExperiencePackDialog(QDialog):
    """让用户导入、查看和显式启用某个游戏的经验包。"""

    def __init__(
        self,
        service: ExperiencePackService,
        game_name: str,
        parent: QWidget | None = None,
    ) -> None:
        """构建经验包列表和操作区，初始化后返回空。"""
        super().__init__(parent)
        self._service = service
        self._summaries: dict[str, ExperiencePackSummary] = {}
        self._load_worker: PackListWorker | None = None
        self.setWindowTitle("游戏经验包")
        self.resize(760, 620)
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 22)
        layout.setSpacing(12)

        eyebrow = QLabel("游戏经验包")
        eyebrow.setObjectName("PanelEyebrow")
        title = QLabel(f"{game_name} · 修改经验")
        title.setObjectName("PanelTitle")
        description = QLabel(
            "这里存放当前游戏的本机经验和别人分享的经验包。外部经验包导入后默认停用，需要你确认后才会提供给 AI 参考。"
        )
        description.setObjectName("Description")
        description.setWordWrap(True)
        layout.addWidget(eyebrow)
        layout.addWidget(title)
        layout.addWidget(description)

        warning = QLabel(
            "安全提示：经验包只包含修改方法，不包含可执行代码。社区经验不会被直接执行，AI 仍需在本机重新扫描和验证。"
        )
        warning.setObjectName("GameTip")
        warning.setWordWrap(True)
        layout.addWidget(warning)

        toolbar = QHBoxLayout()
        self.import_button = QPushButton("导入经验包")
        self.import_button.setObjectName("PrimaryButton")
        self.import_button.clicked.connect(self.import_pack)
        self.open_folder_button = QPushButton("打开经验包文件夹")
        self.open_folder_button.setObjectName("SecondaryButton")
        self.open_folder_button.clicked.connect(self.open_pack_folder)
        self.refresh_button = QPushButton("刷新")
        self.refresh_button.setObjectName("SecondaryButton")
        self.refresh_button.clicked.connect(self.refresh_packs)
        toolbar.addWidget(self.import_button)
        toolbar.addWidget(self.open_folder_button)
        toolbar.addStretch(1)
        toolbar.addWidget(self.refresh_button)
        layout.addLayout(toolbar)

        self.pack_list = QListWidget()
        self.pack_list.setObjectName("PackList")
        self.pack_list.setSpacing(3)
        self.pack_list.itemSelectionChanged.connect(self.update_action_button)
        layout.addWidget(self.pack_list, 1)

        self.status_label = QLabel()
        self.status_label.setObjectName("Muted")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)

        action_row = QHBoxLayout()
        self.toggle_button = QPushButton("启用选中的经验包")
        self.toggle_button.setObjectName("PrimaryButton")
        self.toggle_button.setEnabled(False)
        self.toggle_button.clicked.connect(self.toggle_selected_pack)
        close_button = QPushButton("关闭")
        close_button.setObjectName("SecondaryButton")
        close_button.clicked.connect(self.accept)
        action_row.addWidget(self.toggle_button)
        action_row.addStretch(1)
        action_row.addWidget(close_button)
        layout.addLayout(action_row)
        self.refresh_packs()

    def refresh_packs(self) -> None:
        """在后台重新读取经验包并刷新列表，完成后返回空。"""
        if self._load_worker is not None and self._load_worker.isRunning():
            return
        self.status_label.setText("正在读取经验包和游戏指纹……")
        self.import_button.setEnabled(False)
        self.open_folder_button.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.toggle_button.setEnabled(False)
        worker = PackListWorker(self._service, self)
        worker.completed.connect(self.display_packs)
        worker.failed.connect(self.display_load_error)
        worker.finished.connect(worker.deleteLater)
        self._load_worker = worker
        worker.start()

    def display_packs(self, summaries: list[ExperiencePackSummary]) -> None:
        """在界面线程展示后台读取的经验包，完成后返回空。"""
        self._load_worker = None
        self.import_button.setEnabled(True)
        self.open_folder_button.setEnabled(True)
        self.refresh_button.setEnabled(True)
        self._summaries = {summary.pack_id: summary for summary in summaries}
        self.pack_list.clear()
        for summary in summaries:
            status = "已启用" if summary.enabled else "未启用"
            item = QListWidgetItem(
                f"{summary.name}\n"
                f"作者：{summary.author} · {summary.lesson_count} 条经验 · {status}\n"
                f"文件：{summary.file_name}"
            )
            item.setData(Qt.ItemDataRole.UserRole, summary.pack_id)
            item.setSizeHint(QSize(0, 78))
            self.pack_list.addItem(item)
        if self.pack_list.count():
            self.pack_list.setCurrentRow(0)
            self.status_label.setText("请选择经验包查看，再决定是否启用。")
        else:
            self.status_label.setText(
                "当前游戏还没有经验包。可以导入别人分享的 JSON 文件，或让 AI 把本机成功经验导出。"
            )
        self.update_action_button()

    def display_load_error(self, message: str) -> None:
        """显示经验包读取失败状态并恢复按钮，完成后返回空。"""
        self._load_worker = None
        self._summaries.clear()
        self.pack_list.clear()
        self.import_button.setEnabled(True)
        self.open_folder_button.setEnabled(True)
        self.refresh_button.setEnabled(True)
        self.status_label.setText(f"读取失败：{message}")
        self.update_action_button()

    def selected_summary(self) -> ExperiencePackSummary | None:
        """读取当前选中的经验包，返回摘要或空值。"""
        item = self.pack_list.currentItem()
        if item is None:
            return None
        pack_id = item.data(Qt.ItemDataRole.UserRole)
        return self._summaries.get(str(pack_id))

    def update_action_button(self) -> None:
        """根据选中经验包状态更新按钮文字和可用性，更新后返回空。"""
        summary = self.selected_summary()
        self.toggle_button.setEnabled(summary is not None)
        if summary is None:
            self.toggle_button.setText("启用选中的经验包")
        elif summary.enabled:
            self.toggle_button.setText("停用选中的经验包")
        else:
            self.toggle_button.setText("启用选中的经验包")

    def toggle_selected_pack(self) -> None:
        """在用户确认后启用或停用经验包，完成后返回空。"""
        summary = self.selected_summary()
        if summary is None:
            return
        turning_on = not summary.enabled
        if turning_on:
            answer = QMessageBox.question(
                self,
                "启用经验包",
                "启用后，这个经验包会作为不可信参考提供给 AI。"
                "AI 仍会在本机重新验证，不会执行包内文本。\n\n确定启用吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        try:
            self._service.set_enabled(summary.pack_id, turning_on)
        except (ValueError, RuntimeError, OSError) as error:
            QMessageBox.warning(self, "操作失败", str(error))
            return
        self.status_label.setText("经验包状态已更新。")
        self.refresh_packs()

    def import_pack(self) -> None:
        """选择并导入与当前游戏匹配的经验包，完成后返回空。"""
        file_path, _selected_filter = QFileDialog.getOpenFileName(
            self,
            "导入游戏经验包",
            "",
            "游戏经验包 (*.json)",
        )
        if not file_path:
            return
        try:
            imported_path = self._service.import_pack(file_path)
        except (ValueError, RuntimeError, OSError) as error:
            QMessageBox.warning(self, "导入失败", str(error))
            return
        QMessageBox.information(
            self,
            "导入成功",
            f"经验包已保存到：\n{imported_path}\n\n它默认处于停用状态，请确认来源后手动启用。",
        )
        self.refresh_packs()

    def open_pack_folder(self) -> None:
        """在资源管理器中打开当前游戏经验包目录，完成后返回空。"""
        try:
            directory = self._service.pack_directory()
        except (ValueError, RuntimeError, OSError) as error:
            QMessageBox.warning(self, "无法打开目录", str(error))
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(directory))))

    def closeEvent(self, event: QCloseEvent) -> None:
        """等待后台读取结束后关闭窗口，完成后返回空。"""
        if self._load_worker is not None and self._load_worker.isRunning():
            self._load_worker.wait(3000)
        event.accept()
