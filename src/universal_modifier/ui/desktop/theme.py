"""桌面应用的统一视觉样式：设计令牌、浅色与深色两套主题和 QSS 生成。

设计令牌集中在这里，界面代码只引用语义名（objectName），不写死颜色。
切换主题时重新生成整份样式表即可，不需要改动任何界面代码。
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Palette:
    """一组语义化颜色令牌，描述一套主题的全部用色。"""

    name: str
    # 表面层次：从最底层窗口到最上层浮层
    window: str
    surface: str
    surface_alt: str
    surface_sunken: str
    surface_hover: str
    surface_pressed: str
    # 描边
    border: str
    border_strong: str
    # 文字
    text: str
    text_secondary: str
    text_tertiary: str
    # 强调色
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_soft: str
    accent_border: str
    on_accent: str
    action: str
    action_hover: str
    action_end: str
    # 语义色
    success: str
    success_soft: str
    success_border: str
    warning: str
    warning_soft: str
    warning_border: str
    danger: str
    danger_soft: str
    danger_border: str
    # 气泡与浮层
    bubble_assistant: str
    overlay: str
    shadow: str
    selection: str
    selection_text: str
    tooltip: str
    tooltip_text: str


LIGHT = Palette(
    name="light",
    window="#f4f5fb",
    surface="#ffffff",
    surface_alt="#f6f7fc",
    surface_sunken="#eff1f9",
    surface_hover="#e9ecf8",
    surface_pressed="#dedff5",
    border="#e1e4f0",
    border_strong="#cdd3e6",
    text="#20243d",
    text_secondary="#515b77",
    text_tertiary="#69738e",
    accent="#5445cb",
    accent_hover="#4836bd",
    accent_pressed="#4134ae",
    accent_soft="#eae9ff",
    accent_border="#c8c4fc",
    on_accent="#ffffff",
    action="#5358dc",
    action_hover="#494ac9",
    action_end="#6b48d9",
    success="#15803d",
    success_soft="#e8f6ec",
    success_border="#b9e2c7",
    warning="#b45309",
    warning_soft="#fdf4e4",
    warning_border="#f0d7ab",
    danger="#b42318",
    danger_soft="#fdeceb",
    danger_border="#f3c4c0",
    bubble_assistant="#f1f3fb",
    overlay="#ffffff",
    shadow="rgba(16, 24, 40, 0.10)",
    selection="#d9d6ff",
    selection_text="#111418",
    tooltip="#1f2329",
    tooltip_text="#f4f5f7",
)


DARK = Palette(
    name="dark",
    window="#101321",
    surface="#191d30",
    surface_alt="#141829",
    surface_sunken="#222740",
    surface_hover="#292f4b",
    surface_pressed="#343b59",
    border="#2b324b",
    border_strong="#414a6a",
    text="#eef1ff",
    text_secondary="#bec6df",
    text_tertiary="#98a3c4",
    accent="#b0a9ff",
    accent_hover="#c5c0ff",
    accent_pressed="#5049bd",
    accent_soft="#302e58",
    accent_border="#554e96",
    on_accent="#ffffff",
    action="#565bda",
    action_hover="#6764e0",
    action_end="#714edc",
    success="#4ade80",
    success_soft="#132a1e",
    success_border="#215033",
    warning="#fbbf24",
    warning_soft="#2d2411",
    warning_border="#574419",
    danger="#f87171",
    danger_soft="#2e1717",
    danger_border="#592727",
    bubble_assistant="#242a42",
    overlay="#1f253c",
    shadow="rgba(0, 0, 0, 0.40)",
    selection="#4b468e",
    selection_text="#f4f5f7",
    tooltip="#f4f5f7",
    tooltip_text="#15181d",
)

@dataclass(frozen=True, slots=True)
class LivePalette:
    glass: tuple[str, str, str]
    signal: str
    orbit: str
    points: tuple[str, ...]
    ticks: str
    grid: str


_LIVE = {
    "light": LivePalette(
        ("#eef3ff", "#f6f7ff", "#ece9ff"), "#1264aa", "#5942cb",
        ("#a6bde9", "#8688e3", "#4b65c9", "#3744a8"), "#8599cf", "#5268ad",
    ),
    "dark": LivePalette(
        ("#09152d", "#10152e", "#1e173b"), "#72e4ff", "#b5abff",
        ("#405795", "#786fcb", "#78b3ff", "#8ef6ff"), "#506498", "#89aefe",
    ),
}


def live_palette() -> LivePalette:
    return _LIVE[_active_theme]


FRAME_INTERVAL_MS = 16

PALETTES: dict[str, Palette] = {"light": LIGHT, "dark": DARK}

# 当前生效的主题名。界面里需要自己取色的地方（图标、绘制）从这里读。
_active_theme = "light"


def set_active_theme(name: str) -> Palette:
    """切换当前生效的主题并返回对应调色板，未知主题回退到浅色。"""
    global _active_theme
    _active_theme = name if name in PALETTES else "light"
    return PALETTES[_active_theme]


def active_palette() -> Palette:
    """读取当前生效的调色板，返回调色板对象。"""
    return PALETTES[_active_theme]


def is_dark() -> bool:
    """判断当前是否为深色主题，返回布尔值。"""
    return _active_theme == "dark"


# 样式表模板。用 @{令牌名} 占位，生成时逐个替换，
# 这样模板里的花括号不需要转义，改样式时不容易出错。
_TEMPLATE = """
QWidget {
    font-family: "Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", sans-serif;
    font-size: 14px;
    color: @{text};
}
QMainWindow, QDialog, QFrame#PreviewRoot { background: @{window}; }
QFrame#Header {
    background: @{surface};
    border-bottom: 1px solid @{border};
}
QFrame#Panel, QWidget#ChatMessages { background: @{surface}; }
QFrame#Sidebar { background: @{surface_alt}; }
QFrame#Inspector { background: @{surface_alt}; }
QFrame#Floating { background: @{surface}; }

