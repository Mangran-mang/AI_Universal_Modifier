"""游戏会话名称和游戏类型设置对话框。"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class SessionDetailsDialog(QDialog):
    """让用户设置易识别的游戏会话名称。"""

    def __init__(
        self,
        default_name: str,
        rename: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        """构建会话名称表单，初始化后返回空。"""
        super().__init__(parent)
        self.setWindowTitle("重命名游戏会话" if rename else "添加游戏会话")
        self.setMinimumWidth(470)
        self.setModal(True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 28, 28, 24)
        layout.setSpacing(12)

        eyebrow = QLabel("游戏会话" if rename else "添加游戏")
        eyebrow.setObjectName("PanelEyebrow")
        title = QLabel("修改会话设置" if rename else "给这个游戏起个名字")
        title.setObjectName("PanelTitle")
        description = QLabel("进程名称可能不方便辨认，请填写一个你自己容易识别的会话名称。")
        description.setObjectName("Description")
        description.setWordWrap(True)
        layout.addWidget(eyebrow)
        layout.addWidget(title)
        layout.addWidget(description)
        layout.addSpacing(6)

        name_label = QLabel("会话名称")
        name_label.setObjectName("SectionTitle")
        self.name_input = QLineEdit(default_name)
        self.name_input.setPlaceholderText("例如：星露谷、暗黑地牢、我的肉鸽存档")
        self.name_input.selectAll()
        layout.addWidget(name_label)
        layout.addWidget(self.name_input)

        self.error_label = QLabel("")
        self.error_label.setObjectName("ErrorText")
        layout.addWidget(self.error_label)
        layout.addSpacing(6)

        button_row = QHBoxLayout()
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("SecondaryButton")
        self.cancel_button.clicked.connect(self.reject)
        self.confirm_button = QPushButton("保存会话名称" if rename else "创建游戏会话")
        self.confirm_button.setObjectName("PrimaryButton")
        self.confirm_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.confirm_button.clicked.connect(self.accept_details)
        button_row.addStretch(1)
        button_row.addWidget(self.cancel_button)
        button_row.addWidget(self.confirm_button)
        layout.addLayout(button_row)

        self.name_input.returnPressed.connect(self.accept_details)

    def selected_name(self) -> str:
        """读取用户填写的会话名称，并返回去除首尾空白的文本。"""
        return self.name_input.text().strip()

    def accept_details(self) -> None:
        """校验会话名称并关闭对话框，名称为空时显示错误。"""
        if not self.selected_name():
            self.error_label.setText("请输入一个会话名称")
            self.name_input.setFocus()
            return
        self.accept()
