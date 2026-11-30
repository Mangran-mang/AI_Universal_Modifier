"""识别游戏目录里的主程序，避免把崩溃处理器当成游戏本体。

Unity 会在游戏旁边放一个 UnityCrashHandler64.exe，它比游戏本体更大、
也会常驻运行，如果按体积或遍历顺序挑选就会选错，导致后续内存扫描
全部读在一个空进程上。
"""

from pathlib import Path

HELPER_MARKERS = (
    "unitycrashhandler",
    "crashreportclient",
    "crashmailer",
    "crashpad_handler",
    "crashhandler",
    "unins",
    "dxsetup",
    "vcredist",
    "unityshadercompiler",
    "reporthelper",
)


def is_helper_executable(name: str) -> bool:
    """判断可执行文件是否属于运行辅助或崩溃上报程序，返回布尔值。"""
    lowered = name.casefold()
    return any(marker in lowered for marker in HELPER_MARKERS)


def find_main_executable(directory: Path) -> Path | None:
    """在目录里挑出最可能的主程序，找不到时返回空值。

    优先依据 Unity 的 ``<名称>_Data`` 约定，其次匹配目录名，最后取体积最大的
    非辅助程序；崩溃处理器等辅助程序永远不参与。
    """
    try:
        entries = list(directory.iterdir())
    except OSError:
        return None

    candidates = [
        entry
        for entry in entries
        if entry.is_file()
        and entry.suffix.casefold() == ".exe"
        and not is_helper_executable(entry.name)
    ]
    if not candidates:
        return None

    for executable in candidates:
        if (directory / f"{executable.stem}_Data").is_dir():
            return executable

    normalized_directory = _normalize(directory.name)
    for executable in candidates:
        if _normalize(executable.stem) == normalized_directory:
            return executable

    return max(candidates, key=_safe_size)


def _normalize(text: str) -> str:
    """去掉非字母数字字符并转小写，返回可比较的文本。"""
    return "".join(character for character in text.casefold() if character.isalnum())


def _safe_size(path: Path) -> int:
    """读取文件大小，失败时返回 0。"""
    try:
        return path.stat().st_size
    except OSError:
        return 0
