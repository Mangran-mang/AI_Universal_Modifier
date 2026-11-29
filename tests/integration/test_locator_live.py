"""在受控子进程中验证模块枚举和 AOB 跨进程定位。"""

import os
import subprocess
import sys
import unittest
from pathlib import Path

import psutil

from universal_modifier.domain.models.locator import ModuleOffsetLocator
from universal_modifier.domain.models.memory_scan import MemoryValueType
from universal_modifier.infrastructure.game.memory.windows_memory import WindowsProcessMemory
from universal_modifier.infrastructure.game.locator.address_locator import WindowsAddressLocator
from universal_modifier.infrastructure.game.locator.module_inspector import WindowsModuleInspector

CHILD_CODE = r"""
import ctypes, os, time
buffer = ctypes.create_string_buffer(64)
for index in range(64):
    if 32 <= index < 36:
        continue
    value = (index * 73 + 19) & 0xff
    ctypes.memmove(ctypes.addressof(buffer) + index, bytes([value]), 1)
target = ctypes.cast(ctypes.addressof(buffer) + 32, ctypes.POINTER(ctypes.c_int32))
target[0] = 123456789
print(os.getpid(), ctypes.addressof(buffer) + 32, flush=True)
time.sleep(30)
"""


@unittest.skipUnless(os.name == "nt", "仅验证 Windows 模块和 AOB")
class WindowsLocatorLiveTest(unittest.TestCase):
    """只对自己启动的测试进程执行模块枚举和特征定位。"""

    def setUp(self) -> None:
        """准备子进程记录，初始化后返回空。"""
        self.processes: list[subprocess.Popen] = []

    def tearDown(self) -> None:
        """终止全部受控子进程，完成后返回空。"""
        for process in self.processes:
            try:
                child = psutil.Process(process.pid)
                for descendant in child.children(recursive=True):
                    try:
                        descendant.terminate()
                    except psutil.NoSuchProcess:
                        pass
                child.terminate()
                child.wait(timeout=5)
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

    def start_child(self) -> tuple[subprocess.Popen, int, int]:
        """启动持有目标字节的测试进程，返回进程和地址。"""
        process = subprocess.Popen(
            [sys.executable, "-c", CHILD_CODE],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        self.processes.append(process)
        line = process.stdout.readline().strip() if process.stdout else ""
        if not line:
            self.fail("测试子进程没有返回进程号和内存地址")
        target_pid, address = line.split()
        return process, int(target_pid), int(address)

    def test_module_enumeration_and_aob_survive_new_process(self) -> None:
        """检查模块可枚举且 AOB 在新进程中仍能定位同一目标。"""
        first_process, first_pid, first_address = self.start_child()
        second_process, second_pid, second_address = self.start_child()
        self.assertNotEqual(first_pid, second_pid)

        modules = WindowsModuleInspector().list_modules(first_pid)
        names = {module.name.casefold() for module in modules}
        self.assertIn(Path(sys.executable).name.casefold(), names)
        self.assertTrue(all(module.base_address > 0 and module.size > 0 for module in modules))
        module = modules[0]
        memory = WindowsProcessMemory()
        locator = WindowsAddressLocator(
            memory,
            WindowsModuleInspector(),
            aob_scan_bytes=128 * 1024 * 1024,
        )
        self.assertTrue(memory.is_writable_address(first_pid, first_address))
        self.assertEqual(
            locator.resolve(
                first_pid,
                ModuleOffsetLocator(module_name=module.name, offset=0x1000),
            ),
            module.base_address + 0x1000,
        )

        raw = memory.read_bytes(first_pid, first_address, 4)
        self.assertIsNotNone(raw)
        locators = locator.build_locators(
            first_pid,
            first_address,
            MemoryValueType.INT32,
        )
        aob_locators = [
            item for item in locators if item.__class__.__name__ == "AobLocator"
        ]
        self.assertTrue(aob_locators, "未能为受控目标生成唯一 AOB")
        resolved = locator.resolve(second_pid, aob_locators[0])
        self.assertEqual(resolved, second_address)

    def test_rejects_address_that_is_not_target(self) -> None:
        """检查错误模块定位被明确拒绝，不返回猜测地址。"""
        _process, process_id, address = self.start_child()
        locator = WindowsAddressLocator(
            WindowsProcessMemory(),
            WindowsModuleInspector(),
            aob_scan_bytes=64 * 1024 * 1024,
        )
        with self.assertRaises((ValueError, RuntimeError)):
            locator.resolve(
                process_id,
                ModuleOffsetLocator(module_name="不存在的模块.dll", offset=1),
            )
        self.assertGreater(address, 0)


if __name__ == "__main__":
    unittest.main()
