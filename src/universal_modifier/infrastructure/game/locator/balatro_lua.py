"""沿 Balatro 的 LuaJIT 全局表链定位金币地址。

实现依据 LuaJIT TValue/GCtab 的公开结构和 BalatroTrainer 作者公开的
“_G -> G -> G.GAME -> dollars”思路独立实现，不执行游戏内代码。
参考：https://github.com/Sucidin/BalatroTrainer
"""

import struct
import threading
from dataclasses import dataclass

import psutil

from universal_modifier.infrastructure.game.memory.windows_memory import WindowsProcessMemory

LOW_ADDRESS_END = 0x100000000
LJ_TSTR = 0xFFFFFFFB
TTAB = 0xFFFFFFF4
TABLE_HEADER_SIZE = 0x40
NODE_WINDOW_SIZE = 0x10000
GLOBAL_HINTS = (
    "love",
    "print",
    "math",
    "string",
    "table",
    "pairs",
    "ipairs",
    "tostring",
    "setmetatable",
    "os",
)
REQUIRED_KEYS = (
    "G",
    "GAME",
    "dollars",
    "current_round",
    "hands_left",
    "discards_left",
)


@dataclass(frozen=True, slots=True)
class _LuaCache:
    """保存一次进程内发现的 Lua 根和字符串键缓存。"""

    created_at: float
    root: int
    strings: dict[str, tuple[int, ...]]
    keys: dict[str, tuple[int, ...]]


