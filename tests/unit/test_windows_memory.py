"""Windows 内存扫描算法的无进程单元测试。"""

import os
import struct
import unittest
from contextlib import nullcontext
from unittest.mock import patch

from universal_modifier.domain.models.memory_scan import MemoryValueType
from universal_modifier.infrastructure.game.memory.windows_memory import (
    WindowsProcessMemory,
    ensure_local_game_process,
    pack_value,
    unpack_value,
    values_close,
)


class StubWindowsMemory(WindowsProcessMemory):
    """用固定内存字节模拟 Windows 进程区域。"""

    def _iter_readable_regions(self, handle):
        """返回一个包含两个整数的模拟区域。"""
        return [(0x10000, 8)]

    def _read_bytes(self, handle, address, size):
        """读取模拟区域中的四个字节，返回对应字节。"""
        values = {
            0x10000: struct.pack("<i", 42),
            0x10004: struct.pack("<i", 7),
        }
        return values.get(address)


class WindowsMemoryTest(unittest.TestCase):
    """验证数值打包和扫描地址计算。"""

    def test_pack_and_compare(self) -> None:
        """检查整数和浮点打包与比较，并返回空。"""
        self.assertEqual(unpack_value(MemoryValueType.INT32, pack_value(MemoryValueType.INT32, 123)), 123)
        self.assertTrue(values_close(MemoryValueType.FLOAT, 1.0, 1.000001))

    def test_scan_finds_aligned_candidate(self) -> None:
        """检查扫描只返回目标值地址，并返回空。"""
        memory = StubWindowsMemory(max_scan_bytes=1024)
        with (
            patch("universal_modifier.infrastructure.game.memory.windows_memory.ensure_local_game_process"),
            patch(
                "universal_modifier.infrastructure.game.memory.windows_memory.open_process",
                return_value=nullcontext(1),
            ),
        ):
            candidates = memory.scan(99999, MemoryValueType.INT32, 42)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].address, 0x10000)

    def test_current_process_is_blocked(self) -> None:
        """检查工具拒绝修改自身进程，并返回空。"""
        with self.assertRaises(ValueError):
            ensure_local_game_process(os.getpid())


if __name__ == "__main__":
    unittest.main()