QSplitter::handle { background: @{border}; }
QSplitter::handle:hover { background: @{accent_border}; }

/* ---------- 文字层级 ---------- */
QLabel#Brand { font-size: 16px; font-weight: 650; }
QLabel#BrandSubtitle { color: @{text_tertiary}; font-size: 12px; }
QLabel#PanelTitle { font-size: 20px; font-weight: 700; }
QLabel#WelcomeTitle { font-size: 26px; font-weight: 700; }
QLabel#InspectorTitle { font-size: 16px; font-weight: 650; }
QLabel#SidebarTitle { font-size: 16px; font-weight: 650; }
QLabel#PanelEyebrow {
    color: @{accent}; font-size: 12px; font-weight: 600;
}
QLabel#SectionTitle, QLabel#SelectionName, QLabel#EmptyTitle {
    color: @{text}; font-size: 14px; font-weight: 650;
}
QLabel#FieldLabel { color: @{text_secondary}; font-size: 13px; font-weight: 600; }
QLabel#Muted, QLabel#Description {
    color: @{text_secondary}; font-size: 12px;
}
QLabel#Hint { color: @{text_tertiary}; font-size: 12px; }
QLabel#ErrorText { color: @{danger}; font-size: 12px; }
QLabel#GameTip {
    color: @{text_secondary}; font-size: 12px;
    background: @{bubble_assistant}; border-radius: 10px; padding: 8px 12px;
}
QListWidget#ActivitySteps { background: transparent; border: none; padding: 0; }
QListWidget#ActivitySteps::item { border: none; padding: 0; }
QLabel#ModelChip, QLabel#StepNumber {
    background: @{accent_soft}; color: @{accent};
    border: 1px solid transparent; border-radius: 12px;
    padding: 4px 11px; font-size: 12px;
}
QLabel#Status {
    background: @{surface_alt}; border-top: 1px solid @{border};
    color: @{text_tertiary}; font-size: 11px; padding: 5px 18px;
}

/* ---------- 语义徽章 ---------- */
QLabel#StatusBadge {
    border-radius: 10px; padding: 3px 10px; font-size: 12px; font-weight: 600;
    background: @{surface_sunken}; color: @{text_secondary};
    border: 1px solid @{border};
}
QLabel#StatusBadge[level="success"] {
    background: @{success_soft}; color: @{success}; border-color: @{success_border};
}
QLabel#StatusBadge[level="warning"] {
    background: @{warning_soft}; color: @{warning}; border-color: @{warning_border};
}
QLabel#StatusBadge[level="danger"] {
    background: @{danger_soft}; color: @{danger}; border-color: @{danger_border};
}
QLabel#StatusBadge[level="neutral"] {
    background: @{surface_sunken}; color: @{text_secondary}; border-color: @{border};
}

