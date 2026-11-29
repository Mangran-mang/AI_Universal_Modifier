"""运行中游戏进程的选择模型。"""

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class GameProcess:
    """保存进程号、显示名称和可选的可执行文件路径。"""

    pid: int
    name: str
    executable_path: Path | None
