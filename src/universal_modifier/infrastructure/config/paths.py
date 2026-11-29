"""项目根目录和本机数据目录的统一计算。"""

from pathlib import Path

DATA_DIRECTORY_NAME = "data"
LEGACY_DATA_DIRECTORY_NAME = "本地数据"


def project_root() -> Path:
    """定位项目根目录，返回绝对路径。"""
    return Path(__file__).resolve().parents[4]


def data_directory() -> Path:
    """返回本机数据目录，旧版中文目录存在时原地改名后复用。"""
    root = project_root()
    current = root / DATA_DIRECTORY_NAME
    legacy = root / LEGACY_DATA_DIRECTORY_NAME
    if not current.exists() and legacy.is_dir():
        try:
            legacy.rename(current)
        except OSError:
            return legacy
    return current