/* ---------- 按钮 ---------- */
QPushButton {
    background: @{surface}; color: @{text}; border: 1px solid @{border_strong};
    border-radius: 8px; min-height: 32px; padding: 0 13px; font-weight: 500;
}
QPushButton:hover { background: @{surface_hover}; border-color: @{text_tertiary}; }
QPushButton:pressed { background: @{surface_pressed}; }
QPushButton:checked {
    background: @{accent_soft}; color: @{accent}; border-color: @{accent_border};
}
QPushButton:focus { border: 1px solid @{accent}; }
QPushButton:disabled {
    color: @{text_tertiary}; background: @{surface_sunken};
    border-color: @{border};
}

/* 次要按钮：弱于默认按钮，用于对话框里的取消、刷新等 */
QPushButton#SecondaryButton {
    background: @{surface_alt}; border-color: @{border};
}
QPushButton#SecondaryButton:checked { background: @{accent_soft}; border-color: @{accent_border}; color: @{accent}; }
QPushButton#SecondaryButton:hover {
    background: @{surface_hover}; border-color: @{border_strong};
}

QPushButton#SettingsButton {
    min-height: 30px; font-size: 13px; border-radius: 9px;
    background: transparent; border: 1px solid transparent; color: @{text_secondary};
}
QPushButton#SettingsButton:hover { background: @{surface_sunken}; color: @{text}; }
QPushButton#LiveDismiss {
    min-height: 0; padding: 0; border-radius: 8px;
    font-size: 12px; border-color: @{accent_border}; color: @{accent}; background: @{surface};
}
QPushButton#LiveDismiss:hover { background: @{accent_soft}; border-color: @{accent}; }
QPushButton#SmallButton[fieldKey] { background: @{accent_soft}; color: @{accent}; border-color: transparent; }
QPushButton#SmallButton[fieldKey]:hover { border-color: @{accent}; }
QPushButton#SmallButton {
    min-height: 27px; padding: 0 10px; border-radius: 7px; font-size: 12px;
}
QPushButton#AddButton {
    min-height: 26px; padding: 0; background: @{accent_soft};
    border: 1px solid transparent; border-radius: 9px; font-size: 16px;
    color: @{text_secondary};
}
QPushButton#AddButton:hover {
    background: @{accent_soft}; border-color: @{accent_border}; color: @{accent};
}
QPushButton#MoreButton {
    min-height: 27px; padding: 0 9px; border-radius: 7px; color: @{text_secondary};
}
QPushButton#MoreButton::menu-indicator { width: 0; }
QPushButton#IconButton {
    min-height: 30px; max-height: 30px; min-width: 30px; max-width: 30px;
    padding: 0; border-radius: 8px; background: transparent;
    border: 1px solid transparent;
}
QPushButton#IconButton:checked { background: @{accent_soft}; }
QPushButton#IconButton:hover { background: @{surface_hover}; border-color: @{border}; }

QPushButton#PrimaryButton, QPushButton#SendButton {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 @{action}, stop:1 @{action_end});
    border: 1px solid transparent; color: @{on_accent};
    font-weight: 600;
}
QPushButton#PrimaryButton:hover, QPushButton#SendButton:hover {
    background: @{action_hover}; border-color: @{action_hover};
}
QPushButton#PrimaryButton:pressed, QPushButton#SendButton:pressed {
    background: @{accent_pressed}; border-color: @{accent_pressed};
}
QPushButton#PrimaryButton:focus, QPushButton#SendButton:focus { border: 1px solid @{accent_border}; }
QPushButton#SendButton { min-height: 30px; border-radius: 8px; font-size: 13px; }
QPushButton#PrimaryButton:disabled, QPushButton#SendButton:disabled {
    color: @{text_tertiary}; background: @{surface_sunken}; border-color: @{border};
}

