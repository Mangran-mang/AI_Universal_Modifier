"""使用 Windows 内存 API 扫描和修改本地单机游戏进程。"""

import ctypes
import math
import os
import re
import struct
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager

import psutil
from ctypes import wintypes

from universal_modifier.domain.models.memory_scan import MemoryValueType, ScanCandidate

MEM_COMMIT = 0x1000
MEM_PRIVATE = 0x20000
MEM_MAPPED = 0x40000
MEM_IMAGE = 0x1000000
PAGE_NOACCESS = 0x01
PAGE_READONLY = 0x02
PAGE_READWRITE = 0x04
PAGE_WRITECOPY = 0x08
PAGE_EXECUTE = 0x10
PAGE_EXECUTE_READ = 0x20
PAGE_EXECUTE_READWRITE = 0x40
PAGE_EXECUTE_WRITECOPY = 0x80
PAGE_GUARD = 0x100
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_VM_OPERATION = 0x0008
USER_SPACE_START = 0x10000
USER_SPACE_END = 0x7FFFFFFFFFFF
BLOCKED_PROCESS_NAMES = {
    "system",
    "registry",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "services.exe",
    "lsass.exe",
    "winlogon.exe",
    "fontdrvhost.exe",
    "dwm.exe",
}


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    """描述 Windows 虚拟内存区域的基础信息。"""

    _fields_ = [
        ("BaseAddress", ctypes.c_void_p),
        ("AllocationBase", ctypes.c_void_p),
        ("AllocationProtect", wintypes.DWORD),
        ("PartitionId", wintypes.WORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wintypes.DWORD),
        ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
    ]


@contextmanager
def open_process(process_id: int, writable: bool = False) -> Iterator[int]:
    """打开受控游戏进程并在退出时关闭句柄，返回系统句柄。"""
    if os.name != "nt":
        raise RuntimeError("内存修改工具目前只支持 Windows")
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    access = PROCESS_QUERY_INFORMATION | PROCESS_VM_READ
    if writable:
        access |= PROCESS_VM_WRITE | PROCESS_VM_OPERATION
    handle = kernel32.OpenProcess(access, False, process_id)
    if not handle:
        error_code = ctypes.get_last_error()
        raise RuntimeError(
            f"无法打开游戏进程（错误码 {error_code}）。请确认游戏仍在运行，必要时以管理员身份启动本程序"
        )
    try:
        yield handle
    finally:
        kernel32.CloseHandle(handle)


def ensure_local_game_process(process_id: int) -> psutil.Process:
    """阻止访问本工具自身和关键系统进程，返回目标进程对象。"""
    if process_id == os.getpid():
        raise ValueError("不能修改 AI 万能修改器自身进程")
    try:
        process = psutil.Process(process_id)
        if process.name().casefold() in BLOCKED_PROCESS_NAMES:
            raise ValueError("出于安全考虑，不能修改关键系统进程")
        return process
    except psutil.NoSuchProcess:
        raise ValueError("目标游戏进程不存在，请重新选择游戏") from None
    except psutil.AccessDenied:
        raise ValueError("没有权限读取该游戏进程") from None


def struct_format(value_type: MemoryValueType) -> str:
    """返回数值类型对应的字节格式，格式字符串用于打包和读取。"""
    formats = {
        MemoryValueType.UINT8: "<B",
        MemoryValueType.INT16: "<h",
        MemoryValueType.INT32: "<i",
        MemoryValueType.INT64: "<q",
        MemoryValueType.FLOAT: "<f",
        MemoryValueType.DOUBLE: "<d",
    }
    return formats[value_type]


def pack_value(value_type: MemoryValueType, value: int | float) -> bytes:
    """把数值转换为小端内存字节，返回打包后的字节串。"""
    try:
        return struct.pack(struct_format(value_type), value)
    except (struct.error, OverflowError):
        raise ValueError(f"数值超出 {value_type} 类型范围") from None


def unpack_value(value_type: MemoryValueType, data: bytes) -> int | float:
    """把内存字节转换为数值，返回整数或浮点数。"""
    return struct.unpack(struct_format(value_type), data)[0]


