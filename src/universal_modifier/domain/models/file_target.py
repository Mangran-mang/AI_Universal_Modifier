"""描述存档或配置文件中可编辑字段的位置和类型。"""

from dataclasses import dataclass
from enum import StrEnum

from universal_modifier.domain.models.modifier import ModifierValueType

ROOT_INSTALL = "install"
# 允许写入的存档根类别，必须与侦察阶段报告过的存档位置对应。
ROOT_KIND_NAMES: dict[str, str] = {
    "local_low": "local_low",
    "roaming": "roaming",
    "local": "local",
    "documents": "documents",
    "steam_userdata": "steam_userdata",
}
ROOT_LABELS: dict[str, str] = {
    ROOT_INSTALL: "游戏安装目录",
    "local_low": "AppData\\LocalLow",
    "roaming": "AppData\\Roaming",
    "local": "AppData\\Local",
    "documents": "我的文档",
    "steam_userdata": "Steam 用户数据",
}


class FileFormat(StrEnum):
    """列出当前支持编辑的文本配置格式。"""

    JSON = "json"
    INI = "ini"


@dataclass(frozen=True, slots=True)
class FileFieldBinding:
    """把一个游戏文件中的字段绑定到界面输入项。

    selector 的含义随格式变化：JSON 是键和数组下标路径，例如
    ``("player", "money")`` 或 ``("items", "0", "count")``；
    INI 是 ``(节名, 键名)``，节名为空字符串表示文件顶层。
    """

    format: FileFormat
    relative_path: str
    selector: tuple[str, ...]
    value_type: ModifierValueType
    root: str = ROOT_INSTALL
    encoding: str = "utf-8"

    def validate(self) -> None:
        """校验绑定本身是否完整，非法时抛出值错误。"""
        path = self.relative_path.strip()
        if not path:
            raise ValueError("文件路径不能为空")
        if path.startswith(("/", "\\")) or ".." in path.replace("\\", "/").split("/"):
            raise ValueError("文件路径必须是所在目录内的相对路径")
        if self.root != ROOT_INSTALL and self.root not in ROOT_KIND_NAMES:
            raise ValueError(f"不支持的存档位置类别：{self.root}")



        if not self.selector:
            raise ValueError("必须指定要修改的字段位置")
        if self.format is FileFormat.INI and len(self.selector) > 2:
            raise ValueError("INI 字段位置只支持“节名、键名”两级")
        if self.format is FileFormat.JSON and any(
            not item for item in self.selector
        ):
            raise ValueError("JSON 字段路径不能包含空键")
