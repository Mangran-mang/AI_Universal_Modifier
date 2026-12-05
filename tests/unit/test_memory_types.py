"""新增内存数值类型（单字节与 16 位整数）的单元测试。"""

import unittest

from universal_modifier.domain.models.memory_scan import (
    MemoryValueType,
    parse_memory_value,
)
from universal_modifier.infrastructure.game.memory.windows_memory import (
    pack_value,
    struct_format,
    unpack_value,
)


class MemoryTypeTest(unittest.TestCase):
    """验证新类型的取值范围与字节宽度。"""

    def test_uint8_roundtrip(self) -> None:
        """检查单字节数值能打包并读回，并返回空。"""
        self.assertEqual(len(pack_value(MemoryValueType.UINT8, 255)), 1)
        self.assertEqual(unpack_value(MemoryValueType.UINT8, b"\x7f"), 127)

    def test_int16_roundtrip(self) -> None:
        """检查 16 位整数能打包并读回，并返回空。"""
        self.assertEqual(len(pack_value(MemoryValueType.INT16, -1)), 2)
        self.assertEqual(unpack_value(MemoryValueType.INT16, b"\xff\xff"), -1)

    def test_uint8_bounds(self) -> None:
        """检查单字节超出范围会被拒绝，并返回空。"""
        self.assertEqual(parse_memory_value(MemoryValueType.UINT8, "0"), 0)
        self.assertEqual(parse_memory_value(MemoryValueType.UINT8, "255"), 255)
        with self.assertRaises(ValueError):
            parse_memory_value(MemoryValueType.UINT8, "256")
        with self.assertRaises(ValueError):
            parse_memory_value(MemoryValueType.UINT8, "-1")

    def test_int16_bounds(self) -> None:
        """检查 16 位整数超出范围会被拒绝，并返回空。"""
        self.assertEqual(parse_memory_value(MemoryValueType.INT16, "-32768"), -32768)
        self.assertEqual(parse_memory_value(MemoryValueType.INT16, "32767"), 32767)
        with self.assertRaises(ValueError):
            parse_memory_value(MemoryValueType.INT16, "32768")

    def test_uint8_rejects_float_text(self) -> None:
        """检查单字节不接受小数文本，并返回空。"""
        with self.assertRaises(ValueError):
            parse_memory_value(MemoryValueType.UINT8, "1.5")

    def test_struct_format_covers_all_types(self) -> None:
        """检查所有类型都有字节格式，并返回空。"""
        for value_type in MemoryValueType:
            self.assertTrue(struct_format(value_type))


if __name__ == "__main__":
    unittest.main()
