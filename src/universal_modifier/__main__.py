"""桌面应用启动和首次模型设置入口。"""

import sys

from PySide6.QtGui import QFont, QIcon
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from universal_modifier.application.services.game_selection_service import GameSelectionService
from universal_modifier.application.services.session_archive_service import GameSessionArchiveService
from universal_modifier.infrastructure.config.api_key_store import ApiKeyStore, KeyringApiKeyStore
from universal_modifier.infrastructure.game.locator.main_executable import find_main_executable
from universal_modifier.infrastructure.config.paths import data_directory, resource_path
from universal_modifier.infrastructure.config.model_settings import (
    MODEL_PRESETS,
    ModelSettings,
    ModelSettingsStore,
)
from universal_modifier.infrastructure.persistence.audit.jsonl_write_audit import JsonlWriteAuditLog
from universal_modifier.infrastructure.persistence.sessions.session_repository import JsonSessionArchiveRepository
from universal_modifier.infrastructure.game.locator.process_explorer import PsutilProcessExplorer
from universal_modifier.bootstrap.agent_container import build_game_agent_session
from universal_modifier.bootstrap.experience_pack_container import build_experience_pack_service
from universal_modifier.bootstrap.tool_container import build_modifier_service
from universal_modifier.infrastructure.config.theme_store import load_theme
from universal_modifier.ui.desktop.dialogs.model_dialog import ModelSettingsDialog
from universal_modifier.ui.desktop.main_window import MainWindow
from universal_modifier.ui.desktop.theme import application_stylesheet


def create_application() -> QApplication:
    """创建并配置 Qt 应用，返回应用对象。"""
    app = QApplication(sys.argv)
    app.setApplicationName("AI 万能修改器")
    icon = resource_path("assets", "app.ico")
    if icon.is_file():
        # 同时作用于任务栏和窗口标题栏
        app.setWindowIcon(QIcon(str(icon)))
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    # 主题必须在任何界面控件创建之前生效，否则图标会取到错误的颜色。
    app.setStyleSheet(application_stylesheet(load_theme()))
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
    data_root = data_directory()
    store = ModelSettingsStore(data_root / "设置.json")
    api_key_store = KeyringApiKeyStore()
    settings = ensure_model_settings(store, api_key_store)
    if settings is None:
        return 0
    selection_service = GameSelectionService(
        PsutilProcessExplorer(),
        find_main_executable,
    )
    session_archive = GameSessionArchiveService(
        JsonSessionArchiveRepository(data_root)
    )
    write_audit = JsonlWriteAuditLog(data_root / "日志" / "写入审计.jsonl")
    window = MainWindow(
        store,
        selection_service,
        settings,
        api_key_store,
        build_experience_pack_service,
        build_game_agent_session,
        session_archive=session_archive,
        modifier_service_factory=build_modifier_service,
        write_manifest_reader=lambda: write_audit.read_recent(500, files_only=True),
        data_directory_text=str(data_root),
    )
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