class BalatroLuaAdapter:
    """通过 LuaJIT 表节点定位 Balatro 当前对局的金币。"""

    def __init__(
        self,
        memory: WindowsProcessMemory | None = None,
        max_scan_bytes: int = 2 * 1024 * 1024 * 1024,
    ) -> None:
        """注入内存访问器并设置低地址扫描预算。"""
        self._memory = memory or WindowsProcessMemory()
        self._max_scan_bytes = max_scan_bytes
        self._cache: dict[int, _LuaCache] = {}
        self._lock = threading.RLock()

    def locate_money(self, process_id: int) -> int:
        """从 Lua 全局表重新走查金币地址，失败时抛出值错误。"""
        return self.locate_fields(process_id)["dollars"]

    def locate_fields(self, process_id: int) -> dict[str, int]:
        """重新走查当前对局全部字段，返回字段标识到地址的映射。"""
        try:
            process = psutil.Process(process_id)
            created_at = float(process.create_time())
            name = process.name().casefold()
        except (psutil.NoSuchProcess, psutil.AccessDenied) as error:
            raise ValueError("小丑牌进程已经退出") from error
        if name != "balatro.exe":
            raise ValueError("当前进程不是小丑牌，不能使用专用定位")
        with self._lock:
            cached = self._cache.get(process_id)
            if cached is not None and abs(cached.created_at - created_at) <= 0.01:
                try:
                    return self._walk_fields(process_id, cached)
                except ValueError:
                    self._cache.pop(process_id, None)
            cache = self._discover(process_id, created_at)
            self._cache[process_id] = cache
            return self._walk_fields(process_id, cache)

    def _discover(self, process_id: int, created_at: float) -> _LuaCache:
        """扫描低地址可写区并建立字符串键索引，返回可用 Lua 根缓存。"""
        strings = self._find_string_addresses(process_id)
        if not strings.get("dollars"):
            raise ValueError("没有找到小丑牌的金币字段，请先进入一局游戏")
        keys = self._find_key_addresses(process_id, strings)
        root = self._find_g_table(process_id, keys, strings)
        if root is None:
            raise ValueError("没有找到小丑牌的全局游戏表，请先进入一局游戏")
        cache = _LuaCache(
            created_at=created_at,
            root=root,
            strings=strings,
            keys=keys,
        )
        self._walk_from(process_id, cache)
        return cache

    def _find_string_addresses(self, process_id: int) -> dict[str, tuple[int, ...]]:
        """搜索全局名和字段名的 GCstr 数据，返回名称到地址的映射。"""
        names = tuple(dict.fromkeys((*GLOBAL_HINTS, *REQUIRED_KEYS)))
        patterns = {name: name.encode("ascii") + b"\x00" for name in names}
        found = self._memory.scan_fixed_patterns(
            process_id,
            patterns,
            end_address=LOW_ADDRESS_END,
            max_scan_bytes=self._max_scan_bytes,
            alignment=4,
        )
        result: dict[str, tuple[int, ...]] = {}
        for name, addresses in found.items():
            valid: list[int] = []
            for address in addresses:
                previous = self._read_bytes(process_id, address - 1, 1)
                if previous:
                    character = previous[0]
                    if chr(character).isalnum() or character == ord("_"):
                        continue
                length = self._read_u32(process_id, address - 4)
                if length == len(name):
                    valid.append(address)
            result[name] = tuple(valid)
        return result

    def _find_key_addresses(
        self,
        process_id: int,
        strings: dict[str, tuple[int, ...]],
    ) -> dict[str, tuple[int, ...]]:
        """搜索字符串的 TValue 引用，返回键名到键节点地址的映射。"""
        patterns: dict[str, bytes] = {}
        owners: dict[str, tuple[str, int]] = {}
        for name, addresses in strings.items():
            for index, string_address in enumerate(addresses):
                token = f"{name}\0{index}"
                patterns[token] = struct.pack(
                    "<I", (string_address - 16) & 0xFFFFFFFF
                )
                owners[token] = (name, string_address)
        if not patterns:
            return {}
        references = self._memory.scan_fixed_patterns(
            process_id,
            patterns,
            end_address=LOW_ADDRESS_END,
            max_scan_bytes=self._max_scan_bytes,
            alignment=4,
        )
        keys: dict[str, list[int]] = {}
        for token, addresses in references.items():
            name, _string_address = owners[token]
            for address in addresses:
                if self._read_u32(process_id, address + 4) == LJ_TSTR:
                    keys.setdefault(name, []).append(address)
        return {name: tuple(addresses) for name, addresses in keys.items()}

    def _find_g_table(
        self,
        process_id: int,
        keys: dict[str, tuple[int, ...]],
        strings: dict[str, tuple[int, ...]],
    ) -> int | None:
        """聚类标准库全局键，找到并通过真实对象链验证 G 表。"""
        points: dict[int, str] = {}
        for name in GLOBAL_HINTS:
            for address in keys.get(name, ()):
                points[address] = name
        if len(points) < 5:
            return None
        ordered = sorted(points)
        best_count = 0
        best_span = 1 << 60
        best_range = (0, 0)
        for index, address in enumerate(ordered):
            end = index
            while end < len(ordered) and ordered[end] - address <= 0x8000:
                end += 1
            window = ordered[index:end]
            names = {points[item] for item in window}
            span = window[-1] - address if window else 0
            if len(names) > best_count or (
                len(names) == best_count and span < best_span
            ):
                best_count = len(names)
                best_span = span
                best_range = (address, window[-1] if window else address)
        if best_count < 5:
            return None
        low, high = best_range
        for address in keys.get("G", ()):
            if not low - 0x4000 <= address <= high + 0x4000:
                continue
            if self._read_u32(process_id, address - 4) != TTAB:
                continue
            table = self._read_u32(process_id, address - 8)
            if table is None or not 0x100000 < table < 0xF0000000:
                continue
            try:
                self._walk_from(
                    process_id,
                    _LuaCache(
                        created_at=0,
                        root=table,
                        strings=strings,
                        keys=keys,
                    ),
                )
            except ValueError:
                continue
            return table
        return None

    def _walk_from(self, process_id: int, cache: _LuaCache) -> int:
        """从 G 表沿 GAME、current_round 和 dollars 走查，返回金币地址。"""
        return self._walk_fields(process_id, cache)["dollars"]

    def _walk_fields(self, process_id: int, cache: _LuaCache) -> dict[str, int]:
        """走查对局表并返回各字段地址，数据未就绪时抛出值错误。"""
        game_table = self._find_table_value(process_id, cache, cache.root, "GAME")
        if game_table is None:
            raise ValueError("当前没有进行中的小丑牌对局")
        current_round = self._find_table_value(
            process_id,
            cache,
            game_table,
            "current_round",
        )
        if current_round is None:
            raise ValueError("当前没有进行中的小丑牌对局")
        hands = self._find_number_value(
            process_id, cache, current_round, "hands_left", 0, 99
        )
        discards = self._find_number_value(
            process_id,
            cache,
            current_round,
            "discards_left",
            0,
            99,
        )
        money = self._find_double_value(
            process_id, cache, game_table, "dollars", -1e9, 1e9
        )
        if money is None or hands is None or discards is None:
            raise ValueError("小丑牌对局数据尚未稳定，请回到牌桌后再试")
        return {
            "dollars": money,
            "hands_left": hands,
            "discards_left": discards,
        }

    def _find_table_value(
        self,
        process_id: int,
        cache: _LuaCache,
        table: int,
        name: str,
    ) -> int | None:
        """在表节点中查找子表值，返回子表对象地址。"""
        for string_address in cache.strings.get(name, ()):
            for _key, tag, raw, _value in self._table_find_key(
                process_id, table, string_address
            ):
                if tag == TTAB and raw is not None and 0x100000 < raw < 0xF0000000:
                    return raw
        return None

    def _find_number_value(
        self,
        process_id: int,
        cache: _LuaCache,
        table: int,
        name: str,
        minimum: float,
        maximum: float,
    ) -> int | None:
        """在表节点中查找指定范围的整数值，返回数值地址。"""
        for string_address in cache.strings.get(name, ()):
            for _key, _tag, _raw, value_address in self._table_find_key(
                process_id, table, string_address
            ):
                value = self._read_double(process_id, value_address)
                if (
                    value is not None
                    and float(value).is_integer()
                    and minimum <= value <= maximum
                ):
                    return value_address
        return None

    def _find_double_value(
        self,
        process_id: int,
        cache: _LuaCache,
        table: int,
        name: str,
        minimum: float,
        maximum: float,
    ) -> int | None:
        """在表节点中查找指定范围的浮点值，返回数值地址。"""
        for string_address in cache.strings.get(name, ()):
            for _key, _tag, _raw, value_address in self._table_find_key(
                process_id, table, string_address
            ):
                value = self._read_double(process_id, value_address)
                if value is not None and minimum <= value <= maximum:
                    return value_address
        return None

    def _table_find_key(
        self,
        process_id: int,
        table: int,
        string_address: int,
    ) -> list[tuple[int, int | None, int | None, int]]:
        """在表节点中搜索键，返回键地址、值标签、原始值和值地址列表。"""
        header = self._read_bytes(process_id, table, TABLE_HEADER_SIZE)
        if header is None or len(header) != TABLE_HEADER_SIZE:
            return []
        target = struct.pack("<I", (string_address - 16) & 0xFFFFFFFF)
        for offset in (24, 20, 28, 16, 32, 12, 36):
            node_base = struct.unpack_from("<I", header, offset)[0]
            if not 0x100000 < node_base < 0xF0000000:
                continue
            nodes = self._read_bytes(process_id, node_base, NODE_WINDOW_SIZE)
            if nodes is None:
                continue
            hits: list[tuple[int, int | None, int | None, int]] = []
            position = 0
            while True:
                index = nodes.find(target, position)
                if index < 0:
                    break
                if index % 4 == 0 and 8 <= index + 8 <= len(nodes):
                    key_tag = struct.unpack_from("<I", nodes, index + 4)[0]
                    if key_tag == LJ_TSTR:
                        value_tag = struct.unpack_from("<I", nodes, index - 4)[0]
                        raw_value = struct.unpack_from("<I", nodes, index - 8)[0]
                        hits.append(
                            (
                                node_base + index,
                                value_tag,
                                raw_value,
                                node_base + index - 8,
                            )
                        )
                position = index + 1
            if hits:
                return hits
        return []

    def _read_bytes(self, process_id: int, address: int, size: int) -> bytes | None:
        """安全读取目标进程字节，失败时返回空值。"""
        try:
            return self._memory.read_bytes(process_id, address, size)
        except (OSError, RuntimeError, ValueError):
            return None

    def _read_u32(self, process_id: int, address: int) -> int | None:
        """读取无符号 32 位整数，失败时返回空值。"""
        data = self._read_bytes(process_id, address, 4)
        return struct.unpack("<I", data)[0] if data and len(data) == 4 else None

    def _read_double(self, process_id: int, address: int) -> float | None:
        """读取双精度浮点数，失败时返回空值。"""
        data = self._read_bytes(process_id, address, 8)
        return struct.unpack("<d", data)[0] if data and len(data) == 8 else None