QPushButton#TextButton {
    background: transparent; color: @{accent}; border: 1px solid transparent;
    min-height: 24px; padding: 0 5px; font-size: 12px;
}
QPushButton#TextButton::menu-indicator { width: 0; }
QPushButton#TextButton:hover { background: @{accent_soft}; }
QPushButton#TextButton:disabled { background: transparent; color: @{text_tertiary}; }

QPushButton#DangerButton { color: @{danger}; border-color: @{danger_border}; }
QPushButton#DangerButton:hover { background: @{danger_soft}; border-color: @{danger}; }

/* ---------- 卡片与分隔 ---------- */
QFrame#SelectionCard, QFrame#PendingCard, QFrame#FieldCard, QFrame#NoteCard {
    background: @{surface}; border: 1px solid @{border}; border-radius: 12px;
}
QFrame#FieldCard:hover { border-color: @{border_strong}; }
QFrame#NoteCard { background: @{surface_alt}; }
QFrame#PendingCard { background: @{surface}; border-color: @{accent_border}; }
QFrame#Divider { background: @{border}; max-height: 1px; border: 0; }
QFrame#ActionBar {
    background: @{surface_alt}; border-top: 1px solid @{border};
    border-bottom-left-radius: 0; border-bottom-right-radius: 0;
}

/* ---------- 输入控件 ---------- */
QLineEdit, QPlainTextEdit, QTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background: @{surface}; color: @{text}; border: 1px solid @{border_strong};
    border-radius: 8px; padding: 6px 10px;
    selection-background-color: @{selection}; selection-color: @{selection_text};
}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {
    border-color: @{text_tertiary};
}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus,
QSpinBox:focus, QDoubleSpinBox:focus { border-color: @{accent}; }
QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {
    background: @{surface_sunken}; color: @{text_tertiary}; border-color: @{border};
}
QLineEdit[readOnly="true"] { background: @{surface_sunken}; color: @{text_secondary}; }
QComboBox::drop-down { border: 0; width: 26px; }
QComboBox::down-arrow {
    width: 0; height: 0; margin-right: 9px;
    border-left: 4px solid transparent; border-right: 4px solid transparent;
    border-top: 5px solid @{text_secondary};
}
QComboBox QAbstractItemView {
    background: @{surface}; border: 1px solid @{border_strong};
    border-radius: 8px; padding: 4px;
    selection-background-color: @{accent_soft}; selection-color: @{accent};
    outline: 0;
}
QSpinBox#CampaignAmount::up-button, QSpinBox#CampaignAmount::down-button {
    width: 0px; height: 0px;
}
QSpinBox#CampaignAmount QLineEdit {
    background: transparent; border: 0; padding: 0; font-size: 15px; font-weight: 600;
}

QCheckBox { spacing: 8px; color: @{text}; }
QCheckBox::indicator {
    width: 17px; height: 17px; border-radius: 5px;
    border: 1px solid @{border_strong}; background: @{surface};
}
QCheckBox::indicator:hover { border-color: @{accent}; }
QCheckBox::indicator:checked {
    background: @{action}; border-color: @{action};
    image: url(:/qt-project.org/styles/commonstyle/images/standardbutton-apply-16.png);
}

QFrame#Composer {
    background: @{surface_alt}; border: 1px solid @{border_strong}; border-radius: 16px;
}
QFrame#Composer:hover { border-color: @{text_tertiary}; }
QFrame#Composer[editing="true"] { background: @{surface}; border-color: @{accent}; }
QPlainTextEdit#ComposerInput {
    background: transparent; border: 0; border-radius: 4px; padding: 1px;
}
QPlainTextEdit#ComposerInput:focus { border: 0; }

