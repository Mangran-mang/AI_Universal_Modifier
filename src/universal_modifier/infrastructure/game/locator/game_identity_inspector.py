"""通过游戏主程序和目录特征生成可移植游戏身份。"""

import hashlib
from pathlib import Path

from universal_modifier.domain.models.game_identity import GameIdentity
from universal_modifier.domain.models.workspace import GameWorkspace

IGNORED_EXECUTABLE_PARTS = (
    "unins",
    "uninstall",
    "crash",
    "unitycrashhandler",
    "dxsetup",
    "vcredist",
    "launcher",
    "setup",
)


def detect_engine_from_directory(executable: Path, game_directory: Path) -> str:
    """根据可执行文件和目录特征判断引擎，返回引擎名称。"""
    if (game_directory / "love.dll").is_file() or (game_directory / "lua51.dll").is_file():
        return "LÖVE/Lua"
    data_directory = executable.with_name(f"{executable.stem}_Data")
    if data_directory.is_dir() or (game_directory / "UnityPlayer.dll").is_file():
        return "Unity"
    if (game_directory / "Engine").is_dir() or any(game_directory.glob("*.pak")):
        return "Unreal"
    if any(game_directory.glob("*.pck")):
        return "Godot"
    return "未知"


class GameIdentityInspector:
    """定位游戏 EXE，识别引擎并按文件状态缓存哈希。"""

    def __init__(self) -> None:
        """创建按路径、大小和修改时间区分的指纹缓存。"""
        self._cache: dict[tuple[str, int, int], GameIdentity] = {}

    def inspect(self, workspace: GameWorkspace) -> GameIdentity:
        """读取游戏主程序，返回不含本机路径的可移植身份。"""
        executable = self.find_executable(workspace)
        return self.inspect_executable(executable, workspace.directory)

    def inspect_executable(self, executable: Path, game_directory: Path) -> GameIdentity:
        """计算指定主程序指纹并复用有效缓存，返回游戏身份。"""
        executable = executable.resolve()
        stat = executable.stat()
        cache_key = (str(executable).casefold(), stat.st_size, stat.st_mtime_ns)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached
        identity = GameIdentity(
            name=executable.stem,
            executable_name=executable.name,
            executable_size=stat.st_size,
            executable_sha256=self.file_sha256(executable),
            engine=self.detect_engine(executable, game_directory),
        )
        self._cache = {
            key: value for key, value in self._cache.items() if key[0] != cache_key[0]
        }
        self._cache[cache_key] = identity
        return identity

    def find_executable(self, workspace: GameWorkspace) -> Path:
        """查找游戏主程序，返回最可能的可执行文件路径。"""
        if workspace.executable_path is not None and workspace.executable_path.is_file():
            return workspace.executable_path.resolve()
        directory = workspace.directory.resolve()
        if not directory.is_dir():
            raise ValueError("游戏目录不存在，无法生成经验包")

        candidates: list[Path] = []
        for path in directory.rglob("*.exe"):
            if not path.is_file():
                continue
            lowered = path.name.casefold()
            if any(part in lowered for part in IGNORED_EXECUTABLE_PARTS):
                continue
            candidates.append(path)
        if not candidates:
            raise ValueError("找不到游戏主程序，请用“选择运行中的游戏进程”重新添加游戏")
        return max(candidates, key=self._file_size).resolve()

    def detect_engine(self, executable: Path, game_directory: Path) -> str:
        """根据目录特征识别游戏引擎，返回引擎名称。"""
        return detect_engine_from_directory(executable, game_directory)

    def file_sha256(self, path: Path, chunk_size: int = 4 * 1024 * 1024) -> str:
        """分块计算文件 SHA-256，返回十六进制摘要。"""
        digest = hashlib.sha256()
        try:
            with path.open("rb") as file:
                while chunk := file.read(chunk_size):
                    digest.update(chunk)
        except OSError as error:
            raise RuntimeError(f"无法读取游戏主程序：{error}") from error
        return digest.hexdigest()

    def _file_size(self, path: Path) -> int:
        """安全读取文件大小，失败时返回零。"""
        try:
            return path.stat().st_size
        except OSError:
            return 0
