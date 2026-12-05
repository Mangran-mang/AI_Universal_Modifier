"""在 Windows 进程中生成并解析模块偏移、AOB 和指针链定位器。"""

import struct
from collections.abc import Sequence

from universal_modifier.domain.models.locator import (
    AddressLocator,
    AobLocator,
    LuaTableLocator,
    ModuleOffsetLocator,
    ModuleSnapshot,
    PointerChainLocator,
    format_aob_pattern,
)
from universal_modifier.application.services.game_adapter_registry import (
    GameAdapterRegistry,
)
from universal_modifier.domain.models.memory_scan import MemoryValueType
from universal_modifier.infrastructure.game.memory.pointer_paths import (
    find_pointer_paths,
)
from universal_modifier.infrastructure.game.memory.windows_memory import (
    USER_SPACE_END,
    USER_SPACE_START,
    WindowsProcessMemory,
    pack_value,
)
from universal_modifier.infrastructure.game.locator.module_inspector import WindowsModuleInspector

AOB_CONTEXT_SIZE = 64
AOB_BEFORE_TARGET = 32

# 浅层搜索落空后的深搜参数。层级更深、每层候选更多、扫描预算更大，
# 用于 Godot、自研引擎这类对象层级较深的目标。
DEEP_MAX_DEPTH = 5
DEEP_CANDIDATES_PER_LEVEL = 1500
DEEP_MAX_SCAN_BYTES = 256 * 1024 * 1024


