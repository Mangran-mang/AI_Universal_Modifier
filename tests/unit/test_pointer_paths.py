"""反向指针链搜索的单元测试。"""

import struct
import unittest

from universal_modifier.domain.models.locator import ModuleSnapshot
from universal_modifier.infrastructure.game.memory.pointer_paths import (
    PointerPath,
    find_pointer_paths,
)

MODULE_BASE = 0x10000000
MODULE_SIZE = 0x2000
HEAP_BASE = 0x50000000
HEAP_SIZE = 0x4000


class FakeMemory:
    """用两段连续内存模拟模块可写区和堆。"""

    def __init__(self) -> None:
        """创建模块区和堆区两块零填充内存，初始化后返回空。"""
        self.regions = {
            MODULE_BASE: bytearray(MODULE_SIZE),
            HEAP_BASE: bytearray(HEAP_SIZE),
        }

    def write_qword(self, address: int, value: int) -> None:
        """在指定地址写入一个 8 字节指针值，完成后返回空。"""
        for base, data in self.regions.items():
            if base <= address < base + len(data):
                struct.pack_into("<Q", data, address - base, value)
                return
        raise AssertionError(f"地址 0x{address:X} 不在测试内存中")

    def iter_writable_regions(self, process_id: int):
        """返回全部测试区域。"""
        for base, data in self.regions.items():
            yield base, len(data)

    def read_bytes(self, process_id: int, address: int, size: int):
        """读取指定地址的字节，越界时返回空值。"""
        for base, data in self.regions.items():
            if base <= address < base + len(data):
                offset = address - base
                return bytes(data[offset : offset + size])
        return None


MODULES = [
    ModuleSnapshot(
        name="Game.exe",
        path="C:/game/Game.exe",
        base_address=MODULE_BASE,
        size=MODULE_SIZE,
    )
]


class PointerPathTest(unittest.TestCase):
    """验证单级、多级和无解三种情况。"""

    def setUp(self) -> None:
        """创建测试内存，初始化后返回空。"""
        self.memory = FakeMemory()

    def test_finds_single_level_chain(self) -> None:
        """检查模块内的指针能生成一级链，并返回空。"""
        root = MODULE_BASE + 0x100
        pointer_value = HEAP_BASE
        target = pointer_value + 0x18
        self.memory.write_qword(root, pointer_value)
        paths = find_pointer_paths(self.memory, MODULES, 1, target)
        self.assertEqual(
            paths,
            (
                PointerPath(
                    module_name="Game.exe",
                    static_offset=0x100,
                    offsets=(0x18,),
                    pointer_size=8,
                ),
            ),
        )

    def test_finds_two_level_chain(self) -> None:
        """检查二级链的偏移顺序是从根到目标，并返回空。"""
        root = MODULE_BASE + 0x200
        middle = HEAP_BASE + 0x100
        pointer_value = HEAP_BASE + 0x2000
        target = pointer_value + 0x20
        # 根保存的是 middle 之前的地址，靠第一级偏移落到 middle
        self.memory.write_qword(root, middle - 0x10)
        self.memory.write_qword(middle, pointer_value)
        paths = find_pointer_paths(self.memory, MODULES, 1, target)
        self.assertIn(
            PointerPath(
                module_name="Game.exe",
                static_offset=0x200,
                offsets=(0x10, 0x20),
                pointer_size=8,
            ),
            paths,
        )

    def test_ignores_offset_beyond_limit(self) -> None:
        """检查超出偏移上限的指针不被当作候选，并返回空。"""
        root = MODULE_BASE + 0x100
        target = HEAP_BASE + 0x9000
        self.memory.write_qword(root, HEAP_BASE)
        paths = find_pointer_paths(
            self.memory,
            MODULES,
            1,
            target,
            max_offset=0x1000,
        )
        self.assertEqual(paths, ())

    def test_finds_chain_deeper_than_three_levels(self) -> None:
        """检查四级链在放宽深度后能被找到，并返回空。

        Godot、自研引擎的对象层级常常比三级更深，这正是深搜存在的意义。
        """
        target = HEAP_BASE + 0x1000
        level3 = HEAP_BASE + 0x300
        level2 = HEAP_BASE + 0x200
        level1 = HEAP_BASE + 0x100
        root = MODULE_BASE + 0x200
        self.memory.write_qword(root, level1 - 0x8)
        self.memory.write_qword(level1, level2 - 0x8)
        self.memory.write_qword(level2, level3 - 0x8)
        self.memory.write_qword(level3, target - 0x8)
        deep_offsets = (0x8, 0x8, 0x8, 0x8)
        shallow = find_pointer_paths(self.memory, MODULES, 1, target, max_depth=3)
        self.assertFalse(
            any(path.offsets == deep_offsets for path in shallow),
            "深度限制为 3 时不应该给出四级链",
        )
        paths = find_pointer_paths(self.memory, MODULES, 1, target, max_depth=5)
        self.assertTrue(
            any(path.offsets == deep_offsets for path in paths),
            f"应找到四级链，实际：{paths}",
        )

    def test_returns_empty_without_modules(self) -> None:
        """检查没有任何模块时直接返回空，并返回空。"""
        self.assertEqual(find_pointer_paths(self.memory, [], 1, HEAP_BASE), ())

    def test_depth_limit_is_respected(self) -> None:
        """检查层级上限为 1 时不会继续向上搜索，并返回空。"""
        root = MODULE_BASE + 0x200
        middle = HEAP_BASE + 0x100
        target = HEAP_BASE + 0x2020
        self.memory.write_qword(root, middle - 0x10)
        self.memory.write_qword(middle, target)
        paths = find_pointer_paths(self.memory, MODULES, 1, target, max_depth=1)
        self.assertEqual(paths, ())

    def test_rejects_invalid_pointer_size(self) -> None:
        """检查非法指针宽度被拒绝，并返回空。"""
        with self.assertRaises(ValueError):
            find_pointer_paths(self.memory, MODULES, 1, HEAP_BASE, pointer_size=5)


if __name__ == "__main__":
    unittest.main()
