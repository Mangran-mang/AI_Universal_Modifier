"""项目根目录和本机数据目录的统一计算。

打包成可执行文件后，``__file__`` 会指向临时解包目录，
数据写在那里会在退出时丢失，因此打包运行时一律以可执行文件所在目录为准。
"""

import os
import sys
from pathlib import Path

DATA_DIRECTORY_NAME = "data"
LEGACY_DATA_DIRECTORY_NAME = "本地数据"
FALLBACK_DIRECTORY_NAME = "AI万能修改器"


def is_frozen() -> bool:
    """判断当前是否运行在打包后的可执行文件里，返回布尔值。"""
    return bool(getattr(sys, "frozen", False))


def program_directory() -> Path:
    """返回程序所在目录，打包后即可执行文件所在目录。"""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[4]


def project_root() -> Path:
    """定位项目根目录，返回绝对路径。"""
    return program_directory()


def resource_path(*parts: str) -> Path:
    """返回随程序分发的资源路径。

    打包运行时资源被放在解包目录（onedir 下即 ``_internal``），
    源码运行时就在项目根目录，因此按是否打包分别解析。
    """
    if is_frozen():
        base = Path(getattr(sys, "_MEIPASS", program_directory()))
    else:
        base = project_root()
    return base.joinpath(*parts)


def fallback_data_directory() -> Path:
    """返回程序目录不可写时的备用数据目录，通常是用户本地应用数据。"""
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("TEMP") or "."
    return Path(base) / FALLBACK_DIRECTORY_NAME / DATA_DIRECTORY_NAME


def _is_writable(directory: Path) -> bool:
    """尝试在目录里创建并删除探针文件，返回是否可写。"""
    try:
        directory.mkdir(parents=True, exist_ok=True)
        probe = directory / ".write-probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError:
        return False
    return True


def data_directory() -> Path:
    """返回本机数据目录，旧版中文目录存在时原地改名后复用。

    打包运行且程序目录不可写时（例如放在 Program Files），
    改用用户本地应用数据目录，避免启动即失败。
    """
    root = project_root()
    current = root / DATA_DIRECTORY_NAME
    legacy = root / LEGACY_DATA_DIRECTORY_NAME
    if not current.exists() and legacy.is_dir():
        try:
            legacy.rename(current)
        except OSError:
            return legacy
    if is_frozen() and not _is_writable(current):
        return fallback_data_directory()
    return current
