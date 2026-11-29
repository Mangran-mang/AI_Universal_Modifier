"""游戏或引擎适配器的能力声明与版本支持状态。"""

from dataclasses import dataclass
from enum import StrEnum

from universal_modifier.domain.models.memory_scan import MemoryValueType


class AdapterSupport(StrEnum):
    """描述适配器对当前游戏安装的支持程度。"""

    SUPPORTED = "supported"
    UNVERIFIED_VERSION = "unverified_version"
    UNSUPPORTED = "unsupported"


@dataclass(frozen=True, slots=True)
class AdapterFieldCapability:
    """声明一个适配器可定位的字段、数值类型和表路径。"""

    field_key: str
    label: str
    memory_type: MemoryValueType
    path: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()

    def matches(self, field_key: str, field_label: str) -> bool:
        """判断字段标识或显示名称是否被这个能力覆盖，返回布尔值。"""
        names = {
            field_key.strip().casefold(),
            field_label.strip().casefold(),
        }
        names.discard("")
        accepted = {self.field_key.casefold(), self.label.casefold()}
        accepted.update(alias.casefold() for alias in self.aliases)
        return bool(names & accepted)


@dataclass(frozen=True, slots=True)
class GameAdapterDescriptor:
    """描述适配器标识、目标程序、字段能力和已验证的游戏版本。"""

    adapter_id: str
    display_name: str
    executable_names: tuple[str, ...]
    fields: tuple[AdapterFieldCapability, ...] = ()
    verified_fingerprints: tuple[str, ...] = ()

    def matches_executable(self, executable_name: str) -> bool:
        """判断可执行文件名是否属于这个适配器，返回布尔值。"""
        target = executable_name.strip().casefold()
        return bool(target) and target in {
            name.casefold() for name in self.executable_names
        }
