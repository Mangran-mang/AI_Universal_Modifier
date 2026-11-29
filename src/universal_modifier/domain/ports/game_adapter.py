"""游戏或引擎适配器的统一接口。"""

from typing import Protocol

from universal_modifier.domain.models.game_adapter import (
    AdapterSupport,
    GameAdapterDescriptor,
)


class GameAdapter(Protocol):
    """约定适配器对外声明的能力和重新定位方式。"""

    @property
    def descriptor(self) -> GameAdapterDescriptor:
        """返回适配器的能力与版本声明。"""
        ...

    def support(
        self,
        executable_name: str,
        executable_sha256: str = "",
    ) -> AdapterSupport:
        """判断当前游戏安装是否受支持，返回支持程度。"""
        ...

    def locate(self, process_id: int, path: tuple[str, ...]) -> int:
        """按表路径重新定位字段地址，失败时抛出异常。"""
        ...
