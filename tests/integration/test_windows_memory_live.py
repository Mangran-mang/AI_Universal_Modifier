"""在受控子进程中验证 Windows 内存读写。"""

import os
import subprocess
import sys
import unittest

import psutil

from universal_modifier.domain.models.memory_scan import MemoryValueType
from universal_modifier.infrastructure.game.memory.windows_memory import WindowsProcessMemory


@unittest.skipUnless(os.name == "nt", "仅验证 Windows 内存接口")
class WindowsMemoryLiveTest(unittest.TestCase):
    """只对自己启动的测试进程读写整数和双精度值。"""

    def setUp(self) -> None:
        """启动持有已知数值的子进程，初始化后返回空。"""
        code = (
            "import ctypes, os, time; "
            "value = ctypes.c_int32(123456789); "
            "double_value = ctypes.c_double(14.25); "
            "print(os.getpid(), ctypes.addressof(value), ctypes.addressof(double_value), flush=True); "
            "time.sleep(30)"
        )
        self.process = subprocess.Popen(
            [sys.executable, "-c", code],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        line = self.process.stdout.readline().strip() if self.process.stdout else ""
        if not line:
            self.process.terminate()
            self.fail("测试子进程没有返回进程号和内存地址")
        target_pid, address, double_address = line.split()
        self.target_pid = int(target_pid)
        self.address = int(address)
        self.double_address = int(double_address)

    def tearDown(self) -> None:
        """终止测试子进程及真实解释器进程，完成后返回空。"""
        for process_id in {self.process.pid, self.target_pid}:
            try:
                process = psutil.Process(process_id)
                process.terminate()
                process.wait(timeout=5)
            except (psutil.NoSuchProcess, psutil.TimeoutExpired):
                continue
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=5)
        if self.process.stdout is not None:
            self.process.stdout.close()
        if self.process.stderr is not None:
            self.process.stderr.close()

    def test_read_and_write_controlled_process(self) -> None:
        """读取并写入子进程整数和双精度值后读回，并返回空。"""
        memory = WindowsProcessMemory()
        initial = memory.read(
            self.target_pid,
            MemoryValueType.INT32,
            [self.address],
        )
        self.assertEqual(initial[0].value, 123456789)

        candidates = memory.scan(
            self.target_pid,
            MemoryValueType.INT32,
            123456789,
            max_results=200,
        )
        self.assertIn(self.address, [candidate.address for candidate in candidates])

        written = memory.write(
            self.target_pid,
            MemoryValueType.INT32,
            [self.address],
            987654321,
        )
        self.assertEqual(written, 1)
        updated = memory.read(
            self.target_pid,
            MemoryValueType.INT32,
            [self.address],
        )
        self.assertEqual(updated[0].value, 987654321)

        double_candidates = memory.scan(
            self.target_pid,
            MemoryValueType.DOUBLE,
            14.25,
            max_results=200,
        )
        self.assertIn(
            self.double_address,
            [candidate.address for candidate in double_candidates],
        )
        self.assertEqual(
            memory.write(
                self.target_pid,
                MemoryValueType.DOUBLE,
                [self.double_address],
                99.5,
            ),
            1,
        )
        double_updated = memory.read(
            self.target_pid,
            MemoryValueType.DOUBLE,
            [self.double_address],
        )
        self.assertEqual(double_updated[0].value, 99.5)

        refined = memory.refine(
            self.target_pid,
            MemoryValueType.DOUBLE,
            99.5,
            [self.double_address, self.double_address + 16],
        )
        self.assertEqual([candidate.address for candidate in refined], [self.double_address])


if __name__ == "__main__":
    unittest.main()
