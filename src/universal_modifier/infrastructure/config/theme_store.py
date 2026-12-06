"""界面外观偏好（当前只含深浅色主题）的本地读写。"""

import json

from universal_modifier.infrastructure.config.paths import data_directory

THEME_FILE_NAME = "外观.json"
VALID_THEMES = ("light", "dark")


def _theme_path():
    """返回外观偏好文件的路径。"""
    return data_directory() / THEME_FILE_NAME


def load_theme() -> str:
    """读取上次保存的主题名，未保存或内容无效时返回浅色主题名。"""
    try:
        payload = json.loads(_theme_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "light"
    theme = payload.get("theme") if isinstance(payload, dict) else None
    return theme if theme in VALID_THEMES else "light"


def save_theme(theme: str) -> bool:
    """保存主题名，写入成功返回真，失败时返回假。"""
    if theme not in VALID_THEMES:
        return False
    try:
        path = _theme_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"theme": theme}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError:
        return False
    return True
