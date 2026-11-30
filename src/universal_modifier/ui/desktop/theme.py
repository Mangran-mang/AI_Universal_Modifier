"""桌面应用的统一浅色视觉样式。"""


def application_stylesheet() -> str:
    """生成桌面组件样式表，并返回 Qt 样式字符串。"""
    return """
    QWidget {
        font-family: "Microsoft YaHei UI", "Segoe UI";
        font-size: 14px;
        color: #172033;
    }
    QMainWindow, QDialog {
        background: #f3f6fb;
    }
    QFrame#Header {
        background: #ffffff;
        border-bottom: 1px solid #e4e9f2;
    }
    QLabel#Brand {
        font-size: 21px;
        font-weight: 700;
        color: #111a2e;
    }
    QLabel#BrandSubtitle, QLabel#Muted, QLabel#Description {
        color: #718096;
        font-size: 12px;
    }
    QLabel#ModelChip {
        background: #eef3ff;
        color: #3659c7;
        border: 1px solid #dce5ff;
        border-radius: 8px;
        padding: 7px 11px;
        font-size: 12px;
        font-weight: 600;
    }
    QFrame#Panel {
        background: #ffffff;
        border: 1px solid #e3e8f1;
        border-radius: 14px;
    }
    QLabel#PanelEyebrow {
        color: #5874c8;
        font-size: 11px;
        font-weight: 700;
    }
    QLabel#PanelTitle {
        color: #172033;
        font-size: 18px;
        font-weight: 700;
    }
    QLabel#SectionTitle {
        color: #2a354c;
        font-size: 13px;
        font-weight: 600;
    }
    QPushButton {
        min-height: 38px;
        border-radius: 9px;
        padding: 0 15px;
        font-weight: 600;
    }
    QPushButton#PrimaryButton, QPushButton#SendButton {
        background: #456bd8;
        color: #ffffff;
        border: 1px solid #456bd8;
    }
    QPushButton#PrimaryButton:hover, QPushButton#SendButton:hover {
        background: #365bc2;
    }
    QPushButton#SecondaryButton, QPushButton#SettingsButton {
        background: #ffffff;
        color: #33415e;
        border: 1px solid #dce2ec;
    }
    QPushButton#SmallButton {
        min-height: 26px;
        max-height: 26px;
        background: #ffffff;
        color: #667085;
        border: 1px solid #e1e6ef;
        border-radius: 7px;
        font-size: 11px;
        font-weight: 500;
        padding: 0 10px;
    }
    QPushButton#SmallButton:hover {
        background: #f7f9fc;
        color: #33415e;
        border-color: #cfd7e5;
    }
    QPushButton#SecondaryButton:hover, QPushButton#SettingsButton:hover {
        background: #f6f8fc;
        border-color: #bdc9dd;
    }
    QPushButton:disabled {
        background: #e9edf4;
        color: #98a3b5;
        border-color: #e9edf4;
    }
    QPushButton#SendButton:disabled, QPushButton#SmallButton:disabled {
        background: #edf1f7;
        color: #8592a8;
        border-color: #e0e7f1;
    }
    QFrame#SelectionCard, QFrame#PendingCard {
        background: #f4f7ff;
        border: 1px solid #dfe7fb;
        border-radius: 10px;
    }
    QLabel#SelectionName {
        color: #284da9;
        font-size: 15px;
        font-weight: 700;
    }
    QLabel#StepNumber {
        background: #edf1f8;
        color: #64748b;
        border-radius: 10px;
        padding: 3px 7px;
        font-size: 11px;
        font-weight: 700;
    }
    QPlainTextEdit, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {
        background: #ffffff;
        border: 1px solid #dce2ec;
        border-radius: 8px;
        padding: 8px 10px;
        selection-background-color: #cbd9ff;
    }
    QPlainTextEdit:focus, QLineEdit:focus, QComboBox:focus,
    QSpinBox:focus, QDoubleSpinBox:focus {
        border: 1px solid #7592e3;
    }
    QScrollArea {
        border: none;
        background: transparent;
    }
    QScrollArea#ChatHistory {
        background: #f7f9fd;
        border: 1px solid #e3eaf5;
        border-radius: 12px;
    }
    QWidget#ChatMessages {
        background: #f7f9fd;
    }
    QScrollArea#ChatHistory QScrollBar:vertical {
        background: transparent;
        width: 10px;
        margin: 4px 2px;
    }
    QScrollArea#ChatHistory QScrollBar::handle:vertical {
        background: #b7c5db;
        border-radius: 3px;
        min-height: 28px;
    }
    QScrollArea#ChatHistory QScrollBar::add-line:vertical,
    QScrollArea#ChatHistory QScrollBar::sub-line:vertical {
        height: 0px;
    }
    QScrollArea#ChatHistory QScrollBar::add-page:vertical,
    QScrollArea#ChatHistory QScrollBar::sub-page:vertical {
        background: transparent;
    }
    QListWidget#SessionList {
        background: transparent;
        border: none;
        outline: none;
    }
    QListWidget#SessionList::item {
        background: #f7f9fd;
        border: 1px solid #e7ebf3;
        border-radius: 10px;
        color: #33415e;
        padding: 9px 12px;
        margin: 2px 0;
    }
    QListWidget#SessionList::item:hover {
        background: #f1f5ff;
        border-color: #d3dff9;
    }
    QListWidget#SessionList::item:selected {
        background: #e8efff;
        border: 1px solid #aebff0;
        color: #23459c;
    }
    QListWidget#PackList {
        background: #fbfcfe;
        border: 1px solid #e3e8f1;
        border-radius: 10px;
        outline: none;
        padding: 5px;
    }
    QListWidget#PackList::item {
        background: #ffffff;
        border: 1px solid #e8ecf2;
        border-radius: 8px;
        color: #33415e;
        padding: 9px 12px;
        margin: 2px;
    }
    QListWidget#PackList::item:hover {
        background: #f7f9ff;
        border-color: #d3dff9;
    }
    QListWidget#PackList::item:selected {
        background: #e8efff;
        border-color: #aebff0;
        color: #23459c;
    }
    QMenu {
        background: #ffffff;
        border: 1px solid #dce2ec;
        border-radius: 8px;
        padding: 6px;
    }
    QMenu::item {
        padding: 9px 18px;
        border-radius: 6px;
    }
    QMenu::item:selected {
        background: #eef3ff;
        color: #294ba8;
    }
    QFrame#AssistantBubble {
        background: #ffffff;
        border: 1px solid #e1e8f3;
        border-radius: 11px;
    }
    QFrame#UserBubble {
        background: #e8efff;
        border: 1px solid #d8e3ff;
        border-radius: 11px;
    }
    QLabel#BubbleRole {
        color: #596982;
        font-size: 11px;
        font-weight: 700;
    }
    QTextEdit#BubbleText {
        background: transparent;
        border: none;
        color: #26324a;
        font-size: 13px;
    }
    QLabel#ChatStatus {
        background: #edf3ff;
        color: #375692;
        border-radius: 8px;
        font-size: 12px;
        padding: 8px 11px;
    }
    QLabel#EmptyTitle {
        color: #35415a;
        font-size: 16px;
        font-weight: 700;
    }
    QLabel#GameTip {
        background: #fff8e8;
        border: 1px solid #f0dfb7;
        border-radius: 8px;
        color: #815d1f;
        font-size: 12px;
        padding: 9px 11px;
    }
    QLabel#ErrorText {
        color: #c23b3b;
        font-size: 12px;
    }
    QLabel#Status {
        color: #7a869b;
        font-size: 11px;
    }
    QSplitter::handle {
        background: transparent;
        width: 12px;
    }
    QToolTip {
        background: #172033;
        color: #ffffff;
        border: none;
        padding: 6px;
    }
    """