class WindowsAddressLocator:
    """组合模块快照、内存读取和特征搜索实现定位器。"""

    def __init__(
        self,
        memory: WindowsProcessMemory | None = None,
        modules: WindowsModuleInspector | None = None,
        aob_scan_bytes: int = 128 * 1024 * 1024,
        adapters: GameAdapterRegistry | None = None,
    ) -> None:
        """注入内存、模块检查器、适配器注册表并设置特征搜索预算。"""
        self._memory = memory or WindowsProcessMemory()
        self._modules = modules or WindowsModuleInspector()
        self._aob_scan_bytes = max(1024 * 1024, aob_scan_bytes)
        self._adapters = adapters or GameAdapterRegistry()

    def build_locators(
        self,
        process_id: int,
        address: int,
        memory_type: MemoryValueType,
    ) -> tuple[AddressLocator, ...]:
        """为当前地址生成模块偏移和唯一 AOB 候选，返回定位器元组。"""
        if not self._memory.is_writable_address(process_id, address):
            return ()
        modules = self._modules.list_modules(process_id)
        containing = next(
            (module for module in modules if module.contains(address)), None
        )
        locators: list[AddressLocator] = []
        if containing is not None:
            locators.append(
                ModuleOffsetLocator(
                    module_name=containing.name,
                    offset=address - containing.base_address,
                )
            )
        aob_locator = self._build_aob_locator(
            process_id,
            address,
            memory_type,
            containing,
        )
        if aob_locator is not None:
            locators.append(aob_locator)
        return tuple(locators)

    def build_pointer_chains(
        self,
        process_id: int,
        address: int,
        pointer_size: int = 8,
        max_depth: int = 3,
        max_results: int = 6,
        max_scan_bytes: int = 128 * 1024 * 1024,
    ) -> tuple[PointerChainLocator, ...]:
        """为堆上的目标地址反向搜索指针链，返回候选定位器。"""
        if not hasattr(self._memory, "iter_writable_regions"):
            return ()
        modules = self._modules.list_modules(process_id)
        if not modules:
            return ()
        paths = find_pointer_paths(
            self._memory,
            modules,
            process_id,
            address,
            pointer_size=pointer_size,
            max_depth=max_depth,
            max_results=max_results,
            max_scan_bytes=max_scan_bytes,
        )
        if not paths and max_depth < DEEP_MAX_DEPTH:
            # 浅层没找到时再放宽一次：层级更深、每层保留更多候选。
            # 这一步更慢，所以只在第一次完全落空时执行。
            paths = find_pointer_paths(
                self._memory,
                modules,
                process_id,
                address,
                pointer_size=pointer_size,
                max_depth=DEEP_MAX_DEPTH,
                max_results=max_results,
                max_candidates_per_level=DEEP_CANDIDATES_PER_LEVEL,
                max_scan_bytes=DEEP_MAX_SCAN_BYTES,
            )
        return tuple(
            PointerChainLocator(
                module_name=path.module_name,
                static_offset=path.static_offset,
                offsets=path.offsets,
                pointer_size=path.pointer_size,
            )
            for path in paths
        )

    def resolve(self, process_id: int, locator: AddressLocator) -> int:
        """在当前进程解析一个定位器，返回可读目标地址。"""
        if isinstance(locator, ModuleOffsetLocator):
            target = self._resolve_module_offset(process_id, locator)
        elif isinstance(locator, AobLocator):
            target = self._resolve_aob(process_id, locator)
        elif isinstance(locator, PointerChainLocator):
            target = self._resolve_pointer_chain(process_id, locator)
        elif isinstance(locator, LuaTableLocator):
            adapter = self._adapters.find_by_id(locator.adapter)
            if adapter is None:
                raise ValueError(
                    f"当前没有注册定位适配器 {locator.adapter}，无法重新定位"
                )
            target = adapter.locate(process_id, locator.path)
        else:
            raise ValueError("不支持的定位器类型")
        if self._memory.read_bytes(process_id, target, 1) is None:
            raise ValueError("定位结果不可读取")
        return target

    def build_game_locator(
        self,
        process_id: int,
        address: int,
        memory_type: MemoryValueType,
        executable_name: str,
        field_key: str,
        field_label: str,
        executable_sha256: str = "",
        require_address_match: bool = True,
    ) -> tuple[AddressLocator, ...]:
        """按已注册适配器生成语义定位器，未识别或版本不符时返回空。"""
        match = self._adapters.find(executable_name, executable_sha256)
        if match is None or not match.usable:
            return ()
        descriptor = match.adapter.descriptor
        capability = next(
            (
                item
                for item in descriptor.fields
                if item.matches(field_key, field_label)
            ),
            None,
        )
        if capability is None or capability.memory_type is not memory_type:
            return ()
        if not capability.path:
            return ()
        try:
            located = match.adapter.locate(process_id, capability.path)
        except (OSError, RuntimeError, ValueError):
            return ()
        if require_address_match and located != address:
            return ()
        return (
            LuaTableLocator(
                adapter=descriptor.adapter_id,
                path=capability.path,
            ),
        )

    def game_adapter_note(
        self,
        executable_name: str,
        executable_sha256: str = "",
    ) -> str:
        """返回当前游戏适配器的可用性说明，没有匹配适配器时返回空文本。"""
        match = self._adapters.find(executable_name, executable_sha256)
        return match.reason if match is not None else ""

    def _build_aob_locator(
        self,
        process_id: int,
        address: int,
        memory_type: MemoryValueType,
        module: ModuleSnapshot | None,
    ) -> AobLocator | None:
        """读取目标上下文并验证唯一命中，返回 AOB 候选或空值。"""
        value_size = len(pack_value(memory_type, 0))
        for before in (AOB_BEFORE_TARGET, 16, 0):
            if address < before:
                continue
            try:
                context = self._memory.read_bytes(
                    process_id,
                    address - before,
                    AOB_CONTEXT_SIZE,
                )
            except ValueError:
                continue
            if context is None or len(context) != AOB_CONTEXT_SIZE:
                continue
            if before + value_size > len(context):
                continue
            pattern: list[int | None] = list(context)
            for index in range(before, before + value_size):
                pattern[index] = None
            for chunk_start in range(0, AOB_CONTEXT_SIZE - 7, 8):
                if chunk_start < before + value_size and chunk_start + 8 > before:
                    continue
                pointer = int.from_bytes(
                    context[chunk_start : chunk_start + 8], "little"
                )
                if (
                    USER_SPACE_START <= pointer < USER_SPACE_END
                    and pointer % 8 == 0
                ):
                    for index in range(chunk_start, chunk_start + 8):
                        pattern[index] = None
            start = module.base_address if module is not None else USER_SPACE_START
            end = (
                module.base_address + module.size
                if module is not None
                else USER_SPACE_END
            )
            try:
                matches = self._memory.search_pattern(
                    process_id,
                    pattern,
                    start_address=start,
                    end_address=end,
                    max_results=3,
                    max_scan_bytes=self._aob_scan_bytes,
                    include_modules=module is not None,
                )
            except (ValueError, RuntimeError):
                return None
            if matches != [address - before]:
                return None
            return AobLocator(
                module_name=module.name if module is not None else None,
                pattern=format_aob_pattern(tuple(pattern)),
                offset_to_target=before,
            )
        return None

    def _resolve_module_offset(
        self,
        process_id: int,
        locator: ModuleOffsetLocator,
    ) -> int:
        """用当前模块基址解析静态偏移，返回目标地址。"""
        module = self._find_module(process_id, locator.module_name)
        if locator.offset < 0 or locator.offset >= module.size:
            raise ValueError("模块偏移超出当前模块范围")
        return module.base_address + locator.offset

    def _resolve_aob(self, process_id: int, locator: AobLocator) -> int:
        """重新搜索唯一 AOB 命中并计算目标地址。"""
        module = (
            self._find_module(process_id, locator.module_name)
            if locator.module_name
            else None
        )
        start = module.base_address if module is not None else USER_SPACE_START
        end = module.base_address + module.size if module is not None else USER_SPACE_END
        matches = self._memory.search_pattern(
            process_id,
            _parse_pattern(locator.pattern),
            start_address=start,
            end_address=end,
            max_results=3,
            max_scan_bytes=self._aob_scan_bytes,
            include_modules=module is not None,
        )
        if len(matches) != 1:
            raise ValueError("特征码当前不是唯一命中")
        target = matches[0] + locator.offset_to_target
        if not USER_SPACE_START <= target < USER_SPACE_END:
            raise ValueError("特征码目标地址超出用户空间")
        return target

    def _resolve_pointer_chain(
        self,
        process_id: int,
        locator: PointerChainLocator,
    ) -> int:
        """从模块静态根逐级读取指针，返回最终目标地址。"""
        module = self._find_module(process_id, locator.module_name)
        if not 0 <= locator.static_offset < module.size:
            raise ValueError("静态偏移超出当前模块范围")
        if locator.pointer_size not in (4, 8):
            raise ValueError("指针大小无效")
        if not 1 <= len(locator.offsets) <= 3:
            raise ValueError("指针链层级无效")
        current = module.base_address + locator.static_offset
        for index, offset in enumerate(locator.offsets):
            raw = self._memory.read_bytes(process_id, current, locator.pointer_size)
            if raw is None:
                raise ValueError("指针链中间节点不可读取")
            pointer = struct.unpack(
                "<I" if locator.pointer_size == 4 else "<Q", raw
            )[0]
            if not USER_SPACE_START <= pointer < USER_SPACE_END:
                raise ValueError("指针值超出用户空间")
            current = pointer + offset
            if index < len(locator.offsets) - 1 and not (
                USER_SPACE_START <= current < USER_SPACE_END
            ):
                raise ValueError("指针链中间地址超出用户空间")
        return current

    def _find_module(self, process_id: int, module_name: str) -> ModuleSnapshot:
        """按名称查找当前模块，未找到时抛出值错误。"""
        module = self._modules.find_by_name(process_id, module_name)
        if module is None:
            raise ValueError(f"游戏没有加载模块 {module_name}")
        return module


def _parse_pattern(pattern: str) -> tuple[int | None, ...]:
    """把特征码文本解析为字节序列，返回元组。"""
    tokens = pattern.split()
    parsed: list[int | None] = []
    for token in tokens:
        parsed.append(None if token in {"?", "??"} else int(token, 16))
    return tuple(parsed)
