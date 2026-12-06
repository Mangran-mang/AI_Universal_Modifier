"""筛选归零时自动换数据类型重试的测试。"""

import unittest
from pathlib import Path

from universal_modifier.application.services.game_tool_service import GameToolService
from universal_modifier.domain.models.memory_scan import (
    MemoryValueType,
    ScanCandidate,
    ScanSession,
)
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.infrastructure.game.locator.game_runtime import (
    GameRuntimeStatus,
)


class FakeMemory:
    """用字典模拟内存，同一个地址在不同类型下可以有不同值。"""

    def __init__(self) -> None:
        """创建空内存，初始化后返回空。"""
        self.values: dict[int, dict[MemoryValueType, int | float]] = {}
        self.scanned: list[MemoryValueType] = []

    def set_value(self, address: int, value_type: MemoryValueType, value) -> None:
        """设置某个地址在某个类型下的值，完成后返回空。"""
        self.values.setdefault(address, {})[value_type] = value

    def scan(self, process_id, value_type, value, max_results=100):
        """返回该类型下等于目标值的地址。"""
        self.scanned.append(value_type)
        return [
            ScanCandidate(address=address, value=value)
            for address, table in self.values.items()
            if table.get(value_type) == value
        ][:max_results]

    def refine(self, process_id, value_type, value, addresses):
        """只在给定地址里筛选该类型等于目标值的项。"""
        wanted = set(addresses)
        return [
            ScanCandidate(address=address, value=value)
            for address, table in self.values.items()
            if address in wanted and table.get(value_type) == value
        ]


def make_service(memory: FakeMemory) -> GameToolService:
    """装配一个只用到内存组件的服务，返回服务对象。"""
    return GameToolService(
        workspace=GameWorkspace(
            name="Brotato", executable_path=None, directory=Path(".")
        ),
        runtime=None,
        memory=memory,
        scan_sessions=None,
        modifiers=None,
        engine=None,
        experiences=None,
    )


def make_session() -> ScanSession:
    """构造一个 int64 的扫描会话，返回会话对象。"""
    return ScanSession(
        workspace_id="w",
        process_id=1234,
        value_type=MemoryValueType.INT64,
        target_value=23,
        candidates=(ScanCandidate(address=0x100, value=23),),
    )


def make_status() -> GameRuntimeStatus:
    """构造一个运行中的进程状态，返回状态对象。"""
    return GameRuntimeStatus(
        running=True,
        process_id=1234,
        process_name="Brotato.exe",
        architecture="x64",
        engine="Godot",
        executable_path=Path("Brotato.exe"),
        message="",
        executable_sha256="",
    )


class AlternateBaselineTest(unittest.TestCase):
    """验证类型选错时靠扫描时存下的基线纠回来。"""

    def test_switches_to_int32_using_baseline(self) -> None:
        """检查 int64 筛空后改用 int32 基线并收敛，并返回空。"""
        memory = FakeMemory()
        memory.set_value(0x200, MemoryValueType.INT32, 15)
        service = make_service(memory)
        session = make_session()
        service._alternate_baselines[session.id] = (
            MemoryValueType.INT32,
            (0x200,),
        )

        switched = service._refine_from_baseline(session, 15)

        self.assertIsNotNone(switched)
        self.assertIs(switched.value_type, MemoryValueType.INT32)
        self.assertEqual([item.address for item in switched.candidates], [0x200])

    def test_returns_none_without_baseline(self) -> None:
        """检查没有基线时返回空值，并返回空。"""
        service = make_service(FakeMemory())
        self.assertIsNone(service._refine_from_baseline(make_session(), 15))

    def test_returns_none_when_baseline_misses(self) -> None:
        """检查基线里也没有匹配值时返回空值，并返回空。"""
        memory = FakeMemory()
        memory.set_value(0x200, MemoryValueType.INT32, 999)
        service = make_service(memory)
        session = make_session()
        service._alternate_baselines[session.id] = (
            MemoryValueType.INT32,
            (0x200,),
        )
        self.assertIsNone(service._refine_from_baseline(session, 15))

    def test_baseline_is_scanned_at_scan_time(self) -> None:
        """检查 auto 选 int64 时会顺手记录 int32 基线，并返回空。"""
        memory = FakeMemory()
        memory.set_value(0x200, MemoryValueType.INT32, 23)
        service = make_service(memory)
        session = make_session()

        service._remember_alternate_baseline(
            make_status(),
            MemoryValueType.INT64,
            23,
            session,
        )

        self.assertIn(MemoryValueType.INT32, memory.scanned)
        stored = service._alternate_baselines[session.id]
        self.assertIs(stored[0], MemoryValueType.INT32)
        self.assertEqual(stored[1], (0x200,))

    def test_float_type_records_no_baseline(self) -> None:
        """检查浮点类型不记录整数基线，并返回空。"""
        memory = FakeMemory()
        service = make_service(memory)
        session = make_session()
        service._remember_alternate_baseline(
            make_status(),
            MemoryValueType.FLOAT,
            23.0,
            session,
        )
        self.assertNotIn(session.id, service._alternate_baselines)


if __name__ == "__main__":
    unittest.main()
