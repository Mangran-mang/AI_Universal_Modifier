"""生成主窗口和首次模型设置的离屏预览图。"""

import os
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from universal_modifier.application.services.game_selection_service import GameSelectionService
from universal_modifier.infrastructure.config.model_settings import MODEL_PRESETS, ModelSettings, ModelSettingsStore
from universal_modifier.domain.models.experience_pack import ExperiencePackSummary
from universal_modifier.domain.models.game_process import GameProcess
from universal_modifier.domain.models.modifier import ModifierDefinition, ModifierField, ModifierValueType
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.bootstrap.agent_container import build_game_agent_session
from universal_modifier.bootstrap.experience_pack_container import build_experience_pack_service
from universal_modifier.ui.desktop.dialogs.experience_pack_dialog import ExperiencePackDialog
from universal_modifier.ui.desktop.dialogs.model_dialog import ModelSettingsDialog
from universal_modifier.ui.desktop.dialogs.session_details_dialog import SessionDetailsDialog
from universal_modifier.ui.desktop.main_window import MainWindow
from universal_modifier.ui.desktop.theme import application_stylesheet


class PreviewProcessExplorer:
    """提供预览所需的固定游戏进程。"""

    def list_processes(self) -> list[GameProcess]:
        """返回一个用于界面预览的游戏进程。"""
        return [GameProcess(pid=1024, name="星露谷物语.exe", executable_path=Path("E:/Games/Stardew Valley/Stardew Valley.exe"))]


class PreviewApiKeyStore:
    """提供预览用内存密钥，不访问系统凭据。"""

    def load_all(self, preset_ids) -> dict[str, str]:
        """读取预览密钥，并返回模型标识到密钥的字典。"""
        keys = {"deepseek-flash": "sk-preview-only"}
        return {preset_id: keys[preset_id] for preset_id in preset_ids if preset_id in keys}

    def save_key(self, preset_id: str, api_key: str) -> None:
        """忽略预览密钥保存，完成后返回空。"""
        return None


class PreviewPackService:
    """提供经验包管理窗口的预览数据。"""

    def local_lessons(self):
        return []

    def list_packs(self) -> list[ExperiencePackSummary]:
        """返回两条不同状态的演示经验包。"""
        return [
            ExperiencePackSummary(
                pack_id="preview-pack-1",
                name="暗黑地牢 2 · 局内金币经验",
                author="本机",
                game_name="暗黑地牢 2",
                lesson_count=4,
                enabled=True,
                file_name="本机_20261102_153000_a1b2c3d4.json",
            ),
            ExperiencePackSummary(
                pack_id="preview-pack-2",
                name="暗黑地牢 2 · 希望碎片定位",
                author="社区玩家",
                game_name="暗黑地牢 2",
                lesson_count=2,
                enabled=False,
                file_name="社区玩家_20261028_201500_9f8e7d6c.json",
            ),
        ]

    def set_enabled(self, pack_id: str, enabled: bool) -> None:
        """忽略预览状态修改，完成后返回空。"""
        return None

    def import_pack(self, source_path: str) -> Path:
        """返回预览导入路径。"""
        return Path(source_path)

    def pack_directory(self) -> Path:
        """返回预览经验包目录。"""
        return Path("data/经验包/暗黑地牢 2__a1b2c3d4")


def load_preview_font() -> None:
    """为无系统字体的离屏环境加载雅黑，加载完成后返回空。"""
    font_path = Path("C:/Windows/Fonts/msyh.ttc")
    if font_path.exists():
        QFontDatabase.addApplicationFont(str(font_path))


