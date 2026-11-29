"""跨进程重新定位内存地址的值对象，不包含可直接执行的内容。"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Any

MAX_USER_ADDRESS = 0x7FFFFFFFFFFF


class LocatorKind(StrEnum):
    """列出当前支持的持久化定位方式。"""

    MODULE_OFFSET = "module_offset"
    AOB = "aob"
    POINTER_CHAIN = "pointer_chain"
    LUA_TABLE = "lua_table"


@dataclass(frozen=True, slots=True)
class ModuleSnapshot:
    """描述本次进程中一个已加载模块的位置和大小。"""

    name: str
    path: str
    base_address: int
    size: int

    def contains(self, address: int) -> bool:
        """判断地址是否落在模块范围内，返回布尔值。"""
        return self.base_address <= address < self.base_address + self.size


@dataclass(frozen=True, slots=True)
class ModuleOffsetLocator:
    """用模块名和模块内偏移定位静态地址。"""

    module_name: str
    offset: int
    kind: LocatorKind = LocatorKind.MODULE_OFFSET


@dataclass(frozen=True, slots=True)
class AobLocator:
    """用唯一字节特征及命中点到目标的偏移定位地址。"""

    pattern: str
    offset_to_target: int
    module_name: str | None = None
    kind: LocatorKind = LocatorKind.AOB


@dataclass(frozen=True, slots=True)
class PointerChainLocator:
    """用模块静态根和一至三级指针偏移定位动态地址。"""

    module_name: str
    static_offset: int
    offsets: tuple[int, ...]
    pointer_size: int
    kind: LocatorKind = LocatorKind.POINTER_CHAIN


@dataclass(frozen=True, slots=True)
class LuaTableLocator:
    """用游戏适配器读取 Lua 表路径定位语义字段。"""

    adapter: str
    path: tuple[str, ...]
    kind: LocatorKind = LocatorKind.LUA_TABLE


AddressLocator = (
    ModuleOffsetLocator | AobLocator | PointerChainLocator | LuaTableLocator
)


@dataclass(frozen=True, slots=True)
class LocatorCandidate:
    """保存一个原进程地址及其可尝试的持久化定位器。"""

    address: int
    locators: tuple[AddressLocator, ...]


def parse_aob_pattern(pattern: str) -> tuple[int | None, ...]:
    """解析十六进制特征码，返回字节及空值通配符元组。"""
    tokens = pattern.strip().split()
    if not 2 <= len(tokens) <= 128:
        raise ValueError("特征码长度必须在 2 到 128 字节之间")
    parsed: list[int | None] = []
    for token in tokens:
        if token in {"?", "??"}:
            parsed.append(None)
            continue
        if len(token) != 2:
            raise ValueError("特征码字节必须是两位十六进制或 ??")
        try:
            parsed.append(int(token, 16))
        except ValueError:
            raise ValueError("特征码包含无效十六进制字节") from None
    if all(item is None for item in parsed):
        raise ValueError("特征码不能全部使用通配符")
    return tuple(parsed)


def format_aob_pattern(pattern: tuple[int | None, ...]) -> str:
    """把字节及通配符元组格式化，返回可读特征码。"""
    if not 2 <= len(pattern) <= 128 or all(item is None for item in pattern):
        raise ValueError("特征码长度或内容无效")
    return " ".join("??" if item is None else f"{item:02X}" for item in pattern)


def locator_to_dict(locator: AddressLocator) -> dict[str, Any]:
    """把定位器转换为 JSON 字典，返回可序列化数据。"""
    if isinstance(locator, ModuleOffsetLocator):
        return {
            "kind": locator.kind.value,
            "module_name": _validate_module_name(locator.module_name),
            "offset": _nonnegative_int(locator.offset, "模块偏移"),
        }
    if isinstance(locator, AobLocator):
        parse_aob_pattern(locator.pattern)
        module_name = (
            _validate_module_name(locator.module_name)
            if locator.module_name is not None
            else None
        )
        return {
            "kind": locator.kind.value,
            "module_name": module_name,
            "pattern": locator.pattern,
            "offset_to_target": _integer(locator.offset_to_target, "目标偏移"),
        }
    if isinstance(locator, PointerChainLocator):
        if locator.pointer_size not in (4, 8):
            raise ValueError("指针大小只能是 4 或 8")
        if not 1 <= len(locator.offsets) <= 3:
            raise ValueError("指针链只支持一到三级偏移")
        return {
            "kind": locator.kind.value,
            "module_name": _validate_module_name(locator.module_name),
            "static_offset": _nonnegative_int(locator.static_offset, "静态偏移"),
            "offsets": [_integer(item, "指针偏移") for item in locator.offsets],
            "pointer_size": locator.pointer_size,
        }
    if isinstance(locator, LuaTableLocator):
        adapter = locator.adapter.strip().casefold()
        if not 3 <= len(adapter) <= 64 or not all(
            character.isalnum() or character == "_" for character in adapter
        ):
            raise ValueError("Lua 定位适配器名称无效")
        path = tuple(str(item).strip() for item in locator.path)
        if not 1 <= len(path) <= 8 or any(
            not item or len(item) > 80 or "\x00" in item for item in path
        ):
            raise ValueError("Lua 表路径无效")
        return {
            "kind": locator.kind.value,
            "adapter": adapter,
            "path": list(path),
        }
    raise ValueError("不支持的定位器类型")


def locator_from_dict(data: object) -> AddressLocator:
    """从 JSON 数据还原并校验定位器，返回对应值对象。"""
    if not isinstance(data, dict):
        raise ValueError("定位器必须是 JSON 对象")
    kind = LocatorKind(str(data.get("kind", "")))
    if kind is LocatorKind.MODULE_OFFSET:
        locator: AddressLocator = ModuleOffsetLocator(
            module_name=_validate_module_name(data.get("module_name")),
            offset=_nonnegative_int(data.get("offset"), "模块偏移"),
        )
    elif kind is LocatorKind.AOB:
        raw_module = data.get("module_name")
        locator = AobLocator(
            module_name=_validate_module_name(raw_module) if raw_module else None,
            pattern=str(data.get("pattern", "")),
            offset_to_target=_integer(data.get("offset_to_target"), "目标偏移"),
        )
        parse_aob_pattern(locator.pattern)
    elif kind is LocatorKind.POINTER_CHAIN:
        raw_offsets = data.get("offsets")
        if not isinstance(raw_offsets, list):
            raise ValueError("指针链偏移必须是数组")
        pointer_size = _integer(data.get("pointer_size"), "指针大小")
        if pointer_size not in (4, 8):
            raise ValueError("指针大小只能是 4 或 8")
        if not 1 <= len(raw_offsets) <= 3:
            raise ValueError("指针链只支持一到三级偏移")
        locator = PointerChainLocator(
            module_name=_validate_module_name(data.get("module_name")),
            static_offset=_nonnegative_int(data.get("static_offset"), "静态偏移"),
            offsets=tuple(_integer(item, "指针偏移") for item in raw_offsets),
            pointer_size=pointer_size,
        )
    elif kind is LocatorKind.LUA_TABLE:
        adapter = str(data.get("adapter", "")).strip().casefold()
        if not 3 <= len(adapter) <= 64 or not all(
            character.isalnum() or character == "_" for character in adapter
        ):
            raise ValueError("Lua 定位适配器名称无效")
        raw_path = data.get("path")
        if not isinstance(raw_path, list):
            raise ValueError("Lua 表路径必须是数组")
        path = tuple(str(item).strip() for item in raw_path)
        if not 1 <= len(path) <= 8 or any(
            not item or len(item) > 80 or "\x00" in item for item in path
        ):
            raise ValueError("Lua 表路径无效")
        locator = LuaTableLocator(adapter=adapter, path=path)
    else:
        raise ValueError("不支持的定位器类型")
    return locator


def _validate_module_name(value: object) -> str:
    """校验模块名只能是不含目录的文件名，返回规范化名称。"""
    name = str(value or "").strip()
    if not name or len(name) > 260 or "/" in name or "\\" in name or "\x00" in name:
        raise ValueError("模块名无效")
    return name


def _integer(value: object, label: str) -> int:
    """读取有界整数并排除布尔值，返回整数值。"""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label}必须是整数")
    if not -MAX_USER_ADDRESS <= value <= MAX_USER_ADDRESS:
        raise ValueError(f"{label}超出允许范围")
    return value


def _nonnegative_int(value: object, label: str) -> int:
    """读取非负有界整数，返回整数值。"""
    parsed = _integer(value, label)
    if parsed < 0:
        raise ValueError(f"{label}不能为负数")
    return parsed
