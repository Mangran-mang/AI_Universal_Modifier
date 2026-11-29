"""运行进程浏览器的抽象端口。"""

from typing import Protocol

from 万能修改器.领域.模型.game_process import GameProcess


class ProcessExplorer(Protocol):
    """约定操作系统进程列表的统一读取方式。"""

    def list_processes(self) -> list[GameProcess]:
        """读取当前可访问的进程，并返回游戏进程候选列表。"""
        ...