def main() -> int:
    """渲染界面、模型和会话设置等预览图，返回退出码。"""
    app = QApplication.instance() or QApplication([])
    load_preview_font()
    app.setStyle("Fusion")
    app.setStyleSheet(application_stylesheet())
    root = Path(__file__).resolve().parents[2]
    output = root / "data"
    output.mkdir(parents=True, exist_ok=True)
    settings = ModelSettings.from_preset(MODEL_PRESETS[0])

    with tempfile.TemporaryDirectory() as directory:
        store = ModelSettingsStore(Path(directory) / "设置.json")
        service = GameSelectionService(PreviewProcessExplorer())
        window = MainWindow(
            store,
            service,
            settings,
            PreviewApiKeyStore(),
            build_experience_pack_service,
            build_game_agent_session,
        )
        first_workspace = GameWorkspace(
            name="暗黑地牢 2 · 主存档",
            executable_path=Path("E:/Games/Darkest Dungeon II/Darkest Dungeon II.exe"),
            directory=Path("E:/Games/Darkest Dungeon II"),
            process_id=2048,
        )
        window.activate_workspace(first_workspace)
        target = "我想修改局内金币"
        window.chat_panel.add_message(target, is_user=True)
        window.modifier_panel.show_pending(target)

        second_workspace = GameWorkspace(
            name="星露谷物语 · 农场档",
            executable_path=None,
            directory=Path("E:/Games/Stardew Valley"),
        )
        window.activate_workspace(second_workspace)
        second_target = "我想修改金币"
        window.chat_panel.add_message(second_target, is_user=True)
        window.modifier_panel.show_pending(second_target)
        window.activate_workspace(first_workspace)
        window.resize(1420, 860)
        window.show()
        app.processEvents()
        window.grab().save(str(output / "界面预览.png"))

        definition = ModifierDefinition(
            workspace_id="预览工作区",
            name="暗黑地牢 2 · 常用修改",
            fields=(
                ModifierField(key="gold", label="局内金币", value_type=ModifierValueType.INTEGER, minimum=0),
                ModifierField(key="hope", label="希望碎片", value_type=ModifierValueType.INTEGER, minimum=0),
                ModifierField(key="speed", label="移动速度", value_type=ModifierValueType.FLOAT, minimum=0),
            ),
        )
        window.modifier_panel.show_definition(definition)
        app.processEvents()
        window.grab().save(str(output / "修改器输入预览.png"))

        # 用临时游戏标识预览专用面板，避免依赖机器上的 Steam 安装。
        game = Path(directory) / "Meme Mayhem"
        app_data = game / "Meme Mayhem_Data"
        app_data.mkdir(parents=True)
        (game / "Meme Mayhem.exe").touch()
        (app_data / "app.info").write_text("Cr3 Studio\nMeme Mayhem\n", encoding="utf-8")
        campaign = GameWorkspace("超级键盘侠", None, game)
        window.activate_workspace(campaign)
        window.chat_panel.add_message("我想把普通对局的开局金币设成 10,000。", is_user=True)
        window.chat_panel.add_message(
            "右侧「普通对局 · 开局金币」可以设置这个数值。保存并退出游戏，"
            "填写 10,000，点「应用到普通对局」，再启动游戏开一局。角色自带的金币会另外计入。",
            is_user=False,
        )
        window.chat_panel.add_message("这个版本在商店里验证过吗？", is_user=True)
        window.chat_panel.add_message(
            "Steam 0.24.47 的实测记录里，第 5 战前有 10,100 金币。"
            "商店购买「能量回复」花了 45，余额变为 10,055，能量回复从 10 提升到 50。",
            is_user=False,
        )
        window.resize(1240, 760)
        window.chat_panel.input.setFocus()
        QTest.qWait(150)
        window.grab().save(str(output / "工作台预览.png"))
        window.resize(760, 580)
        window.panel_tabs.setCurrentIndex(1)
        QTest.qWait(100)
        window.grab().save(str(output / "小窗口预览.png"))
        lessons = ExperiencePackDialog(
            build_experience_pack_service(campaign, Path(directory) / "preview-data"), campaign.name,
        )
        lessons.show()
        if lessons._load_worker is not None:
            lessons._load_worker.wait(3000)
        app.processEvents()
        lessons.grab().save(str(output / "实测经验预览.png"))
        lessons.close()
        window.close()

    dialog = ModelSettingsDialog(
        current=settings,
        first_launch=True,
        api_keys={"deepseek-flash": "sk-preview-only"},
    )
    dialog.show()
    app.processEvents()
    dialog.grab().save(str(output / "模型设置预览.png"))
    custom_index = next(
        index
        for index in range(dialog.model_combo.count())
        if dialog.model_combo.itemText(index) == "自定义模型"
    )
    dialog.model_combo.setCurrentIndex(custom_index)
    dialog.model_id_input.setText("my-custom-model")
    dialog.base_url_input.setText("https://api.example.com/v1")
    dialog.api_key_input.setText("sk-custom-preview")
    app.processEvents()
    dialog.grab().save(str(output / "自定义模型预览.png"))
    dialog.close()

    session_dialog = SessionDetailsDialog(
        default_name="Darkest Dungeon II.exe",
    )
    session_dialog.show()
    app.processEvents()
    session_dialog.grab().save(str(output / "会话设置预览.png"))
    session_dialog.close()

    pack_dialog = ExperiencePackDialog(
        PreviewPackService(),
        "暗黑地牢 2 · 主存档",
    )
    pack_dialog.show()
    pack_dialog.tabs.setCurrentIndex(1)
    if pack_dialog._load_worker is not None:
        pack_dialog._load_worker.wait(3000)
    app.processEvents()
    app.processEvents()
    pack_dialog.grab().save(str(output / "经验包管理预览.png"))
    pack_dialog.close()
    print(output / "界面预览.png")
    print(output / "模型设置预览.png")
    print(output / "修改器输入预览.png")
    print(output / "会话设置预览.png")
    print(output / "自定义模型预览.png")
    print(output / "经验包管理预览.png")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
