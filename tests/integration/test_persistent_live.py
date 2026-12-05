"""用真实受控进程验收持久化修改器的完整读写链路。"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import psutil

from universal_modifier.application.services.game_tool_service import GameToolService
from universal_modifier.domain.models.memory_scan import MemoryValueType
from universal_modifier.domain.models.modifier import EffectStatus, PersistenceStatus
from universal_modifier.domain.models.workspace import GameWorkspace
from universal_modifier.domain.ports.memory_access import GameRuntimeStatus
from universal_modifier.infrastructure.persistence.in_memory.experiences import InMemoryExperienceRepository
from universal_modifier.infrastructure.persistence.in_memory.scan_sessions import InMemoryScanSessionRepository
from universal_modifier.infrastructure.persistence.modifiers.json_modifier_repository import (
    JsonModifierRepository,
)
from universal_modifier.infrastructure.game.memory.memory_engine import MemoryModificationEngine
from universal_modifier.infrastructure.game.memory.windows_memory import WindowsProcessMemory
from universal_modifier.infrastructure.game.locator.address_locator import WindowsAddressLocator
from universal_modifier.infrastructure.game.locator.module_inspector import WindowsModuleInspector

CHILD_CODE = r"""
import ctypes, os, sys
buffer = ctypes.create_string_buffer(64)
for index in range(64):
    if 32 <= index < 36:
        continue
    value = (index * 97 + 31) & 0xff
    ctypes.memmove(ctypes.addressof(buffer) + index, bytes([value]), 1)
target = ctypes.cast(ctypes.addressof(buffer) + 32, ctypes.POINTER(ctypes.c_int32))
target[0] = 123456789
print(os.getpid(), ctypes.addressof(buffer) + 32, flush=True)
for line in sys.stdin:
    action, amount = line.split()
    amount = int(amount)
    if action == "earn":
        target[0] += amount
        print(target[0], flush=True)
    elif action == "buy":
        if target[0] < amount:
            print("unaffordable", flush=True)
        else:
            target[0] -= amount
            print(f"purchased {target[0]}", flush=True)
