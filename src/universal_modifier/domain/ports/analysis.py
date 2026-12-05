"""定义游戏资源分析后端的端口。

分析后端只负责「看清楚里面有什么」：列出容器条目、读出其中的文本脚本。
它不负责修改任何文件——真正写入仍走已有的预览、备份和复核流程。
"""

from pathlib import Path
from typing import Protocol


class AnalysisBackend(Protocol):
    """约定一个资源分析后端的能力。"""

    key: str
    label: str
    purpose: str

    @property
    def available(self) -> bool:
        """判断这个后端当前是否可用，返回布尔值。"""
        ...

    def supports(self, path: Path) -> bool:
        """判断这个后端能否处理该文件，返回布尔值。"""
        ...

    def list_entries(self, path: Path, limit: int = 80) -> tuple[str, ...]:
        """列出容器内的条目路径，返回路径元组。"""
        ...

    def read_text_entry(
        self,
        path: Path,
        entry: str,
        max_bytes: int = 262_144,
    ) -> str:
        """读取容器内一个文本条目，返回文本内容。"""
        ...
