"""Balatro LuaJIT 表链定位器的合成内存测试。"""

import struct
import unittest

from universal_modifier.infrastructure.game.locator.balatro_lua import (
    LJ_TSTR,
    TTAB,
    BalatroLuaAdapter,
    _LuaCache,
)


class FakeLuaMemory:
    """用连续字节数组模拟目标进程的 Lua 表结构。"""

    def __init__(self, size: int = 0x1000000) -> None:
        """创建全零内存，初始化后返回空。"""
        self.data = bytearray(size)

    def write(self, address: int, payload: bytes) -> None:
        """把字节写入模拟地址，完成后返回空。"""
        self.data[address : address + len(payload)] = payload

    def write_u32(self, address: int, value: int) -> None:
        """写入小端 32 位整数，完成后返回空。"""
        self.write(address, struct.pack("<I", value))

    def write_double(self, address: int, value: float) -> None:
        """写入小端双精度值，完成后返回空。"""
        self.write(address, struct.pack("<d", value))

    def read_bytes(self, process_id: int, address: int, size: int) -> bytes | None:
        """读取模拟内存，越界时返回空值。"""
        if address < 0 or address + size > len(self.data):
            return None
        return bytes(self.data[address : address + size])


class BalatroLuaAdapterTest(unittest.TestCase):
    """验证 G→GAME→current_round→dollars 的表链读取。"""

    def setUp(self) -> None:
        """构造包含金币、出牌和弃牌的最小 Lua 表结构。"""
        self.memory = FakeLuaMemory()
        self.strings = {
            "GAME": (0x800000,),
            "dollars": (0x800100,),
            "current_round": (0x800200,),
            "hands_left": (0x800300,),
            "discards_left": (0x800400,),
        }
        g_table = 0x100000
        game_table = 0x300000
        round_table = 0x500000
        self._set_table_header(g_table, 0x200000)
        self._set_table_header(game_table, 0x400000)
        self._set_table_header(round_table, 0x600000)

        self._set_entry(0x200000, 0, "GAME", table=game_table)
        self.money_address = self._set_entry(
            0x400000, 0, "dollars", number=984.0
        )
        self._set_entry(
            0x400000,
            0x18,
            "current_round",
            table=round_table,
        )
        self._set_entry(0x600000, 0, "hands_left", number=4.0)
        self._set_entry(0x600000, 0x18, "discards_left", number=3.0)
        self.cache = _LuaCache(
            created_at=1000.0,
            root=g_table,
            strings=self.strings,
            keys={},
        )

    def _set_table_header(self, table: int, nodes: int) -> None:
        """设置 GCtab 头部的主节点指针，完成后返回空。"""
        self.memory.write_u32(table + 24, nodes)

    def _set_entry(
        self,
        node_base: int,
        offset: int,
        key: str,
        *,
        table: int | None = None,
        number: float | None = None,
    ) -> int:
        """写入一个值和键的 TValue 对，返回值地址。"""
        value_address = node_base + offset
        key_address = value_address + 8
        self.memory.write_u32(
            key_address,
            (self.strings[key][0] - 16) & 0xFFFFFFFF,
        )
        self.memory.write_u32(key_address + 4, LJ_TSTR)
        if table is not None:
            self.memory.write_u32(value_address, table)
            self.memory.write_u32(value_address + 4, TTAB)
        elif number is not None:
            self.memory.write_double(value_address, number)
        return value_address

    def test_walks_global_table_to_money(self) -> None:
        """检查从 G 表能沿真实键链返回金币地址。"""
        adapter = BalatroLuaAdapter(self.memory)
        self.assertEqual(adapter._walk_from(1234, self.cache), self.money_address)

    def test_missing_round_table_fails_safely(self) -> None:
        """检查对局表缺失时返回错误而不是猜测地址。"""
        self.memory.write_u32(0x400018, 0)
        self.memory.write_u32(0x40001C, 0)
        adapter = BalatroLuaAdapter(self.memory)
        with self.assertRaises(ValueError):
            adapter._walk_from(1234, self.cache)


if __name__ == "__main__":
    unittest.main()
