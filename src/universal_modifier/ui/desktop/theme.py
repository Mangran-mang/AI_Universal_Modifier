"""桌面应用的统一视觉样式。"""


def application_stylesheet() -> str:
    return """
    QWidget {
        font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
        font-size: 14px;
        color: #202124;
    }
    QMainWindow, QDialog, QFrame#Header { background: #fafafa; }
    QFrame#Header { border-bottom: 1px solid #dcdce1; }
    QFrame#Panel, QWidget#ChatMessages { background: white; }
    QFrame#Sidebar { background: #f3f3f5; }
    QFrame#Inspector { background: #f8f8fa; }
    QSplitter::handle { background: #dedee2; }
    QSplitter::handle:hover { background: #95b9df; }
    QLabel#Brand { font-size: 17px; font-weight: 650; }
    QLabel#PanelTitle { font-size: 25px; font-weight: 700; }
    QLabel#WelcomeTitle { font-size: 28px; font-weight: 700; }
    QLabel#InspectorTitle { font-size: 18px; font-weight: 650; }
    QLabel#SidebarTitle, QLabel#PanelEyebrow {
        color: #62646b; font-size: 12px; font-weight: 600;
    }
    QLabel#SectionTitle, QLabel#SelectionName, QLabel#EmptyTitle {
        color: #242529; font-size: 15px; font-weight: 650;
    }
    QLabel#Muted, QLabel#Description, QLabel#BrandSubtitle {
        color: #63666e; font-size: 12px;
    }
    QLabel#ModelChip, QLabel#StepNumber {
        background: #eeeeF1; color: #555860; border-radius: 10px;
        padding: 4px 10px; font-size: 12px;
    }
    QPushButton {
        background: white; color: #25262a; border: 1px solid #d6d6dc;
        border-radius: 8px; min-height: 32px; padding: 0 12px; font-weight: 500;
    }
    QPushButton:hover { background: #f1f2f5; border-color: #bdbec5; }
    QPushButton:pressed { background: #e5e6eb; }
    QPushButton#SettingsButton { min-height: 29px; font-size: 12px; }
    QPushButton#SmallButton {
        min-height: 25px; padding: 0 8px; border-radius: 7px; font-size: 12px;
    }
    QPushButton#AddButton {
        min-height: 0; padding: 0; background: #e4e4e8; border: none;
        border-radius: 8px; font-size: 19px;
    }
    QPushButton#AddButton:hover { background: #d8d9e0; }
    QPushButton#MoreButton {
        min-height: 25px; padding: 0 8px; border-radius: 7px; color: #53565d;
    }
    QPushButton#MoreButton::menu-indicator { width: 0; }
    QPushButton#PrimaryButton, QPushButton#SendButton {
        background: #006bd6; border: 1px solid #0064c9; color: white;
        font-weight: 600;
    }
    QPushButton#SendButton { min-height: 28px; border-radius: 8px; font-size: 12px; }
    QPushButton#PrimaryButton:hover, QPushButton#SendButton:hover { background: #005cb9; }
    QPushButton#PrimaryButton:pressed, QPushButton#SendButton:pressed { background: #004d9c; }
    QPushButton#TextButton {
        background: transparent; color: #0062bc; border: 1px solid transparent;
        min-height: 23px; padding: 0 4px; font-size: 12px;
    }
    QPushButton#TextButton::menu-indicator { width: 0; }
    QPushButton#TextButton:hover { background: #edf4fc; }
    QPushButton:checked { background: #e0edfc; color: #125ca3; }
    QPushButton:focus, QPushButton#TextButton:focus, QPushButton#AddButton:focus,
    QPushButton#PrimaryButton:focus, QPushButton#SendButton:focus { border: 1px solid #3383df; }
    QPushButton:disabled, QPushButton#PrimaryButton:disabled, QPushButton#SendButton:disabled {
        color: #777a82; background: #eaeaec; border-color: #e3e3e7;
    }
    QFrame#SelectionCard, QFrame#PendingCard {
        background: white; border: 1px solid #dedee3; border-radius: 13px;
    }
    QLineEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
        background: white; color: #202124; border: 1px solid #ccccd2;
        border-radius: 7px; padding: 6px 9px; selection-background-color: #c4e2ff;
        selection-color: #151619;
    }
    QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus,
    QSpinBox:focus, QDoubleSpinBox:focus { border-color: #3889df; }
    QSpinBox#CampaignAmount::up-button, QSpinBox#CampaignAmount::down-button {
        width: 0px; height: 0px;
    }
    QSpinBox#CampaignAmount QLineEdit { background: transparent; border: 0; padding: 0; }
    QFrame#Composer { background: #fafafb; border: 1px solid #c8c9d0; border-radius: 15px; }
    QPlainTextEdit#ComposerInput { background: transparent; border: 0; border-radius: 4px; padding: 1px; }
    QFrame#Composer[editing="true"] { border-color: #3b88db; }
    QScrollArea, QScrollArea#ChatHistory { background: transparent; border: 0; }
    QWidget#FieldContainer { background: #f8f8fa; }
    QScrollBar:vertical { background: transparent; width: 8px; margin: 2px 0; }
    QScrollBar::handle:vertical { background: #c4c5cb; border-radius: 3px; min-height: 22px; }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
    QListWidget#SessionList { background: transparent; border: none; outline: 0; }
    QListWidget#SessionList::item {
        border: 1px solid transparent; border-radius: 8px; padding: 2px 7px; color: #393b42;
    }
    QListWidget#SessionList::item:hover { background: #e9e9ed; }
    QListWidget#SessionList::item:selected { background: #dde8f7; color: #164d80; }
    QListWidget#PackList, QTextBrowser#LessonReader {
        background: white; border: 1px solid #dfdfe4; border-radius: 10px; padding: 8px;
    }
    QListWidget#PackList::item { padding: 6px 9px; border-radius: 7px; }
    QListWidget#PackList::item:hover { background: #f5f5f7; }
    QListWidget#PackList::item:selected { background: #deebfc; color: #154e83; }
    QFrame#AssistantBubble { background: #f1f1f4; border-radius: 14px; }
    QFrame#UserBubble { background: #006bd6; border-radius: 14px; }
    QLabel#BubbleRole { color: #5f626a; font-size: 11px; font-weight: 600; }
    QTextEdit#BubbleText { background: transparent; border: none; color: #232429; font-size: 14px; }
    QFrame#UserBubble QTextEdit#BubbleText { color: white; }
    QFrame#UserBubble QLabel#BubbleRole { color: #e4f2ff; }
    QLabel#GameTip { color: #5e6169; font-size: 12px; padding: 4px 0; }
    QLabel#ChatStatus { color: #125b9b; background: #eef5fd; border-radius: 7px; padding: 6px 10px; }
    QLabel#ErrorText { color: #a42827; font-size: 12px; }
    QLabel#Status {
        background: #f3f3f5; border-top: 1px solid #dedee2; color: #62656c;
        font-size: 11px; padding: 4px 16px;
    }
    QMenu { background: #fcfcfd; border: 1px solid #d7d7dc; padding: 5px; }
    QMenu::item { padding: 7px 16px; border-radius: 5px; }
    QMenu::item:selected { background: #006bd6; color: white; }
    QTabWidget::pane { border: none; }
    QTabBar::tab { background: #ededf0; padding: 6px 15px; border: 1px solid #dadbe0; }
    QTabBar::tab:first { border-top-left-radius: 7px; border-bottom-left-radius: 7px; }
    QTabBar::tab:last { border-top-right-radius: 7px; border-bottom-right-radius: 7px; }
    QTabBar::tab:selected { background: white; color: #005db6; font-weight: 600; }
    QToolTip { background: #33353a; color: white; border: 0; padding: 5px; }
    """
