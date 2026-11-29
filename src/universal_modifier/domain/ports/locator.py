"""持久化定位器生成和解析的抽象端口。"""

from typing import Protocol

from universal_modifier.domain.models.locator import AddressLocator
from universal_modifier.domain.models.memory_scan import MemoryValueType


class AddressLocatorProvider(Protocol):
    """约定基础设施如何生成候选并解析为当前进程地址。"""

    def build_locators(
        self,
        process_id: int,
        address: int,
        memory_type: MemoryValueType,
    ) -> tuple[AddressLocator, ...]:
        """为一个已知地址生成候选定位器，返回定位器元组。"""
        ...

    def resolve(self, process_id: int, locator: AddressLocator) -> int:
        """在当前进程解析定位器，返回一个可读的目标地址。"""
        ...