def values_close(value_type: MemoryValueType, left: int | float, right: int | float) -> bool:
    """比较两个内存值是否相同，浮点数使用容差并返回布尔值。"""
    if value_type in (MemoryValueType.FLOAT, MemoryValueType.DOUBLE):
        tolerance = max(1e-6, abs(float(right)) * 1e-5)
        return math.isclose(float(left), float(right), rel_tol=1e-5, abs_tol=tolerance)
    return int(left) == int(right)


def is_readable_region(
    memory_info: MEMORY_BASIC_INFORMATION,
    include_modules: bool = False,
) -> bool:
    """判断内存区域是否可安全读取，返回对应布尔值。"""
    protected = memory_info.Protect & (PAGE_NOACCESS | PAGE_GUARD)
    allowed_types = {MEM_PRIVATE}
    if include_modules:
        allowed_types |= {MEM_IMAGE, MEM_MAPPED}
    return (
        memory_info.State == MEM_COMMIT
        and memory_info.Type in allowed_types
        and not protected
    )


def compile_byte_pattern(pattern: Sequence[int | None]) -> re.Pattern[bytes]:
    """把字节和通配符序列编译为正则，返回可搜索模式。"""
    if not 2 <= len(pattern) <= 128:
        raise ValueError("特征码长度必须在 2 到 128 字节之间")
    if all(item is None for item in pattern):
        raise ValueError("特征码不能全部使用通配符")
    fragments: list[bytes] = []
    for item in pattern:
        if item is None:
            fragments.append(b".")
        elif isinstance(item, int) and 0 <= item <= 255:
            fragments.append(re.escape(bytes((item,))))
        else:
            raise ValueError("特征码字节必须在 0 到 255 之间")
    return re.compile(b"".join(fragments), re.DOTALL)


