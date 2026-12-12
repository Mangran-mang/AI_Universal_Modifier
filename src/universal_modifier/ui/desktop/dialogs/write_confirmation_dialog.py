"""在主线程显示本次持久改动的实际内容。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPlainTextEdit, QVBoxLayout, QWidget

from universal_modifier.application.services.write_confirmation import WritePreview


def confirm_write(parent: QWidget, preview: WritePreview) -> bool:
    dialog = QDialog(parent)
    dialog.setWindowTitle("确认游戏文件改动")
    dialog.resize(600, 400)
    layout = QVBoxLayout(dialog)
    for text in (f"{preview.action} · {preview.game}", str(preview.path)):
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setText(text)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(label)
    detail = QPlainTextEdit()
    detail.setReadOnly(True)
    detail.setPlainText(preview.detail)
    layout.addWidget(detail)
    layout.addWidget(QLabel("这项改动会保留到游戏重启后。请先保存并退出游戏。"))
    buttons = QDialogButtonBox()
    accept = buttons.addButton("确认本次改动", QDialogButtonBox.ButtonRole.AcceptRole)
    accept.setAutoDefault(False)
    cancel = buttons.addButton("取消", QDialogButtonBox.ButtonRole.RejectRole)
    cancel.setDefault(True)
    cancel.setFocus()
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    try:
        return dialog.exec() == QDialog.DialogCode.Accepted
    finally:
        dialog.deleteLater()
