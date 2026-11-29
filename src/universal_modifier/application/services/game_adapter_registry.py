"""按可执行文件名和游戏版本查找可用的游戏适配器。"""

from collections.abc import Sequence
from dataclasses import dataclass

from universal_modifier.domain.models.game_adapter import (
    AdapterSupport,
    GameAdapterDescriptor,
)
from universal_modifier.domain.ports.game_adapter import GameAdapter


@dataclass(frozen=True, slots=True)
class AdapterMatch:
    """保存一次适配器匹配结果和给用户看的原因说明。"""

    adapter: GameAdapter
    support: AdapterSupport
    reason: str = ""

    @property
    def usable(self) -> bool:
        """判断这个匹配是否允许继续尝试定位，返回布尔值。"""
        return self.support is not AdapterSupport.UNSUPPORTED


class GameAdapterRegistry:
    """登记全部游戏适配器，并按版本给出明确的匹配结论。"""

    def __init__(self, adapters: Sequence[GameAdapter] = ()) -> None:
        """保存初始适配器列表，初始化后返回空。"""
        self._adapters: list[GameAdapter] = list(adapters)

    def register(self, adapter: GameAdapter) -> None:
        """追加一个适配器，同标识的旧适配器会被替换。"""
        adapter_id = adapter.descriptor.adapter_id
        self._adapters = [
            item
            for item in self._adapters
            if item.descriptor.adapter_id != adapter_id
        ]
        self._adapters.append(adapter)

    def find(
        self,
        executable_name: str,
        executable_sha256: str = "",
    ) -> AdapterMatch | None:
        """查找匹配当前程序的适配器，没有对应适配器时返回空值。"""
        target = executable_name.strip()
        if not target:
            return None
        for adapter in self._adapters:
            descriptor = adapter.descriptor
            if not descriptor.matches_executable(target):
                continue
            support = adapter.support(target, executable_sha256)
            return AdapterMatch(
                adapter=adapter,
                support=support,
                reason=_support_reason(descriptor, support),
            )
        return None

    def find_by_id(self, adapter_id: str) -> GameAdapter | None:
        """按标识查找适配器，已保存的规则靠这个标识重新解析。"""
        for adapter in self._adapters:
            if adapter.descriptor.adapter_id == adapter_id:
                return adapter
        return None

    def describe(self) -> tuple[GameAdapterDescriptor, ...]:
        """返回全部已注册适配器的声明，供文档和界面展示。"""
        return tuple(item.descriptor for item in self._adapters)


def _support_reason(
    descriptor: GameAdapterDescriptor,
    support: AdapterSupport,
) -> str:
    """把支持程度转成一句中文说明，返回可读文本。"""
    if support is AdapterSupport.SUPPORTED:
        return f"{descriptor.display_name}已验证支持当前游戏版本"
    if support is AdapterSupport.UNVERIFIED_VERSION:
        return (
            f"{descriptor.display_name}还没有在本机验证过这个游戏版本，"
            "可以尝试，失败时按通用流程重新定位"
        )
    return f"{descriptor.display_name}不支持当前游戏版本，需要按通用流程重新制作"