class WindowsProcessMemory:
    """实现本地单机游戏进程的扫描、筛选、读取和写入。"""

    def __init__(
        self,
        max_scan_bytes: int = 1024 * 1024 * 1024,
        chunk_size: int = 1024 * 1024,
    ) -> None:
        """设置单次扫描上限和分块大小，初始化后返回空。"""
        self._max_scan_bytes = max_scan_bytes
        self._chunk_size = chunk_size

    def scan(
        self,
        process_id: int,
        value_type: MemoryValueType,
        value: int | float,
        max_results: int = 100,
    ) -> list[ScanCandidate]:
        """扫描可读私有内存，并返回数值匹配的候选地址。"""
        ensure_local_game_process(process_id)
        pattern = pack_value(value_type, value)
        size = len(pattern)
        results: list[ScanCandidate] = []
        scanned_bytes = 0
        with open_process(process_id) as handle:
            for base_address, region_size in self._iter_readable_regions(handle):
                offset = 0
                while offset < region_size and scanned_bytes < self._max_scan_bytes:
                    read_size = min(
                        self._chunk_size,
                        region_size - offset,
                        self._max_scan_bytes - scanned_bytes,
                    )
                    data = self._read_bytes(handle, base_address + offset, read_size)
                    scanned_bytes += read_size
                    offset += read_size
                    if not data:
                        continue
                    position = data.find(pattern)
                    while position >= 0:
                        absolute_address = base_address + offset - read_size + position
                        if absolute_address % size == 0:
                            results.append(ScanCandidate(address=absolute_address, value=value))
                            if len(results) >= max_results:
                                return results
                        position = data.find(pattern, position + 1)
                if scanned_bytes >= self._max_scan_bytes:
                    break
        return results

    def refine(
        self,
        process_id: int,
        value_type: MemoryValueType,
        value: int | float,
        addresses: Sequence[int],
    ) -> list[ScanCandidate]:
        """重新扫描并与旧候选取交集，返回仍然匹配的地址。"""
        ensure_local_game_process(process_id)
        address_filter = set(addresses)
        if not address_filter:
            return []
        pattern = pack_value(value_type, value)
        size = len(pattern)
        results: list[ScanCandidate] = []
        scanned_bytes = 0
        with open_process(process_id) as handle:
            for base_address, region_size in self._iter_readable_regions(handle):
                offset = 0
                while offset < region_size and scanned_bytes < self._max_scan_bytes:
                    read_size = min(
                        self._chunk_size,
                        region_size - offset,
                        self._max_scan_bytes - scanned_bytes,
                    )
                    data = self._read_bytes(handle, base_address + offset, read_size)
                    scanned_bytes += read_size
                    offset += read_size
                    if not data:
                        continue
                    position = data.find(pattern)
                    while position >= 0:
                        absolute_address = base_address + offset - read_size + position
                        if absolute_address in address_filter:
                            results.append(
                                ScanCandidate(address=absolute_address, value=value)
                            )
                        position = data.find(pattern, position + 1)
                if scanned_bytes >= self._max_scan_bytes:
                    break
        return results

    def read(
        self,
        process_id: int,
        value_type: MemoryValueType,
        addresses: Sequence[int],
    ) -> list[ScanCandidate]:
        """读取一组地址的当前值，返回成功读取的候选列表。"""
        ensure_local_game_process(process_id)
        size = len(pack_value(value_type, 0))
        results: list[ScanCandidate] = []
        with open_process(process_id) as handle:
            for address in addresses:
                data = self._read_bytes(handle, address, size)
                if data is None or len(data) != size:
                    continue
                results.append(
                    ScanCandidate(address=address, value=unpack_value(value_type, data))
                )
        return results

    def write(
        self,
        process_id: int,
        value_type: MemoryValueType,
        addresses: Sequence[int],
        value: int | float,
    ) -> int:
        """把新值写入一组地址，并返回成功写入的地址数量。"""
        ensure_local_game_process(process_id)
        data = pack_value(value_type, value)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.WriteProcessMemory.argtypes = [
            wintypes.HANDLE,
            wintypes.LPCVOID,
            wintypes.LPVOID,
            ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        kernel32.WriteProcessMemory.restype = wintypes.BOOL
        written_count = 0
        with open_process(process_id, writable=True) as handle:
            for address in addresses:
                buffer = ctypes.create_string_buffer(data)
                written = ctypes.c_size_t(0)
                success = kernel32.WriteProcessMemory(
                    handle,
                    ctypes.c_void_p(address),
                    buffer,
                    len(data),
                    ctypes.byref(written),
                )
                if success and written.value == len(data):
                    written_count += 1
        return written_count

    def is_writable_address(self, process_id: int, address: int) -> bool:
        """查询目标地址是否位于可写已提交页，返回布尔值。"""
        ensure_local_game_process(process_id)
        if not USER_SPACE_START <= address < USER_SPACE_END:
            return False
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.VirtualQueryEx.argtypes = [
            wintypes.HANDLE,
            wintypes.LPCVOID,
            ctypes.POINTER(MEMORY_BASIC_INFORMATION),
            ctypes.c_size_t,
        ]
        kernel32.VirtualQueryEx.restype = ctypes.c_size_t
        with open_process(process_id) as handle:
            memory_info = MEMORY_BASIC_INFORMATION()
            if not kernel32.VirtualQueryEx(
                handle,
                ctypes.c_void_p(address),
                ctypes.byref(memory_info),
                ctypes.sizeof(memory_info),
            ):
                return False
        writable_flags = (
            PAGE_READWRITE
            | PAGE_WRITECOPY
            | PAGE_EXECUTE_READWRITE
            | PAGE_EXECUTE_WRITECOPY
        )
        return (
            memory_info.State == MEM_COMMIT
            and not memory_info.Protect & (PAGE_NOACCESS | PAGE_GUARD)
            and bool(memory_info.Protect & writable_flags)
        )

    def read_bytes(self, process_id: int, address: int, size: int) -> bytes | None:
        """读取目标进程一段原始字节，失败或长度不符时返回空值。"""
        ensure_local_game_process(process_id)
        if not 0 < size <= self._chunk_size:
            raise ValueError("单次读取长度无效")
        if not USER_SPACE_START <= address < USER_SPACE_END:
            raise ValueError("读取地址超出用户空间")
        with open_process(process_id) as handle:
            return self._read_bytes(handle, address, size)

    def search_pattern(
        self,
        process_id: int,
        pattern: Sequence[int | None],
        start_address: int = USER_SPACE_START,
        end_address: int = USER_SPACE_END,
        max_results: int = 2,
        max_scan_bytes: int = 128 * 1024 * 1024,
        include_modules: bool = False,
    ) -> list[int]:
        """在限定地址范围搜索字节特征，返回最多指定数量的命中地址。"""
        ensure_local_game_process(process_id)
        if not USER_SPACE_START <= start_address < end_address <= USER_SPACE_END:
            raise ValueError("搜索地址范围无效")
        if not 1 <= max_results <= 100 or max_scan_bytes <= 0:
            raise ValueError("搜索数量或预算无效")
        expression = compile_byte_pattern(pattern)
        pattern_size = len(pattern)
        overlap_size = pattern_size - 1
        results: list[int] = []
        scanned_bytes = 0
        with open_process(process_id) as handle:
            for base_address, region_size in self._iter_readable_regions(
                handle, include_modules=include_modules
            ):
                region_start = max(base_address, start_address)
                region_end = min(base_address + region_size, end_address)
                if region_start >= region_end:
                    continue
                cursor = region_start
                carry = b""
                while cursor < region_end and scanned_bytes < max_scan_bytes:
                    read_size = min(
                        self._chunk_size,
                        region_end - cursor,
                        max_scan_bytes - scanned_bytes,
                    )
                    data = self._read_bytes(handle, cursor, read_size)
                    scanned_bytes += read_size
                    if data is None:
                        carry = b""
                        cursor += read_size
                        continue
                    combined = carry + data if carry else data
                    combined_base = cursor - len(carry)
                    for match in expression.finditer(combined):
                        found_address = combined_base + match.start()
                        if found_address < region_start or found_address >= region_end:
                            continue
                        if found_address not in results:
                            results.append(found_address)
                            if len(results) >= max_results:
                                return sorted(results)
                    carry = combined[-overlap_size:] if overlap_size else b""
                    cursor += read_size
                if scanned_bytes >= max_scan_bytes:
                    break
        return sorted(results)

    def scan_fixed_patterns(
        self,
        process_id: int,
        patterns: Mapping[str, bytes],
        end_address: int = 0x100000000,
        max_scan_bytes: int = 1024 * 1024 * 1024,
        alignment: int = 4,
        max_results_per_pattern: int = 20000,
    ) -> dict[str, list[int]]:
        """在低地址可写区域批量搜索定长字节，返回各模式命中地址。"""
        ensure_local_game_process(process_id)
        if not patterns or any(
            not 1 <= len(value) <= 4096 for value in patterns.values()
        ):
            raise ValueError("定长搜索模式无效")
        if not USER_SPACE_START < end_address <= USER_SPACE_END:
            raise ValueError("定长搜索结束地址无效")
        if max_scan_bytes <= 0 or alignment <= 0:
            raise ValueError("定长搜索预算或对齐无效")
        overlap_size = max(len(value) for value in patterns.values()) - 1
        results: dict[str, list[int]] = {name: [] for name in patterns}
        seen: dict[str, set[int]] = {name: set() for name in patterns}
        scanned_bytes = 0
        with open_process(process_id) as handle:
            for base_address, region_size in self._iter_writable_regions(
                handle, end_address
            ):
                cursor = base_address
                carry = b""
                while cursor < base_address + region_size and scanned_bytes < max_scan_bytes:
                    read_size = min(
                        self._chunk_size,
                        base_address + region_size - cursor,
                        max_scan_bytes - scanned_bytes,
                    )
                    data = self._read_bytes(handle, cursor, read_size)
                    scanned_bytes += read_size
                    if data is None:
                        carry = b""
                        cursor += read_size
                        continue
                    combined = carry + data if carry else data
                    combined_base = cursor - len(carry)
                    for name, pattern in patterns.items():
                        if len(results[name]) >= max_results_per_pattern:
                            continue
                        position = 0
                        while True:
                            index = combined.find(pattern, position)
                            if index < 0:
                                break
                            address = combined_base + index
                            if address % alignment == 0 and address not in seen[name]:
                                seen[name].add(address)
                                results[name].append(address)
                                if len(results[name]) >= max_results_per_pattern:
                                    break
                            position = index + 1
                    carry = combined[-overlap_size:] if overlap_size else b""
                    cursor += read_size
                if scanned_bytes >= max_scan_bytes:
                    break
        return {name: sorted(addresses) for name, addresses in results.items()}

    def iter_writable_regions(
        self,
        process_id: int,
        end_address: int = USER_SPACE_END,
    ) -> Iterable[tuple[int, int]]:
        """遍历目标进程的可写区域，返回起始地址和区域大小。"""
        with open_process(process_id) as handle:
            yield from self._iter_writable_regions(handle, end_address)

    def _iter_writable_regions(
        self,
        handle: int,
        end_address: int,
    ) -> Iterable[tuple[int, int]]:
        """遍历低于结束地址的已提交可写区域，返回起始地址和大小。"""
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.VirtualQueryEx.argtypes = [
            wintypes.HANDLE,
            wintypes.LPCVOID,
            ctypes.POINTER(MEMORY_BASIC_INFORMATION),
            ctypes.c_size_t,
        ]
        kernel32.VirtualQueryEx.restype = ctypes.c_size_t
        writable_flags = (
            PAGE_READWRITE
            | PAGE_WRITECOPY
            | PAGE_EXECUTE_READWRITE
            | PAGE_EXECUTE_WRITECOPY
        )
        address = USER_SPACE_START
        while address < end_address:
            memory_info = MEMORY_BASIC_INFORMATION()
            result = kernel32.VirtualQueryEx(
                handle,
                ctypes.c_void_p(address),
                ctypes.byref(memory_info),
                ctypes.sizeof(memory_info),
            )
            if not result:
                break
            base_address = int(memory_info.BaseAddress or address)
            region_size = int(memory_info.RegionSize)
            if region_size <= 0:
                break
            if (
                memory_info.State == MEM_COMMIT
                and not memory_info.Protect & (PAGE_NOACCESS | PAGE_GUARD)
                and bool(memory_info.Protect & writable_flags)
            ):
                yield base_address, min(region_size, end_address - base_address)
            next_address = base_address + region_size
            if next_address <= address:
                break
            address = next_address

    def _iter_readable_regions(
        self,
        handle: int,
        include_modules: bool = False,
    ) -> Iterable[tuple[int, int]]:
        """遍历可读内存区域，逐个返回起始地址和区域大小。"""
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.VirtualQueryEx.argtypes = [
            wintypes.HANDLE,
            wintypes.LPCVOID,
            ctypes.POINTER(MEMORY_BASIC_INFORMATION),
            ctypes.c_size_t,
        ]
        kernel32.VirtualQueryEx.restype = ctypes.c_size_t
        address = USER_SPACE_START
        while address < USER_SPACE_END:
            memory_info = MEMORY_BASIC_INFORMATION()
            result = kernel32.VirtualQueryEx(
                handle,
                ctypes.c_void_p(address),
                ctypes.byref(memory_info),
                ctypes.sizeof(memory_info),
            )
            if not result:
                break
            base_address = int(memory_info.BaseAddress or address)
            region_size = int(memory_info.RegionSize)
            if region_size <= 0:
                break
            if is_readable_region(memory_info, include_modules=include_modules):
                yield base_address, region_size
            next_address = base_address + region_size
            if next_address <= address:
                break
            address = next_address

    def _read_bytes(self, handle: int, address: int, size: int) -> bytes | None:
        """从进程读取指定字节，失败时返回空值。"""
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.ReadProcessMemory.argtypes = [
            wintypes.HANDLE,
            wintypes.LPCVOID,
            wintypes.LPVOID,
            ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        kernel32.ReadProcessMemory.restype = wintypes.BOOL
        buffer = ctypes.create_string_buffer(size)
        read = ctypes.c_size_t(0)
        success = kernel32.ReadProcessMemory(
            handle,
            ctypes.c_void_p(address),
            buffer,
            size,
            ctypes.byref(read),
        )
        if not success or read.value != size:
            return None
        return buffer.raw
