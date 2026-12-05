"""描述一个可安装到游戏模组目录的本地模组。"""

from dataclasses import dataclass
from pathlib import PurePosixPath


@dataclass(frozen=True, slots=True)
class GameModPackage:
    """一个由本工具生成的模组包。

    只描述内容，不关心往哪装；安装、更新和卸载由安装器负责。
    """

    folder: str
    display_name: str
    description: str
    owner: str
    files: tuple[tuple[str, str], ...]
    """(相对路径, 文本内容) 的列表，路径一律用正斜杠。"""

    def validate(self) -> None:
        """校验模组包本身是否安全可用，非法时抛出值错误。"""
        if not self.folder.strip():
            raise ValueError("模组目录名不能为空")
        if not self.owner.strip():
            raise ValueError("模组所有者标识不能为空")
        if not self.display_name.strip():
            raise ValueError("模组名称不能为空")
        if not self.files:
            raise ValueError("模组包不能是空的")
        self._check_segment(self.folder, "模组目录名")
        for relative, _content in self.files:
            path = PurePosixPath(relative.replace("\\", "/"))
            if path.is_absolute():
                raise ValueError(f"模组文件路径必须是相对路径：{relative}")
            if ".." in path.parts:
                raise ValueError(f"模组文件路径不能跳出模组目录：{relative}")

    @staticmethod
    def _check_segment(value: str, label: str) -> None:
        """确认名字是单层目录名，不是路径。"""
        if "/" in value or "\\" in value or value in {".", ".."}:
            raise ValueError(f"{label}必须是单层名字，不能包含路径分隔符")


@dataclass(frozen=True, slots=True)
class GameModResult:
    """保存一次模组安装或卸载的结果。"""

    success: bool
    message: str
    path: str = ""