/* ---------- 滚动区域与滚动条 ---------- */
QScrollArea, QScrollArea#ChatHistory { background: transparent; border: 0; }
QWidget#FieldContainer { background: transparent; }
QScrollBar:vertical {
    background: transparent; width: 10px; margin: 2px 2px 2px 0;
}
QScrollBar::handle:vertical {
    background: @{border_strong}; border-radius: 4px; min-height: 28px;
}
QScrollBar::handle:vertical:hover { background: @{text_tertiary}; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal {
    background: transparent; height: 10px; margin: 0 2px 2px 2px;
}
QScrollBar::handle:horizontal {
    background: @{border_strong}; border-radius: 4px; min-width: 28px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

/* ---------- 列表 ---------- */
QListWidget {
    background: @{surface}; border: 1px solid @{border}; border-radius: 10px;
    padding: 6px; outline: 0;
}
QListWidget::item {
    border: 1px solid transparent; border-radius: 8px;
    padding: 6px 9px; color: @{text};
}
QListWidget::item:hover { background: @{surface_hover}; }
QListWidget::item:selected {
    background: @{accent_soft}; color: @{accent}; border-color: @{accent_border};
}
QListWidget#SessionList { background: transparent; border: none; padding: 0; }
QListWidget#SessionList::item { padding: 2px 7px; }
QListWidget#SessionList::item:selected { background: transparent; border-color: transparent; }
QListWidget#PackList, QTextBrowser#LessonReader {
    background: @{surface}; border: 1px solid @{border}; border-radius: 10px; padding: 8px;
}
QListWidget#PackList::item { padding: 7px 10px; border-radius: 8px; }
QTextBrowser#LessonReader { padding: 14px 16px; }

/* ---------- 聊天气泡 ---------- */
QFrame#AssistantBubble { background: @{bubble_assistant}; border-radius: 15px; border-top-left-radius: 5px; }
QFrame#UserBubble {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0.6, stop:0 @{action}, stop:1 @{action_end});
    border-radius: 15px; border-top-right-radius: 5px;
}
QLabel#BubbleRole { color: @{text_tertiary}; font-size: 11px; font-weight: 600; }
QTextEdit#BubbleText {
    background: transparent; border: none; color: @{text}; font-size: 14px;
    margin: 0; padding: 0;
}
QTextEdit#BubbleText QWidget { margin: 0; padding: 0; }
QFrame#UserBubble QTextEdit#BubbleText { color: @{on_accent}; }
QFrame#UserBubble QLabel#BubbleRole { color: @{accent_border}; }
QPushButton#OlderButton {
    background: @{surface_alt}; border: 1px solid @{border}; color: @{text_secondary};
    border-radius: 11px; min-height: 22px; padding: 0 12px; font-size: 12px;
}
QPushButton#OlderButton:hover { background: @{surface_hover}; color: @{text}; }

/* ---------- 菜单、标签页、提示 ---------- */
QMenu {
    background: @{overlay}; border: 1px solid @{border_strong};
    border-radius: 10px; padding: 6px;
}
QMenu::item { padding: 8px 18px; border-radius: 6px; color: @{text}; }
QMenu::item:selected { background: @{accent_soft}; color: @{accent}; }
QMenu::item:disabled { color: @{text_tertiary}; }
QMenu::separator { height: 1px; background: @{border}; margin: 5px 8px; }

QTabWidget::pane { border: none; }
QTabBar::tab {
    background: transparent; padding: 7px 16px; margin-right: 2px;
    border: 1px solid transparent; border-radius: 8px; color: @{text_secondary};
}
QTabBar::tab:hover { background: @{surface_hover}; color: @{text}; }
QTabBar::tab:selected {
    background: @{accent_soft}; color: @{accent}; font-weight: 600;
    border-color: transparent;
}
QTabBar#PanelTabs::tab { padding: 6px 18px; }

QToolTip {
    background: @{tooltip}; color: @{tooltip_text};
    border: 0; border-radius: 6px; padding: 6px 9px;
}

QProgressBar {
    background: @{surface_sunken}; border: 0; border-radius: 3px;
    height: 6px; text-align: center;
}
QProgressBar::chunk { background: @{accent}; border-radius: 3px; }
"""


def application_stylesheet(theme: str = "light") -> str:
    """按主题名生成整份样式表，返回可直接交给 setStyleSheet 的字符串。"""
    palette = set_active_theme(theme)
    sheet = _TEMPLATE
    # 先替换长令牌，避免短令牌抢先匹配到长令牌的前缀。
    for token in sorted(palette.__dataclass_fields__, key=len, reverse=True):
        if token == "name":
            continue
        sheet = sheet.replace("@{" + token + "}", getattr(palette, token))
    return sheet
