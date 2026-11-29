"""桌面应用启动和首次模型设置入口。"""

import sys
from pathlib import Path

from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from 万能修改器.应用.服务.game_selection_service import GameSelectionService
from 万能修改器.应用.服务.session_archive_service import GameSessionArchiveService
from 万能修改器.基础设施.配置.api_key_store import ApiKeyStore, KeyringApiKeyStore
from 万能修改器.基础设施.配置.model_settings import (
    MODEL_PRESETS,
    ModelSettings,
    ModelSettingsStore,
)
from 万能修改器.基础设施.持久化.文本会话库.session_repository import JsonSessionArchiveRepository
from 万能修改器.基础设施.游戏.定位.process_explorer import PsutilProcessExplorer
from 万能修改器.启动.agent_container import build_game_agent_session
from 万能修改器.启动.experience_pack_container import build_experience_pack_service
from 万能修改器.启动.tool_container import build_modifier_service
from 万能修改器.界面.桌面.对话框.model_dialog import ModelSettingsDialog
from 万能修改器.界面.桌面.main_window import MainWindow
from 万能修改器.界面.桌面.theme import application_stylesheet


def project_root() -> Path:
    """定位当前项目根目录，并返回绝对路径。"""
    return Path(__file__).resolve().parents[2]


def create_application() -> QApplication:
    """创建并配置 Qt 应用，返回应用对象。"""
    app = QApplication(sys.argv)
    app.setApplicationName("AI 万能修改器")
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    app.setStyleSheet(application_stylesheet())
    return app


def load_api_keys(api_key_store: ApiKeyStore) -> dict[str, str]:
    """读取全部预设模型已保存的密钥，并返回模型标识到密钥的字典。"""
    return api_key_store.load_all(preset.preset_id for preset in MODEL_PRESETS)


def save_dialog_api_key(dialog: ModelSettingsDialog, api_key_store: ApiKeyStore) -> None:
    """保存用户填写的密钥，跳过或保存失败时给出对应处理。"""
    api_key = dialog.selected_api_key()
    if dialog.api_key_was_skipped() or not api_key:
        return
    try:
        api_key_store.save_key(dialog.selected_settings().preset_id, api_key)
    except RuntimeError as error:
        QMessageBox.warning(None, "API Key 保存失败", str(error))


def ensure_model_settings(
    store: ModelSettingsStore,
    api_key_store: ApiKeyStore,
) -> ModelSettings | None:
    """读取或询问模型设置，用户取消首次设置时返回空值。"""
    settings = store.load()
    if settings is not None:
        return settings
    dialog = ModelSettingsDialog(
        first_launch=True,
        api_keys=load_api_keys(api_key_store),
    )
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    settings = dialog.selected_settings()
    store.save(settings)
    save_dialog_api_key(dialog, api_key_store)
    return settings


def main() -> int:
    """启动桌面主窗口并进入事件循环，返回进程退出码。"""
    app = create_application()
    store = ModelSettingsStore(project_root() / "本地数据" / "设置.json")
    api_key_store = KeyringApiKeyStore()
    settings = ensure_model_settings(store, api_key_store)
    if settings is None:
        return 0
    selection_service = GameSelectionService(PsutilProcessExplorer())
    session_archive = GameSessionArchiveService(
        JsonSessionArchiveRepository(project_root() / "本地数据")
    )
    window = MainWindow(
        store,
        selection_service,
        settings,
        api_key_store,
        build_experience_pack_service,
        build_game_agent_session,
        session_archive=session_archive,
        modifier_service_factory=build_modifier_service,
    )
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
