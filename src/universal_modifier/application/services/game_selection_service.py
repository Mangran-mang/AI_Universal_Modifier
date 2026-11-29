"""把进程或文件夹选择转换为统一游戏工作区。"""

from pathlib import Path

from universal_modifier.domain.models.game_process import GameProcess
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.ports.game_selection import ProcessExplorer


class GameSelectionService:
    """向界面隐藏操作系统进程读取和工作区创建细节。"""

    def __init__(self, explorer: ProcessExplorer) -> None:
        """注入进程浏览器，初始化选择服务并返回空。"""
        self._explorer = explorer

    def list_processes(self) -> list[GameProcess]:
        """读取运行进程，并返回可按名称选择的进程列表。"""
        return self._explorer.list_processes()

    def select_process(self, process: GameProcess) -> GameWorkspace:
        """根据运行进程创建并返回游戏工作区，路径不可用时抛出异常。"""
        if process.executable_path is None:
            raise ValueError("无法读取该进程的文件位置，请改用游戏文件夹选择")
        executable_path = process.executable_path
        display_name = process.name.removesuffix(".exe") or executable_path.stem
        return GameWorkspace(
            name=display_name,
            executable_path=executable_path,
            directory=executable_path.parent,
            process_id=process.pid,
        )

    def select_directory(self, directory: str | Path) -> GameWorkspace:
        """根据游戏本体目录创建并返回工作区，目录无效时抛出异常。"""
        game_directory = Path(directory).resolve()
        if not game_directory.is_dir():
            raise ValueError("所选位置不是有效的游戏文件夹")
        return GameWorkspace(
            name=game_directory.name,
            executable_path=None,
            directory=game_directory,
        )
