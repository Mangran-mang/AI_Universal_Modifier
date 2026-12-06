"""离屏渲染真实界面并截图，用于在不动真实数据的前提下检查视觉效果。

用法：
    .venv/Scripts/python.exe tools/界面预览.py [输出目录]

脚本只读取 data 下的会话与修改器存档，不会写入任何文件，也不会启动游戏进程。
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from universal_modifier.domain.models.modifier import (  # noqa: E402
    ModifierBinding,
    ModifierDefinition,
    ModifierField,
    ModifierValueType,
    PersistenceStatus,
)
from universal_modifier.domain.models.workspace import GameWorkspace  # noqa: E402
from universal_modifier.ui.desktop.pages.game_session_page import GameSessionPage  # noqa: E402
from universal_modifier.ui.desktop.panels.workspace_panel import WorkspacePanel  # noqa: E402
from universal_modifier.ui.desktop.symbols import symbol  # noqa: E402
from universal_modifier.ui.desktop.theme import application_stylesheet  # noqa: E402


def load_sessions() -> list[tuple[GameWorkspace, list[tuple[str, bool]]]]:
    """读取本地会话存档，返回工作区和可见消息列表。"""
    path = ROOT / "data" / "会话记录.json"
    if not path.is_file():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    result = []
    for saved in payload.get("sessions", []):
        workspace = GameWorkspace(
            name=saved.get("name", "未命名游戏"),
            executable_path=None,
            directory=Path(saved.get("directory", str(ROOT))),
            process_id=None,
            id=saved.get("workspace_id", ""),
        )
        messages = [
            (item.get("content", ""), item.get("role") == "user")
            for item in saved.get("messages", [])
        ]
        result.append((workspace, messages))
    return result


def demo_modifier(workspace_id: str) -> ModifierDefinition:
    """构造一个贴近真实存档的修改器定义，返回定义对象。"""
    return ModifierDefinition(
        workspace_id=workspace_id,
        name="小丑牌金币修改器",
        fields=(
            ModifierField(
                key="money",
                label="金币",
                value_type=ModifierValueType.FLOAT,
                description="修改当前局内金币数量",
            ),
        ),
        bindings=(ModifierBinding(field_key="money", addresses=(191017200,), memory_type="double"),),
        process_id=19048,
        persistence_status=PersistenceStatus.STABLE,
        verified_processes=("a", "b"),
    )


def build_window(sessions, with_modifier: bool) -> QWidget:
    """按主窗口的真实结构拼出预览窗口，返回窗口对象。"""
    window = QFrame()
    window.setObjectName("PreviewRoot")
    root = QVBoxLayout(window)
    root.setContentsMargins(0, 0, 0, 0)
    root.setSpacing(0)

    header = QFrame()
    header.setObjectName("Header")
    header.setFixedHeight(60)
    header_layout = QHBoxLayout(header)
    header_layout.setContentsMargins(20, 8, 20, 8)
    header_layout.setSpacing(10)
    mark = QLabel()
    mark.setPixmap(symbol("app", 32))
    header_layout.addWidget(mark)
    brand = QLabel("AI 万能修改器")
    brand.setObjectName("Brand")
    header_layout.addWidget(brand)
    header_layout.addStretch(1)
    tabs = QTabBar()
    tabs.setObjectName("PanelTabs")
    tabs.setDrawBase(False)
    tabs.setExpanding(False)
    tabs.addTab("对话")
    tabs.addTab("修改器")
    header_layout.addWidget(tabs, 0, Qt.AlignmentFlag.AlignVCenter)
    chip = QLabel("DeepSeek V4 Pro")
    chip.setObjectName("ModelChip")
    header_layout.addWidget(chip, 0, Qt.AlignmentFlag.AlignVCenter)
    header_layout.addSpacing(6)
    for text, icon in (("经验库", "library"), ("模型设置", "sliders")):
        button = QPushButton(text)
        button.setObjectName("SettingsButton")
        button.setIcon(symbol(icon, 16))
        header_layout.addWidget(button)
    root.addWidget(header)

    content = QWidget()
    content_layout = QVBoxLayout(content)
    content_layout.setContentsMargins(0, 0, 0, 0)
    content_layout.setSpacing(0)
    splitter = QSplitter(Qt.Orientation.Horizontal)
    splitter.setHandleWidth(1)
    splitter.setChildrenCollapsible(False)
    sidebar = WorkspacePanel()
    stack = QStackedWidget()
    for workspace, messages in sessions:
        page = GameSessionPage(workspace, restored_messages=messages or None)
        if with_modifier:
            page.modifier_panel.show_definition(demo_modifier(workspace.id))
        stack.addWidget(page)
        sidebar.add_workspace(workspace)
    if sessions:
        sidebar.select_workspace(sessions[0][0].id)
    splitter.addWidget(sidebar)
    splitter.addWidget(stack)
    splitter.setSizes([218, 1200])
    splitter.setStretchFactor(0, 0)
    splitter.setStretchFactor(1, 1)
    content_layout.addWidget(splitter, 1)
    status = QLabel("当前游戏：超级键盘侠 · 独立会话")
    status.setObjectName("Status")
    content_layout.addWidget(status)
    root.addWidget(content, 1)
    return window


def main() -> int:
    """渲染各个界面状态并保存截图，返回退出码。"""
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build" / "界面预览"
    output.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])
    sessions = load_sessions()
    if not sessions:
        sessions = [
            (
                GameWorkspace(
                    name="小丑牌",
                    executable_path=None,
                    directory=ROOT,
                    id="demo",
                ),
                [],
            )
        ]

    shots = {
        "01-主界面-有修改器": (sessions, True, "light"),
        "02-主界面-空修改器": (sessions[:1], False, "light"),
        "03-主界面-深色": (sessions, True, "dark"),
    }
    for name, (items, with_modifier, theme) in shots.items():
        app.setStyleSheet(application_stylesheet(theme))
        window = build_window(items, with_modifier)
        window.resize(1420, 860)
        window.show()
        for page in window.findChildren(GameSessionPage):
            page.chat_panel.refresh_icons()
            page.modifier_panel.refresh_icons()
        # 气泡高度依赖多轮布局试算，等布局完全稳定后再截图，
        # 否则会截到控件尚未完成排版的中间状态。
        for _ in range(30):
            app.processEvents()
        window.grab().save(str(output / f"{name}.png"))
        window.hide()
        print(f"已保存 {output / (name + '.png')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
