"""使用 psutil 读取 Windows 当前运行进程。"""

from pathlib import Path

import psutil

from universal_modifier.domain.models.game_process import GameProcess


def process_sort_key(item: GameProcess) -> tuple[str, int]:
    """提取进程名称和进程号，返回用于稳定排序的元组。"""
    return item.name.lower(), item.pid


class PsutilProcessExplorer:
    """把操作系统进程转换为界面可选择的领域对象。"""

    def list_processes(self) -> list[GameProcess]:
        """读取有名称的进程，按名称排序并返回候选列表。"""
        processes: list[GameProcess] = []
        for process in psutil.process_iter(attrs=["pid", "name", "exe"]):
            try:
                name = process.info["name"]
                if not name:
                    continue
                executable = process.info["exe"]
                processes.append(
                    GameProcess(
                        pid=int(process.info["pid"]),
                        name=str(name),
                        executable_path=Path(executable) if executable else None,
                    )
                )
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
        return sorted(processes, key=process_sort_key)
