"""当前游戏的经验包导入和启用管理对话框。"""

from html import escape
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
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from universal_modifier.application.services.experience_pack_service import ExperiencePackService
from universal_modifier.domain.models.experience import ExperienceRecord, MethodScope
from universal_modifier.domain.models.experience_pack import ExperiencePackSummary
from universal_modifier.ui.desktop.theme import active_palette
from universal_modifier.ui.desktop.backend_client import BackendPacks


class PackListWorker(QThread):
    """在后台读取游戏指纹和经验包列表。"""

    completed = Signal(object)
    lessons_loaded = Signal(object)
    lessons_failed = Signal(str)
    failed = Signal(str)
    imported = Signal(object)
    directory = Signal(object)

    def __init__(self, service: ExperiencePackService | BackendPacks, parent=None, *, action=None) -> None:
        """保存经验包服务，初始化线程后返回空。"""
        super().__init__(parent)
        self._service = service
        self._action = action

    def run(self) -> None:
        """读取经验包并发送结果，结束后返回空。"""
        if self._action:
            name, *args = self._action
            try:
                if name == "toggle":
                    self._service.set_enabled(*args)
                elif name == "import":
                    self.imported.emit(self._service.import_pack(*args))
                elif name == "directory":
                    self.directory.emit(self._service.pack_directory())
            except (ValueError, RuntimeError, OSError) as error:
                self.failed.emit(str(error))
                return
        try:
            self.lessons_loaded.emit(self._service.local_lessons())
        except (ValueError, RuntimeError, OSError) as error:
            self.lessons_failed.emit(str(error))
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
        service: ExperiencePackService | BackendPacks,
        game_name: str,
        parent: QWidget | None = None,
    ) -> None:
        """构建经验包列表和操作区，初始化后返回空。"""
        super().__init__(parent)
        self._service = service
        self._summaries: dict[str, ExperiencePackSummary] = {}
        self._load_worker: PackListWorker | None = None
        self.setWindowTitle("经验库")
        self.resize(760, 620)
        self.setModal(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 22, 24, 18)
        outer.setSpacing(14)
        title = QLabel(game_name)
        title.setTextFormat(Qt.TextFormat.PlainText)
        title.setObjectName("PanelTitle")
        outer.addWidget(title)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs, 1)
        self.lesson_reader = QTextBrowser()
        self.lesson_reader.setObjectName("LessonReader")
        self.lesson_reader.setAccessibleName("本机经验")
        self.lesson_reader.setOpenLinks(False)
        self.lesson_reader.setPlainText("正在读取本机经验…")
        self.tabs.addTab(self.lesson_reader, "本机经验")
        packs_page = QWidget()
        self.tabs.addTab(packs_page, "外部经验包")
        layout = QVBoxLayout(packs_page)
        layout.setContentsMargins(0, 12, 0, 0)
        layout.setSpacing(12)
        description = QLabel("导入的经验包默认停用。手动启用后，AI 可以检索其中的方法。")
        description.setObjectName("Description")
        description.setWordWrap(True)
        layout.addWidget(description)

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
        layout.addLayout(action_row)
        outer.addWidget(close_button, 0, Qt.AlignmentFlag.AlignRight)
        self.refresh_packs()

    def display_lessons(self, records: list[ExperienceRecord]) -> None:
        sections = []
        for record in records:
            scope = "此游戏" if record.scope is MethodScope.GAME else "通用方法"
            source = {"verified": "项目实测", "auto": "自动记录"}.get(record.source, "AI 总结")
            steps = "".join(f"<li>{escape(step)}</li>" for step in record.steps)
            evidence = f"<p><b>验证记录</b>　{escape(record.evidence)}</p>" if record.evidence else ""
            sections.append(
                f'<p style="color:{active_palette().text_secondary}">{scope}　·　{source}</p>'
                f'<h3>{escape(record.task)}</h3><p>{escape(record.why_success)}</p>'
                f'<ol>{steps}</ol>{evidence}'
            )
        self.lesson_reader.setHtml("<hr>".join(sections) or "<p>当前还没有可用经验。</p>")

    def refresh_packs(self, *, action=None) -> None:
        """在后台重新读取经验包并刷新列表，完成后返回空。"""
        if self._load_worker is not None and self._load_worker.isRunning():
            return
        self.status_label.setText("正在读取经验包和游戏指纹……")
        self.import_button.setEnabled(False)
        self.open_folder_button.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.toggle_button.setEnabled(False)
        worker = PackListWorker(self._service, self, action=action)
        worker.directory.connect(self._show_directory)
        worker.imported.connect(self._imported)
        worker.lessons_loaded.connect(self.display_lessons)
        worker.lessons_failed.connect(self.lesson_reader.setPlainText)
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
        self.refresh_packs(action=("toggle", summary.pack_id, turning_on))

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
        self.refresh_packs(action=("import", file_path))

    def _imported(self, imported_path):
        QMessageBox.information(
            self,
            "导入成功",
            f"经验包已保存到：\n{imported_path}\n\n它默认处于停用状态，请确认来源后手动启用。",
        )

    def open_pack_folder(self) -> None:
        """在资源管理器中打开当前游戏经验包目录，完成后返回空。"""
        self.refresh_packs(action=("directory",))

    def _show_directory(self, directory):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(directory))))

    def closeEvent(self, event: QCloseEvent) -> None:
        """等待后台读取结束后关闭窗口，完成后返回空。"""
        if self._load_worker is not None and self._load_worker.isRunning():
            event.ignore()
            self._load_worker.finished.connect(self.close)
            return
        event.accept()
