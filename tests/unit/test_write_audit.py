"""写入审计日志的单元测试。"""

import json
import tempfile
import unittest
from pathlib import Path

from universal_modifier.domain.models.audit import WriteAuditEvent, WriteChannel
from universal_modifier.domain.models.memory_scan import MemoryValueType, ScanCandidate
from universal_modifier.domain.models.modifier import (
    ModifierBinding,
    ModifierDefinition,
    ModifierField,
    ModifierValueType,
    PersistenceStatus,
)
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.ports.memory_access import GameRuntimeStatus
from universal_modifier.infrastructure.game.memory.memory_engine import MemoryModificationEngine
from universal_modifier.infrastructure.persistence.audit.jsonl_write_audit import (
    JsonlWriteAuditLog,
)


class CollectingAudit:
    """把写入事件收集到内存列表的测试审计。"""

    def __init__(self) -> None:
        """创建空事件列表，初始化后返回空。"""
        self.events: list[WriteAuditEvent] = []

    def record(self, event: WriteAuditEvent) -> None:
        """保存一条审计事件，完成后返回空。"""
        self.events.append(event)


class FakeRuntime:
    """返回固定进程身份并允许切换指纹的测试运行时。"""

    def __init__(self, executable: Path) -> None:
        """设置初始进程身份，初始化后返回空。"""
        self.executable = executable
        self.process_id = 9001
        self.created_at = 2000.0
        self.sha256 = "a" * 64

    def inspect(self, workspace: GameWorkspace) -> GameRuntimeStatus:
        """返回当前模拟进程身份。"""
        return GameRuntimeStatus(
            running=True,
            process_id=self.process_id,
            process_name="Game.exe",
            executable_path=self.executable,
            message="游戏正在运行",
            engine="测试",
            process_created_at=self.created_at,
            architecture="x64",
            executable_sha256=self.sha256,
        )


class FakeMemory:
    """用字典模拟可写内存。"""

    def __init__(self) -> None:
        """创建包含一个可写地址的内存，初始化后返回空。"""
        self.values: dict[int, int | float] = {0x2000: 100}

    def read(self, process_id, value_type, addresses):
        """读取测试地址当前值。"""
        return [
            ScanCandidate(address=address, value=self.values[address])
            for address in addresses
            if address in self.values
        ]

    def write(self, process_id, value_type, addresses, value):
        """写入测试地址并返回成功数量。"""
        for address in addresses:
            if address in self.values:
                self.values[address] = value
        return len(addresses)

    def is_writable_address(self, process_id, address) -> bool:
        """声明测试地址全部可写。"""
        return True


class WriteAuditTest(unittest.IsolatedAsyncioTestCase):
    """验证每次写入都会留下可追溯的审计记录。"""

    def setUp(self) -> None:
        """搭建临时目录、运行时、内存和修改器，完成后返回空。"""
        self._temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self._temporary.cleanup)
        root = Path(self._temporary.name)
        self.runtime = FakeRuntime(root / "Game.exe")
        self.memory = FakeMemory()
        self.audit = CollectingAudit()
        self.engine = MemoryModificationEngine(self.runtime, self.memory, audit=self.audit)
        self.workspace = GameWorkspace(
            name="测试游戏",
            executable_path=root / "Game.exe",
            directory=root,
        )
        self.modifier = ModifierDefinition(
            workspace_id=self.workspace.id,
            name="测试修改器",
            fields=(
                ModifierField(
                    key="gold",
                    label="金币",
                    value_type=ModifierValueType.INTEGER,
                ),
            ),
            bindings=(
                ModifierBinding(
                    field_key="gold",
                    addresses=(0x2000,),
                    memory_type=MemoryValueType.INT32,
                ),
            ),
            process_id=9001,
            process_created_at=2000.0,
            executable_path=str((root / "Game.exe").resolve()),
            executable_sha256="a" * 64,
            persistence_status=PersistenceStatus.TEMPORARY,
        )

    async def test_successful_write_is_recorded_with_channel(self) -> None:
        """检查成功写入会记录发起方、字段和地址数，并返回空。"""
        result = await self.engine.apply(
            self.workspace,
            self.modifier,
            {"gold": 500},
            WriteChannel.AI_TOOL,
        )
        self.assertTrue(result.success)
        self.assertEqual(len(self.audit.events), 1)
        event = self.audit.events[0]
        self.assertIs(event.channel, WriteChannel.AI_TOOL)
        self.assertEqual(event.requested_fields, ("gold",))
        self.assertEqual(event.address_count, 1)
        self.assertTrue(event.success)
        self.assertEqual(event.process_id, 9001)

    async def test_failed_write_is_recorded_before_raising(self) -> None:
        """检查被拒绝的写入也会留下失败审计，并返回空。"""
        self.runtime.sha256 = "b" * 64
        with self.assertRaises(ValueError):
            await self.engine.apply(
                self.workspace,
                self.modifier,
                {"gold": 500},
            )
        self.assertEqual(len(self.audit.events), 1)
        event = self.audit.events[0]
        self.assertIs(event.channel, WriteChannel.LOCAL_UI)
        self.assertFalse(event.success)
        self.assertIn("已经更新", event.detail)
        self.assertEqual(self.memory.values[0x2000], 100)

    def test_jsonl_audit_writes_one_line_per_event(self) -> None:
        """检查 JSONL 审计按行落盘且包含发起方，并返回空。"""
        root = Path(self._temporary.name)
        log = JsonlWriteAuditLog(root / "日志" / "写入审计.jsonl")
        log.record(
            WriteAuditEvent(
                workspace_id="ws-1",
                modifier_id="mod-1",
                channel=WriteChannel.AI_TOOL,
                requested_fields=("gold",),
                requested_values="gold=500",
                address_count=2,
                success=True,
                detail="修改成功",
                duration_ms=12,
                process_id=9001,
            )
        )
        lines = (root / "日志" / "写入审计.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        record = json.loads(lines[0])
        self.assertEqual(record["发起方"], "ai_tool")
        self.assertEqual(record["地址数"], 2)
        self.assertTrue(record["成功"])


if __name__ == "__main__":
    unittest.main()