"""


class ChildRuntime:
    """给出受控子进程的完整启动身份。"""

    def __init__(self) -> None:
        """创建空身份，初始化后返回空。"""
        self.process_id = 0
        self.created_at = 0.0
        self.executable = Path(sys.executable)
        self.sha256 = "c" * 64

    def adopt(self, process_id: int) -> None:
        """读取受控子进程路径和创建时间，完成后返回空。"""
        process = psutil.Process(process_id)
        self.process_id = process_id
        self.created_at = float(process.create_time())
        self.executable = Path(process.exe())

    def inspect(self, workspace: GameWorkspace) -> GameRuntimeStatus:
        """返回受控子进程的运行状态。"""
        return GameRuntimeStatus(
            running=True,
            process_id=self.process_id,
            process_name=self.executable.name,
            executable_path=self.executable,
            message="游戏正在运行",
            engine="测试",
            process_created_at=self.created_at,
            architecture="x64",
            executable_sha256=self.sha256,
        )


@unittest.skipUnless(os.name == "nt", "仅验证 Windows 持久化读写")
class PersistentModifierLiveTest(unittest.IsolatedAsyncioTestCase):
    """只对自己启动的受控进程执行完整持久化链路。"""

    def setUp(self) -> None:
        """创建临时工作区和服务，初始化后返回空。"""
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.workspace = GameWorkspace(
            name="受控持久化游戏",
            executable_path=Path(sys.executable),
            directory=self.root,
        )
        self.memory = WindowsProcessMemory()
        self.locators = WindowsAddressLocator(
            self.memory,
            WindowsModuleInspector(),
            aob_scan_bytes=128 * 1024 * 1024,
        )
        self.runtime = ChildRuntime()
        self.registry = JsonModifierRepository(self.root / "修改器", self.workspace)
        self.experiences = InMemoryExperienceRepository()
        self.service = self.make_service()
        self.children: list[subprocess.Popen] = []

    def tearDown(self) -> None:
        """终止受控进程并删除临时数据，完成后返回空。"""
        for process in self.children:
            self.stop_child(process)
        self.temporary.cleanup()

    def make_service(self) -> GameToolService:
        """使用真实内存和定位器装配服务，返回服务对象。"""
        engine = MemoryModificationEngine(self.runtime, self.memory, self.locators)
        service = GameToolService(
            workspace=self.workspace,
            runtime=self.runtime,
            memory=self.memory,
            scan_sessions=InMemoryScanSessionRepository(),
            modifiers=self.registry,
            engine=engine,
            experiences=self.experiences,
            locators=self.locators,
        )
        # 直接测扫描链路，先补上「已侦察、已看路线」的前置状态。
        service.mark_inspected()
        service.mark_planned()
        return service

    def start_child(self) -> tuple[subprocess.Popen, int, int]:
        """启动受控数值进程并让运行时采用其身份，返回进程和地址。"""
        process = subprocess.Popen(
            [sys.executable, "-c", CHILD_CODE],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.children.append(process)
        line = process.stdout.readline().strip() if process.stdout else ""
        if not line:
            self.fail("测试子进程没有返回进程号和内存地址")
        pid_text, address_text = line.split()
        process_id = int(pid_text)
        self.runtime.adopt(process_id)
        return process, process_id, int(address_text)

    def stop_child(self, process: subprocess.Popen) -> None:
        """终止启动器及其实际子进程，完成后返回空。"""
        try:
            parent = psutil.Process(process.pid)
            for child in parent.children(recursive=True):
                try:
                    child.terminate()
                except psutil.NoSuchProcess:
                    pass
            parent.terminate()
            parent.wait(timeout=5)
        except (psutil.NoSuchProcess, psutil.TimeoutExpired):
            try:
                process.kill()
            except OSError:
                pass
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        if process.stdout is not None:
            process.stdout.close()
        if process.stderr is not None:
            process.stderr.close()
            if process.stdin is not None:
                process.stdin.close()

    @staticmethod
    def game_action(process: subprocess.Popen, action: str) -> str:
        process.stdin.write(action + "\n")
        process.stdin.flush()
        return process.stdout.readline().strip()

    async def test_real_scan_restart_validate_and_apply(self) -> None:
        """检查真实内存中候选跨两次重启后仍能定位并写入。"""
        first_process, _first_pid, first_address = self.start_child()
        session = self.service.scan_value("int32", "123456789")
        self.assertIn(first_address, [item.address for item in session.candidates])

        self.assertEqual(self.game_action(first_process, "earn 864197532"), "987654321")
        refined = self.service.refine_scan(session.id, "987654321")
        self.assertEqual([item.address for item in refined.candidates], [first_address])
        modifier = self.service.create_modifier(
            refined.id,
            "gold",
            "金币",
            modifier_name="受控金币修改器",
        )
        self.assertIs(modifier.persistence_status, PersistenceStatus.CANDIDATE)
        self.stop_child(first_process)

        _second_process, second_pid, second_address = self.start_child()
        with self.assertRaises(ValueError):
            await self.service.apply_modifier(modifier.id, {"gold": 555})
        first_validation = await self.service.validate_persistent_modifier(
            modifier.id,
            {"gold": 123456789},
        )
        self.assertIs(
            first_validation.modifier.persistence_status,
            PersistenceStatus.VERIFYING,
        )
        self.assertEqual(first_validation.modifier.bindings[0].addresses, (second_address,))

        self.stop_child(self.children[-1])
        third_process, third_pid, third_address = self.start_child()
        second_validation = await self.service.validate_persistent_modifier(
            modifier.id,
            {"gold": 123456789},
        )
        self.assertIs(
            second_validation.modifier.persistence_status,
            PersistenceStatus.STABLE,
        )
        self.assertEqual(second_validation.modifier.validation_runs, 2)
        self.assertEqual(second_validation.modifier.bindings[0].addresses, (third_address,))

        self.assertEqual(self.game_action(third_process, "buy 500000000"), "unaffordable")
        applied = await self.service.apply_modifier(modifier.id, {"gold": 777777777})
        self.assertTrue(applied.success, applied.message)
        self.assertEqual(self.service.recall_lessons(), [])
        self.assertEqual(self.game_action(third_process, "buy 500000000"), "purchased 277777777")
        review = self.service.record_modifier_effect(modifier.id, applied.effect_check_id, True)
        self.assertTrue(review.success)
        self.assertIs(self.registry.get(modifier.id).effect_status, EffectStatus.CONFIRMED)
        self.assertEqual(len(self.service.recall_lessons()), 1)
        values = self.memory.read(
            third_pid,
            MemoryValueType.INT32,
            [third_address],
        )
        self.assertEqual(values[0].value, 277777777)
        self.assertNotEqual(second_pid, third_pid)


if __name__ == "__main__":
    unittest.main()
