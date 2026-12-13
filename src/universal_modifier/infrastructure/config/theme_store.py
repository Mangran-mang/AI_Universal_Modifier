"""界面外观偏好的本地读写。"""

import json

from universal_modifier.infrastructure.config.paths import data_directory

THEME_FILE_NAME = "外观.json"
VALID_THEMES = ("light", "dark")
DEFAULT_ORBIT_LIMIT = 7
MAX_ORBIT_LIMIT = 12


def _theme_path():
    """返回外观偏好文件的路径。"""
    return data_directory() / THEME_FILE_NAME


def _preferences() -> dict:
    try:
        payload = json.loads(_theme_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _save(**changes) -> bool:
    try:
        path = _theme_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({**_preferences(), **changes}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except OSError:
        return False
    return True


def load_theme() -> str:
    """读取上次保存的主题名，未保存或内容无效时返回浅色主题名。"""
    theme = _preferences().get("theme")
    return theme if theme in VALID_THEMES else "light"


def save_theme(theme: str) -> bool:
    return theme in VALID_THEMES and _save(theme=theme)


def _valid_limit(value) -> bool:
    return type(value) is int and 1 <= value <= MAX_ORBIT_LIMIT


def load_orbit_limit() -> int:
    value = _preferences().get("orbit_limit")
    return value if _valid_limit(value) else DEFAULT_ORBIT_LIMIT


def save_orbit_limit(limit: int) -> bool:
    return _valid_limit(limit) and _save(orbit_limit=limit)
