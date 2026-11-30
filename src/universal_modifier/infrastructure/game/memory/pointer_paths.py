"""从目标地址反向搜索指向它的多级指针链。

只做搜索和候选生成，不做写入；每条链是否成立仍要经过跨进程当前值核对。
"""

import bisect
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass

from universal_modifier.domain.models.locator import ModuleSnapshot

CHUNK_SIZE = 4 * 1024 * 1024
CHUNK_OVERLAP = 8
LOW_BITS = 16
MIN_REGION_SIZE = 8
PATHS_PER_ADDRESS = 4
# 正则分支过多会让单次扫描退化到不可用的速度，超过上限直接放弃这一层。
MAX_PATTERN_HEADS = 256


@dataclass(frozen=True, slots=True)
class PointerPath:
    """保存一条从静态根到目标地址的候选指针链。"""

    module_name: str
    static_offset: int
    offsets: tuple[int, ...]
    pointer_size: int

    @property
    def depth(self) -> int:
        """返回链的层级数量。"""
        return len(self.offsets)


def find_pointer_paths(
    memory,
    modules: Iterable[ModuleSnapshot],
    process_id: int,
    target: int,
    pointer_size: int = 8,
    max_depth: int = 3,
    max_offset: int = 0x1000,
    max_results: int = 8,
    max_candidates_per_level: int = 500,
    max_scan_bytes: int = 128 * 1024 * 1024,
) -> tuple[PointerPath, ...]:
    """反向搜索指向目标的指针链，返回按层级排序的候选。"""
    if pointer_size not in (4, 8):
        raise ValueError("指针宽度只能是 4 或 8")
    if max_depth < 1 or max_offset < 0 or max_results < 1:
        raise ValueError("指针链搜索参数不合法")
    module_list = [item for item in modules if item.size > 0]
    if not module_list:
        return ()

    frontier: dict[int, list[tuple[int, ...]]] = {target: [()]}
    results: list[PointerPath] = []
    seen: set[tuple[str, int, tuple[int, ...]]] = set()

    for depth in range(1, max_depth + 1):
        if not frontier:
            break
        next_frontier: dict[int, list[tuple[int, ...]]] = {}
        for source, offset, pointed in _iter_pointer_hits(
            memory,
            process_id,
            frontier.keys(),
            pointer_size,
            max_offset,
            max_scan_bytes,
        ):
            for discovered in frontier.get(pointed, ()):
                chain = (offset,) + discovered
                module = _module_containing(module_list, source)
                if module is not None:
                    key = (module.name, source - module.base_address, chain)
                    if key in seen:
                        continue
                    seen.add(key)
                    results.append(
                        PointerPath(
                            module_name=module.name,
                            static_offset=source - module.base_address,
                            offsets=chain,
                            pointer_size=pointer_size,
                        )
                    )
                    if len(results) >= max_results:
                        return tuple(sorted(results, key=lambda item: item.depth))
                    continue
                if depth >= max_depth:
                    continue
                bucket = next_frontier.setdefault(source, [])
                if len(bucket) < PATHS_PER_ADDRESS and chain not in bucket:
                    bucket.append(chain)
        frontier = _trim(next_frontier, max_candidates_per_level)

    return tuple(sorted(results, key=lambda item: item.depth))


def _trim(
    frontier: dict[int, list[tuple[int, ...]]],
    limit: int,
) -> dict[int, list[tuple[int, ...]]]:
    """把下一层候选裁到上限，返回新的映射。"""
    if len(frontier) <= limit:
        return frontier
    kept = sorted(frontier.items())[:limit]
    return dict(kept)


def _module_containing(
    modules: list[ModuleSnapshot],
    address: int,
) -> ModuleSnapshot | None:
    """查找包含该地址的模块，没有时返回空值。"""
    for module in modules:
        if module.contains(address):
            return module
    return None


def _iter_pointer_hits(
    memory,
    process_id: int,
    targets: Iterable[int],
    pointer_size: int,
    max_offset: int,
    max_scan_bytes: int,
) -> Iterator[tuple[int, int, int]]:
    """扫描可写内存，逐条产出命中指针所在地址、偏移和目标。"""
    target_list = sorted({item for item in targets if item > 0})
    if not target_list:
        return
    by_high: dict[int, list[int]] = {}
    for address in target_list:
        by_high.setdefault(address >> LOW_BITS, []).append(address)
    for bucket in by_high.values():
        bucket.sort()
    pattern = _build_pattern(by_high.keys(), pointer_size)
    if pattern is None:
        return

    scanned = 0
    for base, size in memory.iter_writable_regions(process_id):
        if size < MIN_REGION_SIZE:
            continue
        position = 0
        while position < size:
            read_size = min(CHUNK_SIZE + CHUNK_OVERLAP, size - position)
            if read_size < MIN_REGION_SIZE:
                break
            data = memory.read_bytes(process_id, base + position, read_size)
            if data:
                limit = min(len(data), CHUNK_SIZE)
                yield from _scan_chunk(
                    data,
                    limit,
                    base + position,
                    by_high,
                    pointer_size,
                    max_offset,
                    pattern,
                )
                scanned += read_size
            if scanned >= max_scan_bytes:
                return
            position += CHUNK_SIZE


def _build_pattern(high_values: Iterable[int], pointer_size: int) -> re.Pattern[bytes] | None:
    """按目标高位构造定长字节模式，返回编译后的正则。"""
    head_size = pointer_size - 2
    if head_size <= 0:
        return None
    mask = (1 << (head_size * 8)) - 1
    heads: set[bytes] = set()
    for high in high_values:
        # 偏移可能跨过 16 位边界，因此同时接受高一位和低一位
        for candidate in (high, high - 1, high + 1):
            heads.add((candidate & mask).to_bytes(head_size, "little"))
    if not heads or len(heads) > MAX_PATTERN_HEADS:
        return None
    parts = [re.escape(item) for item in sorted(heads)]
    # 小端序下地址高位位于指针末尾，因此先放 2 个通配字节再匹配高位。
    return re.compile(b".." + b"(?:" + b"|".join(parts) + b")", re.DOTALL)


def _scan_chunk(
    data: bytes,
    limit: int,
    base_address: int,
    by_high: dict[int, list[int]],
    pointer_size: int,
    max_offset: int,
    pattern: re.Pattern[bytes],
) -> Iterator[tuple[int, int, int]]:
    """在一块内存里找出所有指向目标的指针，逐条产出结果。"""
    for match in pattern.finditer(data):
        index = match.start()
        if index >= limit:
            continue
        absolute = base_address + index
        if absolute % pointer_size:
            continue
        value = int.from_bytes(data[index : index + pointer_size], "little")
        upper = value + max_offset
        for high in range(value >> LOW_BITS, (upper >> LOW_BITS) + 1):
            bucket = by_high.get(high)
            if not bucket:
                continue
            position = bisect.bisect_left(bucket, value)
            while position < len(bucket):
                target = bucket[position]
                if target > upper:
                    break
                yield absolute, target - value, target
                position += 1
