"""按当前游戏展示文件历史并恢复已核验的备份。"""

from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QListWidget, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from universal_modifier.application.services.write_confirmation import WritePreview
from universal_modifier.domain.models.write_manifest import WriteManifestEntry
from universal_modifier.ui.desktop.dialogs.write_confirmation_dialog import confirm_write


def _local_time(value: str) -> str:
    try:
        return datetime.fromisoformat(value).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return value


class BackupDialog(QDialog):
    def __init__(
        self, workspace, reader: Callable[[], Sequence[WriteManifestEntry]],
        restore: Callable[[WriteManifestEntry], Path], parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"备份与恢复 · {workspace.name}")
        self.resize(700, 540)
        self._reader = reader
        self._restore = restore
        self._workspace = workspace
        self._future: Future[Path] | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._poll)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        title = QLabel("存档与配置文件")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)
        self.summary = QLabel()
        layout.addWidget(self.summary)
        self.history = QListWidget()
        self.history.currentRowChanged.connect(self._select)
        layout.addWidget(self.history, 3)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        layout.addWidget(self.detail, 2)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.close_button = QPushButton("关闭")
        self.close_button.clicked.connect(self.reject)
        self.restore_button = QPushButton("恢复这份备份")
        self.restore_button.setObjectName("PrimaryButton")
        self.restore_button.setAutoDefault(False)
        self.restore_button.clicked.connect(self._confirm)
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)
        buttons.addWidget(self.restore_button)
        layout.addLayout(buttons)
        self._refresh()

    def _refresh(self) -> None:
        self.history.clear()
        self.entries = [
            entry for entry in self._reader()
            if entry.is_file_write and entry.workspace_id == self._workspace.id
        ]
        sizes = {}
        self._available = set()
        for entry in self.entries:
            if entry.backup_path:
                path = Path(entry.backup_path)
                try:
                    if path.is_file():
                        sizes[path] = path.stat().st_size
                        self._available.add(entry.backup_path)
                except (OSError, ValueError):
                    pass
            result = "成功" if entry.success else "未完成"
            self.history.addItem(
                f"{_local_time(entry.recorded_at)}   {result}   {Path(entry.target_path).name}   "
                f"{'、'.join(entry.fields)[:48]}"
            )
        self.summary.setText(
            f"近期 {len(self.entries)} 条记录  ·  {len(sizes)} 份备份  ·  "
            f"{sum(sizes.values()) / 1024:,.1f} KB"
        )
        if self.entries:
            self.history.setCurrentRow(0)
        else:
            self.restore_button.setEnabled(False)
            self.detail.setPlainText("当前游戏还没有存档写入记录。资源包请通过原来的还原入口处理。")

    def _select(self, index: int) -> None:
        if index < 0:
            return
        entry = self.entries[index]
        self.detail.setPlainText(
            f"游戏文件  {entry.target_path}\n备份位置  {entry.backup_path or '未记录'}\n"
            f"写入内容  {entry.values}\n结果  {entry.detail}"
        )
        if entry.backup_path and entry.backup_path not in self._available:
            self.restore_button.setEnabled(False)
            self.status.setText("未找到这份备份文件，不能恢复。")
            return
        self.restore_button.setEnabled(entry.can_restore)
        self.status.setText(
            "恢复前请退出游戏。文件已有新进度时会停止恢复。"
            if entry.can_restore else "缺少完整的校验记录，或当时写入未成功，仅供查看。"
        )

    def _confirm(self) -> None:
        index = self.history.currentRow()
        if index < 0 or self._future is not None:
            return
        entry = self.entries[index]
        if not entry.can_restore or not confirm_write(self, WritePreview(
            self._workspace.name, "恢复整个文件", Path(entry.target_path),
            f"恢复到 {_local_time(entry.recorded_at)} 的操作之前。\n"
            f"备份文件  {entry.backup_path}\n当时的改动  {entry.detail}\n\n"
            "恢复会替换整个文件。当前版本会另外备份，可再次恢复。",
        )):
            return
        self.history.setEnabled(False)
        self.restore_button.setEnabled(False)
        self.close_button.setEnabled(False)
        self.status.setText("正在核验文件、备份当前版本并恢复……")
        pool = ThreadPoolExecutor(max_workers=1)
        self._future = pool.submit(self._restore, entry)
        pool.shutdown(wait=False)
        self._timer.start()

    def _poll(self) -> None:
        if self._future is None or not self._future.done():
            return
        self._timer.stop()
        future, self._future = self._future, None
        self.history.setEnabled(True)
        self.close_button.setEnabled(True)
        try:
            before = future.result()
        except Exception as error:
            self.status.setText(f"恢复未完成。{error}")
            self.restore_button.setEnabled(True)
            return
        try:
            self._refresh()
        except (OSError, ValueError, RuntimeError):
            self.status.setText(f"已恢复，清单刷新失败。恢复前的备份在 {before}")
            return
        self.status.setText(f"已恢复并校验。恢复前的备份在 {before}")

    def reject(self) -> None:
        if self._future is None:
            super().reject()
