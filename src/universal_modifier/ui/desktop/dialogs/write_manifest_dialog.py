"""展示本工具写入过哪些文件的对话框。"""

from collections.abc import Sequence

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from universal_modifier.domain.models.write_manifest import WriteManifestEntry

INTRO_LINES = (
    "此处展示近期存档、配置和 SQLite 写入记录。",
    "",
    "备份位置通常在 data\\备份\\ 下。恢复前请退出游戏，先保留现有存档。",
    "资源包备份保存在资源旁的专用目录。模组与资源包操作不在本清单内。",
)


class WriteManifestDialog(QDialog):
    """列出全部文件写入记录和对应的备份位置。"""

    def __init__(
        self,
        entries: Sequence[WriteManifestEntry],
        data_directory_text: str = "",
        parent: QWidget | None = None,
    ) -> None:
        """展示写入清单，初始化后返回空。"""
        super().__init__(parent)
        self.setWindowTitle("我改过哪些文件")
        self.setMinimumWidth(680)
        self.setMinimumHeight(520)
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(12)

        browser = QTextBrowser()
        browser.setObjectName("SelectionCard")
        browser.setOpenExternalLinks(False)
        browser.setPlainText(_render(entries, data_directory_text))
        layout.addWidget(browser, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)


def _render(
    entries: Sequence[WriteManifestEntry],
    data_directory_text: str,
) -> str:
    """把清单渲染成纯文本，返回字符串。"""
    lines = list(INTRO_LINES)
    if data_directory_text:
        lines.insert(2, f"   当前数据目录：{data_directory_text}")
        lines.insert(3, "")
    file_entries = [item for item in entries if item.is_file_write]
    if not file_entries:
        lines.append("近期记录里还没有修改过任何游戏文件。")
        return "\n".join(lines)

    lines.append(f"文件写入记录共 {len(file_entries)} 条，最新的在最上面：")
    lines.append("")
    for entry in file_entries:
        state = "成功" if entry.success else "未成功"
        lines.append(f"[{entry.recorded_at}] {entry.game_name or '未知游戏'} · {state}")
        lines.append(f"  文件：{entry.target_path}")
        if entry.fields:
            lines.append(f"  字段：{'、'.join(entry.fields)}")
        if entry.values:
            lines.append(f"  改成：{entry.values}")
        if entry.backup_path:
            lines.append(f"  备份：{entry.backup_path}")
        else:
            lines.append("  备份：未记录备份路径")
        if entry.detail:
            lines.append(f"  说明：{entry.detail}")
        lines.append("")
    return "\n".join(lines)
