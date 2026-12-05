"""定义资源容器编解码器的端口。

编解码器只负责「读出某个条目的文本」和「把改好的文本写回一份新的容器副本」，
不做备份、不做校验、不碰原文件——那些由上层统一处理。
"""

from pathlib import Path
from typing import Protocol


class ContainerCodec(Protocol):
    """约定一种资源容器的读写能力。"""

    key: str
    label: str

    def supports(self, path: Path) -> bool:
        """判断能否处理该容器，返回布尔值。"""
        ...

    def read_text(self, path: Path, entry: str) -> str:
        """读出容器内一个条目的文本，返回内容。"""
        ...

    def write_text(
        self,
        source: Path,
        entry: str,
        contents: str,
        target: Path,
    ) -> None:
        """把改好文本的容器写到 target，原文件保持不变。

        实现方必须自己完成写后读回复核，并且在返回前释放对 target 的句柄
        （Windows 上残留句柄会让随后的原子替换失败）。
        """
        ...
