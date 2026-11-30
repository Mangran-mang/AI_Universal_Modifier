"""存档或配置文件读写的抽象端口。"""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from universal_modifier.domain.models.modifier import ModifierScalar


@dataclass(frozen=True, slots=True)
class FileChangePreview:
    """保存一次文件修改的预览内容，不含任何实际写入。"""

    path: Path
    selector: tuple[str, ...]
    old_value: ModifierScalar
    new_value: ModifierScalar
    diff_text: str


@dataclass(frozen=True, slots=True)
class FileChangeResult:
    """保存一次文件修改的实际结果和备份位置。"""

    success: bool
    message: str
    backup_path: Path | None = None


class FileDocument(Protocol):
    """约定文本配置文档的读取、修改和渲染方式。"""

    def read(self, selector: tuple[str, ...]) -> ModifierScalar:
        """按字段路径读取当前值，字段不存在时抛出值错误。"""
        ...

    def write(self, selector: tuple[str, ...], value: ModifierScalar) -> None:
        """在内存副本中修改字段，不落盘。"""
        ...

    def render(self) -> str:
        """把修改后的文档渲染成完整文本，返回字符串。"""
        ...
