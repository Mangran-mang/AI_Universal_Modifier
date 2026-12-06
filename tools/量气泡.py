"""在真实预览组合里测量气泡几何尺寸，用于排查气泡被裁切的原因。"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from PySide6.QtWidgets import QApplication  # noqa: E402

from universal_modifier.domain.models.workspace import GameWorkspace  # noqa: E402
from universal_modifier.ui.desktop.pages.game_session_page import GameSessionPage  # noqa: E402
from universal_modifier.ui.desktop.theme import application_stylesheet  # noqa: E402


def main() -> int:
    """打印真实页面里每条消息行的尺寸，结束后返回退出码。"""
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(application_stylesheet("light"))
    payload = json.loads((ROOT / "data" / "会话记录.json").read_text(encoding="utf-8"))
    saved = payload["sessions"][0]
    workspace = GameWorkspace(
        name=saved["name"],
        executable_path=None,
        directory=Path(saved["directory"]),
        id=saved["workspace_id"],
    )
    messages = [
        (item["content"], item["role"] == "user") for item in saved["messages"]
    ]
    page = GameSessionPage(workspace, restored_messages=messages)
    page.resize(1100, 800)
    page.show()
    for _ in range(10):
        app.processEvents()
    panel = page.chat_panel
    print(f"聊天面板宽度 {panel.width()} 容器宽度 {panel.message_container.width()}")
    layout = panel.messages_layout
    for index in range(layout.count()):
        widget = layout.itemAt(index).widget()
        if widget is None:
            continue
        bubble = widget.findChild(object, "BubbleFrame") if False else None
        children = [
            child
            for child in widget.findChildren(object)
            if type(child).__name__ in ("BubbleFrame", "MessageText")
        ]
        print(f"--- 行 {index} {type(widget).__name__} geometry={widget.geometry()}")
        for child in children:
            text = child.toPlainText()[:24] if type(child).__name__ == "MessageText" else ""
            print(
                f"    {type(child).__name__} geometry={child.geometry()} "
                f"sizeHint={child.sizeHint()} hfw={child.heightForWidth(child.width())} {text}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
